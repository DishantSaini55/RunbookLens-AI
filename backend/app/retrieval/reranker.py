"""Cross-encoder reranking: reads the question and the passage together."""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from app.core.errors import ModelLoadError
from app.ingestion.chunking import indexable_text
from app.retrieval.types import RetrievedChunk

logger = logging.getLogger(__name__)


class Reranker(Protocol):
    model_id: str

    def rerank(self, query: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]: ...


class CrossEncoderReranker:
    def __init__(self, model_id: str, *, device: str) -> None:
        self.model_id = model_id
        self._device = device
        self._model = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _load(self):
        with self._lock:
            if self._model is None:
                try:
                    from sentence_transformers import CrossEncoder

                    self._model = CrossEncoder(self.model_id, device=self._device, max_length=512)
                except Exception as error:
                    raise ModelLoadError(
                        f"The reranking model '{self.model_id}' could not be loaded. The first "
                        "use needs internet access to download it."
                    ) from error
                logger.info("reranker loaded", extra={"model": self.model_id})
            return self._model

    def rerank(self, query: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        """Return the chunks by relevance. Scores are squashed logits, not probabilities."""
        if not chunks:
            return []
        import torch

        pairs = [(query, indexable_text(c.document_name, c.section, c.text)) for c in chunks]
        logits = self._load().predict(
            pairs, activation_fn=torch.nn.Identity(), show_progress_bar=False
        )
        scored = [
            replace(chunk, rerank_score=1.0 / (1.0 + math.exp(-float(logit))))
            for chunk, logit in zip(chunks, logits, strict=True)
        ]
        return sorted(scored, key=lambda chunk: (-(chunk.rerank_score or 0), chunk.id))
