"""Local embeddings with Sentence Transformers."""

from __future__ import annotations

import logging
import threading
from typing import Protocol

from app.core.errors import ModelLoadError

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    model_id: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder:
    """Loads the model on first use, so the API can start and report health without it."""

    def __init__(self, model_id: str, *, query_prefix: str, batch_size: int, device: str) -> None:
        self.model_id = model_id
        self._query_prefix = query_prefix
        self._batch_size = batch_size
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
                    from sentence_transformers import SentenceTransformer

                    self._model = SentenceTransformer(self.model_id, device=self._device)
                except Exception as error:
                    raise ModelLoadError(
                        f"The embedding model '{self.model_id}' could not be loaded. The first "
                        "use needs internet access to download it."
                    ) from error
                logger.info("embedding model loaded", extra={"model": self.model_id})
            return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._load().encode(
            texts,
            batch_size=self._batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return vectors.tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([self._query_prefix + text])[0]
