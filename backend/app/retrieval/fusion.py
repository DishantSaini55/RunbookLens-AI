"""Reciprocal Rank Fusion (Cormack, Clarke and Buettcher, SIGIR 2009)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import fields, replace

from app.retrieval.types import RetrievedChunk

RRF_K = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[RetrievedChunk]], *, k: int = RRF_K, limit: int | None = None
) -> list[RetrievedChunk]:
    """Score each chunk by the sum of ``1 / (k + rank)`` over the lists that contain it.

    Only ranks are used. Cosine similarity and BM25 scores have different scales, so adding
    them directly would need a normalisation that depends on the corpus.
    """
    scores: dict[str, float] = {}
    merged: dict[str, RetrievedChunk] = {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, start=1):
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (k + rank)
            merged[chunk.id] = _combine(merged[chunk.id], chunk) if chunk.id in merged else chunk
    ordered = sorted(scores, key=lambda key: (-scores[key], key))
    return [replace(merged[key], rrf_score=scores[key]) for key in ordered[:limit]]


def _combine(first: RetrievedChunk, second: RetrievedChunk) -> RetrievedChunk:
    missing = {
        field.name: getattr(second, field.name)
        for field in fields(RetrievedChunk)
        if getattr(first, field.name) is None
    }
    return replace(first, **missing)
