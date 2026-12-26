"""Persistent ChromaDB store: one collection per embedding model."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings
from chromadb.errors import NotFoundError as ChromaNotFoundError

from app.retrieval.types import RetrievedChunk, SearchFilters

PREFIX = "runbooklens"


def collection_name_for(model_id: str) -> str:
    """Vectors from different models are not comparable, so they never share a collection."""
    slug = re.sub(r"[^a-z0-9]+", "-", model_id.lower()).strip("-")[:36].strip("-")
    return f"{PREFIX}-{slug}-{hashlib.sha256(model_id.encode()).hexdigest()[:8]}"


class ChromaVectorStore:
    def __init__(self, path: Path, model_id: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self.model_id = model_id
        self.name = collection_name_for(model_id)
        self._client = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )
        self._collection = self._client.get_or_create_collection(
            self.name,
            metadata={"embedding_model": model_id},
            configuration={"hnsw": {"space": "cosine"}},
            embedding_function=None,
        )
        self._batch = min(500, self._client.get_max_batch_size())

    def upsert(self, chunks: Sequence[RetrievedChunk], embeddings: Sequence[list[float]]) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("Each chunk needs exactly one embedding")
        for start in range(0, len(chunks), self._batch):
            batch = chunks[start : start + self._batch]
            self._collection.upsert(
                ids=[chunk.id for chunk in batch],
                embeddings=list(embeddings[start : start + self._batch]),
                documents=[chunk.text for chunk in batch],
                metadatas=[self._metadata(chunk) for chunk in batch],
            )

    def _metadata(self, chunk: RetrievedChunk) -> dict[str, str | int]:
        values = {
            "document_id": chunk.document_id,
            "document_name": chunk.document_name,
            "file_type": chunk.file_type,
            "page": chunk.page,
            "section": chunk.section,
            "uploaded_at": chunk.uploaded_at,
            "embedding_model": self.model_id,
        }
        return {key: value for key, value in values.items() if value is not None}

    def query(
        self, embedding: list[float], *, limit: int, filters: SearchFilters | None = None
    ) -> list[RetrievedChunk]:
        available = self._collection.count()
        if not available:
            return []
        result = self._collection.query(
            query_embeddings=[embedding],
            n_results=min(limit, available),
            where=_where(filters),
            include=["documents", "metadatas", "distances"],
        )
        rows = zip(
            result["ids"][0],
            result["documents"][0],
            result["metadatas"][0],
            result["distances"][0],
            strict=True,
        )
        return [
            RetrievedChunk(
                id=chunk_id,
                text=text,
                vector_rank=rank,
                vector_similarity=1.0 - float(distance),
                **metadata,
            )
            for rank, (chunk_id, text, metadata, distance) in enumerate(rows, start=1)
        ]

    def document_chunk_ids(self, document_id: str) -> set[str]:
        return set(self._collection.get(where={"document_id": document_id}, include=[])["ids"])

    def delete_chunks(self, ids: Sequence[str]) -> None:
        for start in range(0, len(ids), self._batch):
            self._collection.delete(ids=list(ids[start : start + self._batch]))

    def delete_document(self, document_id: str) -> None:
        """Remove the document from every collection, also those of earlier models."""
        for item in self._client.list_collections():
            if item.name.startswith(PREFIX):
                collection = self._client.get_collection(item.name, embedding_function=None)
                collection.delete(where={"document_id": document_id})

    def count(self) -> int:
        return self._collection.count()

    def document_ids(self) -> set[str]:
        rows = self._collection.get(include=["metadatas"])["metadatas"] or []
        return {str(row["document_id"]) for row in rows}

    def list_collections(self) -> list[dict[str, object]]:
        found = []
        for item in self._client.list_collections():
            if item.name.startswith(PREFIX):
                collection = self._client.get_collection(item.name, embedding_function=None)
                found.append(
                    {
                        "name": item.name,
                        "embedding_model": (collection.metadata or {}).get("embedding_model"),
                        "vectors": collection.count(),
                        "active": item.name == self.name,
                    }
                )
        return found

    def delete_collection(self, name: str) -> bool:
        if name == self.name or not name.startswith(PREFIX):
            return False
        try:
            self._client.delete_collection(name)
        except (ValueError, ChromaNotFoundError):
            return False
        return True


def _where(filters: SearchFilters | None) -> dict | None:
    if not filters:
        return None
    clauses: list[dict] = []
    if filters.document_ids:
        clauses.append({"document_id": {"$in": list(filters.document_ids)}})
    if filters.file_types:
        clauses.append({"file_type": {"$in": list(filters.file_types)}})
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}
