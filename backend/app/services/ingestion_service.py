"""Document lifecycle: upload, index, reindex and delete.

Order of writes matters. SQLite is the source of truth for which chunks exist, so vectors
are written before the SQLite commit and stale vectors are removed after it. ``reconcile``
repairs what a crash between those steps can leave behind.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sqlalchemy import delete, func, or_, select

from app.core.config import RuntimeSettings, Settings
from app.core.errors import (
    AppError,
    ConflictError,
    CorruptDocumentError,
    DuplicateDocumentError,
    NotFoundError,
)
from app.database.models import Chunk, Document, IngestionJob, utcnow
from app.database.session import Database
from app.embeddings.provider import Embedder
from app.ingestion.chunking import chunk_document, document_id_for, indexable_text, sha256_hex
from app.ingestion.parsers import parse_document
from app.ingestion.types import ChunkRecord
from app.ingestion.validation import detect_type, sanitize_filename, validate_content
from app.retrieval.bm25_index import BM25Index
from app.retrieval.types import RetrievedChunk
from app.retrieval.vector_store import ChromaVectorStore

logger = logging.getLogger(__name__)
MB = 1024 * 1024
ACTIVE = ("queued", "running")


@dataclass(frozen=True, slots=True)
class UploadReceipt:
    document: Document
    job: IngestionJob


class IngestionService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        embedder: Embedder,
        vector_store: ChromaVectorStore,
        bm25: BM25Index,
        runtime: Callable[[], RuntimeSettings],
        *,
        run_inline: bool = False,
    ) -> None:
        self._settings = settings
        self._db = db
        self._embedder = embedder
        self._vectors = vector_store
        self._bm25 = bm25
        self._runtime = runtime
        # One worker: SQLite and Chroma allow one writer, and embedding uses all cores anyway.
        self._executor = None if run_inline else ThreadPoolExecutor(1, "ingestion")
        settings.upload_dir.mkdir(parents=True, exist_ok=True)

    # Commands -----------------------------------------------------------------------------

    def upload(self, raw_name: str | None, data: bytes) -> UploadReceipt:
        name = sanitize_filename(raw_name)
        file_type = detect_type(name)
        validate_content(
            data,
            file_type,
            max_bytes=self._settings.max_upload_mb * MB,
            max_uncompressed_bytes=self._settings.max_uncompressed_mb * MB,
        )
        digest = sha256_hex(data)
        document_id = document_id_for(digest)
        stored_name = f"{document_id}.{file_type}"
        path = self._settings.upload_dir / stored_name
        with self._db.session() as session:
            existing = session.scalar(select(Document).where(Document.sha256 == digest))
            if existing and existing.status != "failed":
                raise DuplicateDocumentError(
                    f"This content is already in the knowledge base as '{existing.name}'.",
                    document_id=existing.id,
                )
            if existing:  # a failed upload may be tried again
                session.delete(existing)
                session.flush()
            temporary = path.with_suffix(".part")
            temporary.write_bytes(data)
            os.replace(temporary, path)
            document = Document(
                id=document_id,
                name=name,
                file_type=file_type,
                size_bytes=len(data),
                sha256=digest,
                stored_name=stored_name,
                status="pending",
                chunk_count=0,
            )
            job = IngestionJob(document_id=document_id, document_name=name, kind="ingest")
            session.add(document)
            session.flush()
            session.add(job)
        self._submit(job.id)
        return UploadReceipt(self.get(document_id), self.get_job(job.id))

    def reindex(self, document_id: str) -> IngestionJob:
        with self._db.session() as session:
            document = session.get(Document, document_id)
            if document is None:
                raise NotFoundError("The document does not exist.")
            self._require_idle(session, document_id)
            job = IngestionJob(document_id=document_id, document_name=document.name, kind="reindex")
            session.add(job)
        self._submit(job.id)
        return self.get_job(job.id)

    def delete(self, document_id: str) -> None:
        with self._db.session() as session:
            document = session.get(Document, document_id)
            if document is None:
                raise NotFoundError("The document does not exist.")
            self._require_idle(session, document_id)
            stored_name = document.stored_name
            self._vectors.delete_document(document_id)
            session.delete(document)
        self._bm25.remove_document(document_id)
        (self._settings.upload_dir / stored_name).unlink(missing_ok=True)
        logger.info("document deleted", extra={"document_id": document_id})

    # Queries ------------------------------------------------------------------------------

    def get(self, document_id: str) -> Document:
        with self._db.session() as session:
            document = session.get(Document, document_id)
            if document is None:
                raise NotFoundError("The document does not exist.")
            return document

    def list(
        self, *, search: str = "", file_type: str = "", status: str = "", limit: int, offset: int
    ) -> tuple[list[Document], int]:
        query = select(Document)
        if search:
            pattern = (
                "%" + search.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
            )
            in_text = select(Chunk.document_id).where(Chunk.text.ilike(pattern, escape="\\"))
            query = query.where(
                or_(Document.name.ilike(pattern, escape="\\"), Document.id.in_(in_text))
            )
        if file_type:
            query = query.where(Document.file_type == file_type)
        if status:
            query = query.where(Document.status == status)
        with self._db.session() as session:
            total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
            rows = session.scalars(
                query.order_by(Document.uploaded_at.desc(), Document.id).limit(limit).offset(offset)
            )
            return list(rows), total

    def catalog(self) -> list[tuple[str, str]]:
        with self._db.session() as session:
            rows = session.execute(
                select(Document.id, Document.name).where(Document.chunk_count > 0)
            )
            return [(row.id, row.name) for row in rows]

    def chunks(self, document_id: str) -> list[RetrievedChunk]:
        return self._load_chunks(document_id)

    def get_job(self, job_id: str) -> IngestionJob:
        with self._db.session() as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise NotFoundError("The ingestion job does not exist.")
            return job

    def list_jobs(self, *, limit: int = 20, active_only: bool = False) -> list[IngestionJob]:
        query = select(IngestionJob).order_by(IngestionJob.created_at.desc()).limit(limit)
        if active_only:
            query = query.where(IngestionJob.status.in_(ACTIVE))
        with self._db.session() as session:
            return list(session.scalars(query))

    # Startup and shutdown -----------------------------------------------------------------

    def recover(self) -> None:
        """Restore a consistent state after a restart, then load the keyword index."""
        with self._db.session() as session:
            for job in session.scalars(select(IngestionJob).where(IngestionJob.status.in_(ACTIVE))):
                job.status, job.finished_at = "failed", utcnow()
                job.error = "The server stopped before this job finished. Reindex the document."
                document = session.get(Document, job.document_id) if job.document_id else None
                if document:
                    document.status = "indexed" if document.chunk_count else "failed"
                    document.error = None if document.chunk_count else job.error
            known = set(session.scalars(select(Document.id)))
            chunk_ids: dict[str, set[str]] = {}
            for document_id, chunk_id in session.execute(select(Chunk.document_id, Chunk.id)):
                chunk_ids.setdefault(document_id, set()).add(chunk_id)
        for document_id in self._vectors.document_ids():
            if document_id not in known:
                self._vectors.delete_document(document_id)
                logger.warning("orphan vectors removed", extra={"document_id": document_id})
                continue
            stale = self._vectors.document_chunk_ids(document_id) - chunk_ids.get(
                document_id, set()
            )
            self._vectors.delete_chunks(sorted(stale))
        self._bm25.rebuild(self._load_chunks())

    def close(self) -> None:
        if self._executor:
            self._executor.shutdown(wait=True, cancel_futures=True)

    # Work ---------------------------------------------------------------------------------

    def _submit(self, job_id: str) -> None:
        if self._executor:
            self._executor.submit(self._process, job_id)
        else:
            self._process(job_id)

    def _process(self, job_id: str) -> None:
        try:
            self._index(job_id)
        except Exception as error:
            message = (
                error.message
                if isinstance(error, AppError)
                else "Indexing failed unexpectedly. See the server log."
            )
            logger.error("ingestion failed", extra={"job_id": job_id}, exc_info=error)
            with self._db.session() as session:
                job = session.get(IngestionJob, job_id)
                job.status, job.error, job.finished_at = "failed", message, utcnow()
                document = session.get(Document, job.document_id) if job.document_id else None
                if document:
                    # A failed reindex leaves the earlier index in place and usable.
                    document.status = "indexed" if document.chunk_count else "failed"
                    document.error = message

    def _index(self, job_id: str) -> None:
        params = self._runtime()
        with self._db.session() as session:
            job = session.get(IngestionJob, job_id)
            document = session.get(Document, job.document_id)
            document.status = "processing"
        self._progress(job_id, "extracting text", 5)
        path = self._settings.upload_dir / document.stored_name
        if not path.is_file():
            raise CorruptDocumentError("The stored file is missing. Upload the document again.")
        parsed = parse_document(
            path.read_bytes(), document.file_type, max_pages=self._settings.max_pages
        )
        self._progress(job_id, "splitting into chunks", 20)
        records = chunk_document(
            document.id,
            document.name,
            parsed,
            chunk_size=params.chunk_size,
            chunk_overlap=params.chunk_overlap,
        )
        existing = self._vectors.document_chunk_ids(document.id)
        new = [record for record in records if record.id not in existing]
        self._progress(job_id, "creating embeddings", 30, reused=len(records) - len(new))
        size = self._settings.embedding_batch_size
        for start in range(0, len(new), size):
            batch = new[start : start + size]
            vectors = self._embedder.embed_documents(
                [indexable_text(document.name, r.section, r.text) for r in batch]
            )
            self._vectors.upsert([self._to_retrieved(r, document) for r in batch], vectors)
            done = start + len(batch)
            self._progress(
                job_id, "creating embeddings", 30 + int(60 * done / len(new)), embedded=done
            )
        self._progress(job_id, "saving", 95)
        with self._db.session() as session:
            session.execute(delete(Chunk).where(Chunk.document_id == document.id))
            session.add_all(
                Chunk(
                    id=r.id,
                    document_id=r.document_id,
                    ordinal=r.ordinal,
                    text=r.text,
                    page=r.page,
                    section=r.section,
                )
                for r in records
            )
            current = session.get(Document, document.id)
            current.status, current.error = "indexed", None
            current.page_count = parsed.page_count
            current.chunk_count = len(records)
            current.chunk_size, current.chunk_overlap = params.chunk_size, params.chunk_overlap
            current.embedding_model = self._embedder.model_id
            current.indexed_at = utcnow()
        self._bm25.replace_document(document.id, [self._to_retrieved(r, document) for r in records])
        self._vectors.delete_chunks(sorted(existing - {r.id for r in records}))
        with self._db.session() as session:
            job = session.get(IngestionJob, job_id)
            job.status, job.stage, job.progress = "completed", "completed", 100
            job.finished_at = utcnow()
        logger.info("document indexed", extra={"document_id": document.id, "chunks": len(records)})

    def _progress(
        self,
        job_id: str,
        stage: str,
        progress: int,
        *,
        embedded: int | None = None,
        reused: int | None = None,
    ) -> None:
        with self._db.session() as session:
            job = session.get(IngestionJob, job_id)
            job.status, job.stage, job.progress = "running", stage, progress
            if embedded is not None:
                job.embedded_chunks = embedded
            if reused is not None:
                job.reused_chunks = reused

    def _require_idle(self, session, document_id: str) -> None:
        busy = session.scalar(
            select(IngestionJob.id).where(
                IngestionJob.document_id == document_id, IngestionJob.status.in_(ACTIVE)
            )
        )
        if busy:
            raise ConflictError("The document is being indexed. Try again when it is finished.")

    def _load_chunks(self, document_id: str | None = None) -> list[RetrievedChunk]:
        query = select(Chunk, Document).join(Document).order_by(Chunk.document_id, Chunk.ordinal)
        if document_id:
            query = query.where(Chunk.document_id == document_id)
        with self._db.session() as session:
            return [self._to_retrieved(chunk, doc) for chunk, doc in session.execute(query)]

    def _to_retrieved(self, chunk: ChunkRecord | Chunk, document: Document) -> RetrievedChunk:
        return RetrievedChunk(
            id=chunk.id,
            document_id=document.id,
            document_name=document.name,
            file_type=document.file_type,
            text=chunk.text,
            page=chunk.page,
            section=chunk.section,
            uploaded_at=document.uploaded_at.isoformat(),
            embedding_model=self._embedder.model_id,
        )
