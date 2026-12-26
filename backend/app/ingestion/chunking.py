"""Recursive chunking inside section boundaries, with stable ids."""

from __future__ import annotations

import hashlib

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.ingestion.types import ChunkRecord, ParsedDocument

SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def document_id_for(content_hash: str) -> str:
    """The same bytes always get the same id, also after a delete and a new upload."""
    return f"doc_{content_hash[:16]}"


def chunk_document(
    document_id: str,
    document_name: str,
    parsed: ParsedDocument,
    *,
    chunk_size: int,
    chunk_overlap: int,
) -> list[ChunkRecord]:
    """Split each segment on its own, so a chunk never mixes pages or sections.

    The id contains a hash of everything that is embedded. An unchanged chunk therefore
    keeps its id when a document is reindexed and its vector can be reused.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=SEPARATORS,
        keep_separator="end",
    )
    chunks: list[ChunkRecord] = []
    for segment in parsed.segments:
        for piece in splitter.split_text(segment.text):
            text = piece.strip()
            if not text:
                continue
            ordinal = len(chunks)
            identity = f"{document_name}\x1f{segment.page}\x1f{segment.section}\x1f{text}"
            digest = hashlib.sha256(identity.encode()).hexdigest()[:10]
            chunks.append(
                ChunkRecord(
                    id=f"{document_id}-{ordinal:05d}-{digest}",
                    document_id=document_id,
                    ordinal=ordinal,
                    text=text,
                    page=segment.page,
                    section=segment.section,
                )
            )
    return chunks


def indexable_text(document_name: str, section: str | None, text: str) -> str:
    """Text used for search. The heading gives a short chunk the context it lost."""
    title = document_name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
    return f"{title} | {section}\n{text}" if section else f"{title}\n{text}"
