"""In-memory BM25 index derived from the chunk text in SQLite.

SQLite is the source of truth. The index is never saved, so it cannot drift from the
documents after a crash: it is rebuilt at startup and changed with every index write.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable
from dataclasses import replace

from rank_bm25 import BM25Plus

from app.ingestion.chunking import indexable_text
from app.retrieval.types import RetrievedChunk, SearchFilters

_TOKEN = re.compile(r"[a-z0-9]+(?:[_\-./:][a-z0-9]+)*")
_PARTS = re.compile(r"[_\-./:]")
STOPWORDS = frozenset(
    re.findall(
        r"\w+",
        "a an and are as at be by can do does for from how i if in is it its of on or our should "
        "that the their there these this to was we what when where which who why will with you "
        "your",
    )
)


def tokenize(text: str) -> list[str]:
    """Keep identifiers such as ``max_connections`` whole and also index their parts."""
    tokens: list[str] = []
    for match in _TOKEN.findall(text.lower()):
        parts = [part for part in _PARTS.split(match) if part]
        if len(parts) > 1:
            tokens.append(match)
        tokens.extend(_stem(part) for part in parts if part not in STOPWORDS)
    return tokens


def _stem(token: str) -> str:
    """Fold plain plurals only. Aggressive stemming would damage error codes."""
    if len(token) > 4 and token.isalpha() and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


class BM25Index:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: dict[str, tuple[RetrievedChunk, list[str]]] = {}
        self._order: list[str] = []
        self._model: BM25Plus | None = None
        self._dirty = False

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def document_ids(self) -> set[str]:
        with self._lock:
            return {chunk.document_id for chunk, _ in self._entries.values()}

    def rebuild(self, chunks: Iterable[RetrievedChunk]) -> None:
        with self._lock:
            self._entries = {chunk.id: self._entry(chunk) for chunk in chunks}
            self._dirty = True

    def replace_document(self, document_id: str, chunks: Iterable[RetrievedChunk]) -> None:
        with self._lock:
            self.remove_document(document_id)
            self._entries.update({chunk.id: self._entry(chunk) for chunk in chunks})
            self._dirty = True

    def remove_document(self, document_id: str) -> None:
        with self._lock:
            self._entries = {
                key: entry
                for key, entry in self._entries.items()
                if entry[0].document_id != document_id
            }
            self._dirty = True

    def search(
        self, query: str, *, limit: int, filters: SearchFilters | None = None
    ) -> list[RetrievedChunk]:
        terms = tokenize(query)
        with self._lock:
            self._refresh()
            if not terms or self._model is None:
                return []
            scores = self._model.get_scores(terms)
            wanted = set(terms)
            hits = []
            for position, key in enumerate(self._order):
                chunk, tokens = self._entries[key]
                # BM25+ gives every document a positive floor, so require a shared term.
                if _matches(chunk, filters) and not wanted.isdisjoint(tokens):
                    hits.append((float(scores[position]), key))
            hits.sort(key=lambda hit: (-hit[0], hit[1]))
            return [
                replace(self._entries[key][0], bm25_rank=rank, bm25_score=score)
                for rank, (score, key) in enumerate(hits[:limit], start=1)
            ]

    @staticmethod
    def _entry(chunk: RetrievedChunk) -> tuple[RetrievedChunk, list[str]]:
        return chunk, tokenize(indexable_text(chunk.document_name, chunk.section, chunk.text))

    def _refresh(self) -> None:
        """Build lazily: a batch of uploads costs one rebuild, not one per document."""
        if self._dirty:
            self._order = list(self._entries)
            corpus = [self._entries[key][1] or [""] for key in self._order]
            self._model = BM25Plus(corpus) if corpus else None
            self._dirty = False


def _matches(chunk: RetrievedChunk, filters: SearchFilters | None) -> bool:
    if not filters:
        return True
    if filters.document_ids and chunk.document_id not in filters.document_ids:
        return False
    return not filters.file_types or chunk.file_type in filters.file_types
