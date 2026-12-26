"""Test doubles. They exist only here: the application itself has no fake mode."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from typing import Any

from app.agents import state as st
from app.llm.provider import ProviderHealth
from app.retrieval.bm25_index import tokenize
from app.retrieval.types import RetrievedChunk
from app.services.incident_service import IncidentDraft


class HashEmbedder:
    """Bag-of-words vectors: texts that share words are close. Deterministic and offline."""

    def __init__(self, model_id: str = "test/hash-embedder", size: int = 256) -> None:
        self.model_id = model_id
        self.size = size
        self.embedded = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embedded += len(texts)
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.size
        for token in tokenize(text):
            vector[int(hashlib.md5(token.encode()).hexdigest(), 16) % self.size] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector] if any(vector) else [1.0] + [0.0] * (self.size - 1)


class OverlapReranker:
    model_id = "test/overlap-reranker"

    def rerank(self, query: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        wanted = set(tokenize(query))
        scored = [
            replace(c, rerank_score=len(wanted & set(tokenize(c.text))) / max(len(wanted), 1))
            for c in chunks
        ]
        return sorted(scored, key=lambda c: (-(c.rerank_score or 0), c.id))


Reply = Any | Callable[[list], Any]


class ScriptedLLM:
    """Answers from a script. The last reply of a list repeats; errors are raised."""

    provider = "fake"
    model = "scripted"

    def __init__(self, answers: Reply | list[Reply] = "The answer [1].", **outputs: Any) -> None:
        self.answers = answers if isinstance(answers, list) else [answers]
        self.outputs: dict[str, list[Reply]] = {
            "QueryClassification": [st.QueryClassification(category="knowledge")],
            "StandaloneQuestion": [lambda m: st.StandaloneQuestion(question=_last_question(m))],
            "EvidenceAssessment": [_quote_first_source],
            "RewrittenQuery": [st.RewrittenQuery(query="rewritten query")],
            "GroundednessCheck": [st.GroundednessCheck(unsupported_claims=[])],
            "ClaimVerdict": [st.ClaimVerdict(verdict="not_mentioned")],
            "AnswerQuality": [st.AnswerQuality(reason="ok", response="direct")],
            "IncidentDraft": [
                IncidentDraft(
                    summary="s",
                    impact="i",
                    possible_causes=[],
                    troubleshooting_steps=[],
                    recovery_and_verification=[],
                    preventive_measures=[],
                    missing_information=[],
                )
            ],
        }
        for name, value in outputs.items():
            self.outputs[name] = value if isinstance(value, list) else [value]
        self.calls: dict[str, list[list]] = defaultdict(list)

    def _next(self, name: str, replies: list[Reply], messages: list) -> Any:
        self.calls[name].append(messages)
        reply = replies[min(len(self.calls[name]), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply(messages) if callable(reply) else reply

    def complete(self, messages: list) -> str:
        return self._next("answer", self.answers, messages)

    def stream(self, messages: list) -> Iterator[str]:
        for word in self.complete(messages).split(" "):
            yield word + " "

    def structured(self, messages: list, schema: type) -> Any:
        return self._next(schema.__name__, self.outputs[schema.__name__], messages)

    def health(self) -> ProviderHealth:
        return ProviderHealth(provider="fake", model=self.model, available=True, detail="Ready.")


def _last_question(messages: list) -> str:
    return messages[-1][1].rsplit("Last question: ", 1)[-1]


def _quote_first_source(messages: list) -> st.EvidenceAssessment:
    """What a good model does: copy a real line from the first source."""
    source = messages[-1][1].split("<source ", 1)[1].split(">\n", 1)[1].split("\n</source>")[0]
    return st.EvidenceAssessment(supporting_quote=source.strip()[:200], coverage="full", missing="")
