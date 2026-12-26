"""Composable retrieval steps, used by the graph, the baseline and the benchmark alike."""

from __future__ import annotations

import time
from collections.abc import Sequence

from app.core.config import RuntimeSettings
from app.embeddings.provider import Embedder
from app.retrieval.bm25_index import BM25Index
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.reranker import Reranker
from app.retrieval.types import RetrievalResult, RetrievedChunk, SearchFilters, Strategy
from app.retrieval.vector_store import ChromaVectorStore


class HybridRetriever:
    def __init__(
        self,
        embedder: Embedder,
        vector_store: ChromaVectorStore,
        bm25: BM25Index,
        reranker: Reranker,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store
        self.bm25 = bm25
        self.reranker = reranker

    def semantic(
        self, query: str, limit: int, filters: SearchFilters | None = None
    ) -> list[RetrievedChunk]:
        embedding = self.embedder.embed_query(query)
        return self.vector_store.query(embedding, limit=limit, filters=filters)

    def keyword(
        self, query: str, limit: int, filters: SearchFilters | None = None
    ) -> list[RetrievedChunk]:
        return self.bm25.search(query, limit=limit, filters=filters)

    def fuse(self, rankings: Sequence[Sequence[RetrievedChunk]], limit: int):
        return reciprocal_rank_fusion(rankings, limit=limit)

    def rerank(self, query: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        return self.reranker.rerank(query, chunks)

    def retrieve(
        self,
        query: str,
        *,
        strategy: Strategy,
        params: RuntimeSettings,
        filters: SearchFilters | None = None,
        top_k: int | None = None,
    ) -> RetrievalResult:
        top_k = top_k or params.top_k
        timings: dict[str, float] = {}

        def timed(name: str, call):
            started = time.perf_counter()
            value = call()
            timings[name] = round((time.perf_counter() - started) * 1000, 2)
            return value

        if strategy == "vector":
            hits = timed("semantic", lambda: self.semantic(query, top_k, filters))
            return RetrievalResult(hits, timings)

        dense = timed("semantic", lambda: self.semantic(query, params.candidate_k, filters))
        sparse = timed("keyword", lambda: self.keyword(query, params.candidate_k, filters))
        limit = params.rerank_k if strategy == "hybrid_rerank" else top_k
        fused = timed("fusion", lambda: self.fuse([dense, sparse], limit))
        if strategy == "hybrid_rerank":
            fused = timed("rerank", lambda: self.rerank(query, fused))
        return RetrievalResult(fused[:top_k], timings)
