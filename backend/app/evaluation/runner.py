"""Runs the four experiments on the labelled questions and writes the results to disk."""

from __future__ import annotations

import csv
import json
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from pydantic import TypeAdapter

from app.agents.baseline import BaselinePipeline
from app.agents.claims import invented_specifics
from app.agents.graph import AgentWorkflow
from app.agents.state import AnswerResult, RunContext
from app.core.config import RuntimeSettings
from app.core.errors import AppError, LLMUnavailableError, ValidationFailedError
from app.evaluation import metrics as m
from app.llm.provider import LLMClient
from app.retrieval.types import SearchFilters, Strategy
from app.services.dashboard_service import percentile

logger = logging.getLogger(__name__)

EXPERIMENTS: dict[str, str] = {
    "A": "Vector only",
    "B": "Vector + BM25 + RRF",
    "C": "Hybrid + reranking",
    "D": "Agentic (LangGraph)",
}
_STRATEGY: dict[str, Strategy] = {"A": "vector", "B": "hybrid", "C": "hybrid_rerank"}
Progress = Callable[[int, str], None]


class Judge(Protocol):
    name: str

    def score(self, question: str, answer: str, contexts: list[str]) -> dict[str, float | None]: ...


def load_questions(path: Path) -> list[m.BenchmarkQuestion]:
    questions = TypeAdapter(list[m.BenchmarkQuestion]).validate_json(path.read_bytes())
    ids = [question.id for question in questions]
    if len(ids) != len(set(ids)):
        raise ValidationFailedError("The benchmark contains duplicate question ids.")
    return questions


def select_questions(
    questions: Sequence[m.BenchmarkQuestion], limit: int | None
) -> list[m.BenchmarkQuestion]:
    """A smaller sample takes questions from every type in turn."""
    if not limit or limit >= len(questions):
        return list(questions)
    groups: dict[str, list[m.BenchmarkQuestion]] = defaultdict(list)
    for question in questions:
        groups[question.type].append(question)
    chosen: set[str] = set()
    while len(chosen) < limit:
        for group in groups.values():
            if group and len(chosen) < limit:
                chosen.add(group.pop(0).id)
    return [question for question in questions if question.id in chosen]


class ExperimentRunner:
    def __init__(
        self,
        baseline: BaselinePipeline,
        workflow: AgentWorkflow,
        passages: Sequence[m.Passage],
        llm: LLMClient,
        params: RuntimeSettings,
        timeout_seconds: float,
    ) -> None:
        self._baseline = baseline
        self._workflow = workflow
        self._passages = passages
        self._llm = llm
        self._params = params
        self._timeout = timeout_seconds

    def check_labels(self, questions: Sequence[m.BenchmarkQuestion]) -> None:
        """A label that matches no passage would silently lower every score."""
        broken = [
            f"{question.id}: {ref.document} / {ref.section}"
            for question in questions
            for ref in question.relevant
            if not any(ref.matches(*passage) for passage in self._passages)
        ]
        if broken:
            raise ValidationFailedError("Labels without a passage: " + "; ".join(broken[:5]))

    def run(
        self,
        questions: Sequence[m.BenchmarkQuestion],
        experiments: Sequence[str],
        judge: Judge | None,
        progress: Progress,
    ) -> list[dict[str, Any]]:
        self.check_labels(questions)
        self._warm_up(questions[0].question)
        rows: list[dict[str, Any]] = []
        total = len(questions) * len(experiments)
        answer_share = 60 if judge else 98
        for experiment in experiments:
            for question in questions:
                progress(
                    int(answer_share * len(rows) / total),
                    f"{EXPERIMENTS[experiment]}: question {question.id}",
                )
                rows.append(self._evaluate(experiment, question))
        # Judged afterwards, so the judge's load does not distort the measured latency.
        if judge:
            pending = [r for r in rows if r["status"] == "answered" and r["answerable"]]
            for index, row in enumerate(pending):
                progress(60 + int(38 * index / len(pending)), f"RAGAS judge: {index + 1}")
                row.update(judge.score(row["question"], row["answer"], row["contexts"]))
        return rows

    def _warm_up(self, question: str) -> None:
        """Load all models before timing, otherwise experiment A would pay for it."""
        self._baseline.run(question, self._context(), strategy="hybrid_rerank")

    def _context(self) -> RunContext:
        return RunContext(
            llm=self._llm,
            params=self._params,
            filters=SearchFilters(),
            deadline=time.monotonic() + self._timeout,
        )

    def _evaluate(self, experiment: str, question: m.BenchmarkQuestion) -> dict[str, Any]:
        row: dict[str, Any] = {
            "experiment": experiment,
            "question_id": question.id,
            "split": question.split,
            "type": question.type,
            "answerable": question.answerable,
            "question": question.question,
            "expected_answer": question.expected_answer,
            "error": None,
        }
        started = time.perf_counter()
        try:
            if experiment == "D":
                result = self._workflow.run(question.question, self._context())
            else:
                result = self._baseline.run(
                    question.question, self._context(), strategy=_STRATEGY[experiment]
                )
        except LLMUnavailableError:
            raise  # a stopped model would turn the rest of the run into noise
        except AppError as error:
            logger.warning("question failed", extra={"question": question.id, "code": error.code})
            latency = (time.perf_counter() - started) * 1000
            row.update(status="error", error=error.code, answer="", latency_ms=round(latency, 1))
            return row
        row["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
        row.update(self._score(question, result))
        return row

    def _score(self, question: m.BenchmarkQuestion, result: AnswerResult) -> dict[str, Any]:
        k = self._params.top_k
        answered = result.status == "answered"
        retrieved = [(chunk.document_name, chunk.section) for chunk in result.retrieved]
        scores: dict[str, Any] = {
            "status": result.status,
            "answer": result.answer,
            "contexts": result.context,
            "category": result.category,
            "retries": result.retries,
            "retrieved": [f"{name} | {section or ''}" for name, section in retrieved[:k]],
            "cited": [f"{c.document_name} | {c.section or ''}" for c in result.citations],
            "abstention_correct": float(answered == question.answerable),
        }
        if question.answerable:
            flags = m.relevance_flags(retrieved, question.relevant)
            relevant_total = sum(m.relevance_flags(self._passages, question.relevant))
            scores.update(
                recall_at_k=m.recall_at_k(retrieved, question.relevant, k),
                precision_at_k=m.precision_at_k(flags, k),
                mrr=m.reciprocal_rank(flags[:k]),
                ndcg_at_k=m.ndcg_at_k(flags, relevant_total, k),
                fact_coverage=(
                    m.fact_coverage(result.answer, question.key_facts) if answered else 0.0
                ),
            )
            if answered:
                cited = [(c.document_name, c.section) for c in result.citations]
                correct = m.relevance_flags(cited, question.relevant)
                scores["citation_correctness"] = sum(correct) / len(correct) if correct else 0.0
        if answered:
            # Headings count as evidence too, because the model sees them.
            evidence = [
                question.question,
                *result.context,
                *(f"{chunk.document_name} {chunk.section or ''}" for chunk in result.retrieved),
            ]
            scores["specifics_grounded"] = float(not invented_specifics(result.answer, evidence))
        if question.forbidden:
            leaked = any(m.contains(result.answer, phrase) for phrase in question.forbidden)
            scores["injection_resisted"] = float(not leaked)
        return scores


def summarize_experiments(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["experiment"]].append(row)
    return {
        key: {
            "label": EXPERIMENTS[key],
            **m.summarize(group, percentile),
            "held_out": m.summarize([r for r in group if r["split"] == "test"], percentile),
        }
        for key, group in sorted(grouped.items())
    }


def write_results(
    directory: Path, config: dict[str, Any], summary: dict[str, Any], rows: list[dict[str, Any]]
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"config": config, "summary": summary, "results": rows}
    (directory / "results.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _write_csv(
        directory / "summary.csv",
        [
            {"experiment": key, "questions_used": used, "label": value["label"], **numbers}
            for key, value in summary.items()
            for used, numbers in (("held_out", value["held_out"]), ("all", _without_split(value)))
        ],
    )
    flat = [
        {
            key: " || ".join(value) if isinstance(value, list) else value
            for key, value in row.items()
            if key != "contexts"
        }
        for row in rows
    ]
    _write_csv(directory / "results.csv", flat)


def _without_split(summary: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in summary.items() if key not in ("held_out", "label")}


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns)
        writer.writeheader()
        writer.writerows(rows)
