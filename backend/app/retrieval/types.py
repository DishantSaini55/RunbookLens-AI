from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Strategy = Literal["vector", "hybrid", "hybrid_rerank"]


@dataclass(frozen=True, slots=True)
class SearchFilters:
    document_ids: tuple[str, ...] = ()
    file_types: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.document_ids or self.file_types)


@dataclass(slots=True)
class RetrievedChunk:
    id: str
    document_id: str
    document_name: str
    file_type: str
    text: str
    page: int | None = None
    section: str | None = None
    uploaded_at: str | None = None
    embedding_model: str | None = None
    vector_rank: int | None = None
    vector_similarity: float | None = None
    bm25_rank: int | None = None
    bm25_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


@dataclass(slots=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    timings_ms: dict[str, float] = field(default_factory=dict)
