"""RAGAS metrics scored by the configured LLM. Optional: needs requirements-eval.txt.

RAGAS talks to our own LLM client and embedder, so the judge has the same context size,
timeouts and retries as the application. The judge is the model under test. Its scores show
differences between experiments, but they are not an independent measure of quality.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ragas.embeddings.base import BaseRagasEmbedding
from ragas.llms.base import InstructorBaseRagasLLM
from ragas.metrics.collections import AnswerRelevancy, Faithfulness

from app.agents.claims import strip_markers
from app.core.errors import LLMUnavailableError
from app.embeddings.provider import Embedder
from app.llm.provider import LLMClient

logger = logging.getLogger(__name__)


class _JudgeLLM(InstructorBaseRagasLLM):
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def generate(self, prompt: str, response_model: type) -> Any:
        return self._llm.structured([("human", prompt)], response_model)

    async def agenerate(self, prompt: str, response_model: type) -> Any:
        return self.generate(prompt, response_model)


class _JudgeEmbedding(BaseRagasEmbedding):
    def __init__(self, embedder: Embedder) -> None:
        super().__init__()
        self._embedder = embedder

    def embed_text(self, text: str, **_: Any) -> list[float]:
        return self._embedder.embed_documents([text])[0]

    async def aembed_text(self, text: str, **_: Any) -> list[float]:
        return self.embed_text(text)


class RagasJudge:
    name = "ragas"

    def __init__(self, llm: LLMClient, embedder: Embedder) -> None:
        judge = _JudgeLLM(llm)
        self._faithfulness = Faithfulness(llm=judge)
        # The model runs at temperature 0, so asking for more than one question adds nothing.
        self._relevance = AnswerRelevancy(
            llm=judge, embeddings=_JudgeEmbedding(embedder), strictness=1
        )

    def score(self, question: str, answer: str, contexts: list[str]) -> dict[str, float | None]:
        """A score that could not be computed is ``None`` and is left out of the averages."""
        text = strip_markers(answer)
        return {
            "faithfulness": self._run(
                self._faithfulness, user_input=question, response=text, retrieved_contexts=contexts
            ),
            "answer_relevance": self._run(self._relevance, user_input=question, response=text),
        }

    @staticmethod
    def _run(metric: Any, **sample: Any) -> float | None:
        try:
            value = float(asyncio.run(metric.ascore(**sample)).value)
        except LLMUnavailableError:
            raise
        except Exception as error:
            logger.warning("ragas score failed", extra={"error": type(error).__name__})
            return None
        return round(value, 4) if value == value else None
