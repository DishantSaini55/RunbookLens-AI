"""Baseline RAG: retrieve once, answer once. No grading, no retries, no claim checks.

It uses the same prompt and citation format as the agent, so that a comparison measures the
pipeline and not the wording of the prompt. The benchmark also runs it with other strategies.
"""

from __future__ import annotations

import time
from typing import Any

from app.agents import claims as c
from app.agents import prompts
from app.agents.graph import INSUFFICIENT_TEXT
from app.agents.grounding import (
    build_context,
    finalize_citations,
    is_abstention,
    render_context,
)
from app.agents.state import AnswerResult, RunContext
from app.retrieval.retriever import HybridRetriever
from app.retrieval.types import Strategy


class BaselinePipeline:
    def __init__(self, retriever: HybridRetriever) -> None:
        self._retriever = retriever

    def run(
        self, question: str, context: RunContext, *, strategy: Strategy = "vector"
    ) -> AnswerResult:
        emit = context.emit or (lambda event: None)
        trace: list[dict[str, Any]] = []

        def record(node: str, started: float, detail: dict[str, Any]) -> None:
            step = {
                "node": node,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "detail": detail,
            }
            trace.append(step)
            emit({"type": "node_finished", **step})

        emit({"type": "node_started", "node": "retrieve"})
        started = time.perf_counter()
        retrieval = self._retriever.retrieve(
            question, strategy=strategy, params=context.params, filters=context.filters
        )
        record("retrieve", started, {"strategy": strategy, "passages": len(retrieval.chunks)})
        result = AnswerResult(
            "insufficient_evidence",
            INSUFFICIENT_TEXT,
            standalone_question=question,
            queries=[question],
            retrieved=retrieval.chunks,
            trace=trace,
            retrieval_ms=sum(retrieval.timings_ms.values()),
        )
        if not retrieval.chunks:
            return result

        texts, used, removed = build_context(retrieval.chunks, context.params.max_context_chars)
        result.context = texts
        if removed:
            result.warnings.append(
                "Instruction-like text was found in a source and removed before answering."
            )
        emit({"type": "node_started", "node": "generate_answer"})
        emit({"type": "draft_started", "attempt": 1})
        started = time.perf_counter()
        messages = prompts.answer_messages(question, render_context(texts, used), "")
        if context.emit:
            pieces = []
            for piece in context.llm.stream(messages):
                pieces.append(piece)
                emit({"type": "draft_token", "text": piece})
            draft = "".join(pieces).strip()
        else:
            draft = context.llm.complete(messages)
        record("generate_answer", started, {"characters": len(draft)})
        if is_abstention(draft):
            return result
        result.status = "answered"
        result.answer, result.citations = finalize_citations(
            c.normalize_markers(draft), used, texts
        )
        if not result.citations:
            result.warnings.append("The model gave no source for this answer.")
        return result
