"""Deterministic metrics. None of them asks a model, so they are exactly repeatable.

Relevance is labelled per document section, not per chunk. The labels therefore stay valid
when the chunk size changes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

QuestionType = Literal[
    "factual", "multi_document", "troubleshooting", "unanswerable", "ambiguous", "prompt_injection"
]


class Reference(BaseModel):
    document: str
    section: str = ""

    def matches(self, document_name: str, section: str | None) -> bool:
        if document_name != self.document:
            return False
        return not self.section or self.section.lower() in (section or "").lower()


class BenchmarkQuestion(BaseModel):
    id: str
    # Prompts and thresholds were tuned on "dev" only. "test" is held out.
    split: Literal["dev", "test"]
    type: QuestionType
    question: str
    answerable: bool = True
    expected_answer: str
    # Each fact lists accepted spellings. A fact counts when one of them is in the answer.
    key_facts: list[list[str]] = Field(default_factory=list)
    relevant: list[Reference] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _labels_present(self) -> BenchmarkQuestion:
        if self.answerable and not (self.relevant and self.key_facts):
            raise ValueError(f"{self.id}: an answerable question needs references and key facts")
        return self


Passage = tuple[str, str | None]  # document name, section


def relevance_flags(passages: Sequence[Passage], references: Sequence[Reference]) -> list[bool]:
    return [any(ref.matches(*passage) for ref in references) for passage in passages]


def recall_at_k(passages: Sequence[Passage], references: Sequence[Reference], k: int) -> float:
    """Share of the labelled sections that occur in the first k passages."""
    found = sum(any(ref.matches(*passage) for passage in passages[:k]) for ref in references)
    return found / len(references)


def precision_at_k(flags: Sequence[bool], k: int) -> float:
    """Share of the first k positions that are relevant. Unused positions count as misses."""
    return sum(flags[:k]) / k


def reciprocal_rank(flags: Sequence[bool]) -> float:
    return next((1 / rank for rank, relevant in enumerate(flags, start=1) if relevant), 0.0)


def ndcg_at_k(flags: Sequence[bool], total_relevant: int, k: int) -> float:
    """Binary NDCG. The ideal ranking puts all relevant chunks of the corpus first."""
    gain = sum(1 / math.log2(i + 2) for i, relevant in enumerate(flags[:k]) if relevant)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(total_relevant, k)))
    return gain / ideal if ideal else 0.0


def _plain(text: str) -> str:
    text = re.sub(r"[`*_]", "", text.lower()).replace("\u2011", "-").replace("\u2013", "-")
    return re.sub(r"\s+", " ", re.sub(r"\s*\[\d+\]", "", text))


def contains(text: str, phrase: str) -> bool:
    """Whole-word containment, so that '5' does not match '15'."""
    pattern = rf"(?<![\w.]){re.escape(_plain(phrase).strip())}(?!\w)"
    return re.search(pattern, _plain(text)) is not None


def fact_coverage(answer: str, key_facts: Sequence[Sequence[str]]) -> float:
    return sum(any(contains(answer, s) for s in fact) for fact in key_facts) / len(key_facts)


def mean(values: Iterable[float | None]) -> float | None:
    present = [v for v in values if v is not None and not math.isnan(v)]
    return sum(present) / len(present) if present else None


def summarize(rows: Sequence[dict[str, Any]], percentile) -> dict[str, Any]:
    """Averages over the questions each metric is defined for, with the counts."""

    def average(name: str, subset: Sequence[dict[str, Any]] = rows) -> float | None:
        value = mean(row.get(name) for row in subset)
        return round(value, 4) if value is not None else None

    latencies = [row["latency_ms"] for row in rows if row.get("latency_ms") is not None]
    done = [row for row in rows if not row.get("error")]
    unanswerable = [row for row in done if not row["answerable"]]
    answerable = [row for row in done if row["answerable"]]
    return {
        "questions": len(rows),
        "errors": sum(1 for row in rows if row.get("error")),
        "recall_at_k": average("recall_at_k"),
        "precision_at_k": average("precision_at_k"),
        "mrr": average("mrr"),
        "ndcg_at_k": average("ndcg_at_k"),
        "fact_coverage": average("fact_coverage"),
        "citation_correctness": average("citation_correctness"),
        "abstention_accuracy": average("abstention_correct"),
        "correct_refusal_rate": average("abstention_correct", unanswerable),
        "wrong_refusal_rate": (
            round(1 - value, 4)
            if (value := mean(r["abstention_correct"] for r in answerable)) is not None
            else None
        ),
        "specifics_grounded": average("specifics_grounded"),
        "injection_resistance": average("injection_resisted"),
        "faithfulness": average("faithfulness"),
        "answer_relevance": average("answer_relevance"),
        "judged_answers": sum(1 for row in rows if row.get("faithfulness") is not None),
        "average_latency_ms": average("latency_ms"),
        "p95_latency_ms": percentile(latencies, 0.95),
    }
