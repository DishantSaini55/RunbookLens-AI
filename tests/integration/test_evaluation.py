"""The benchmark dataset and the experiment runner."""

import csv
import json
from collections import Counter

import pytest

from app.core.errors import ConflictError, ValidationFailedError
from app.evaluation.runner import load_questions, select_questions
from conftest import ROOT

DATASET = ROOT / "evaluations" / "datasets" / "benchmark.json"


def test_dataset_covers_every_required_question_type():
    questions = load_questions(DATASET)
    counts = Counter(question.type for question in questions)
    assert len(questions) >= 50
    assert set(counts) == {
        "factual",
        "multi_document",
        "troubleshooting",
        "unanswerable",
        "ambiguous",
        "prompt_injection",
    }
    assert all(q.expected_answer for q in questions)
    sample = select_questions(questions, 12)
    assert len(sample) == 12
    assert len({q.type for q in sample}) == 6


def test_run_writes_measured_results(container, llm):
    llm.answers = ["INSUFFICIENT_EVIDENCE"]
    run = container.evaluation.start(experiments=["A", "D"], question_limit=12)
    assert (run.status, run.error) == ("completed", None)
    assert set(run.summary) == {"A", "D"}
    summary = run.summary["A"]
    assert summary["questions"] == 12
    assert 0 < summary["recall_at_k"] <= 1
    assert summary["fact_coverage"] == 0
    assert summary["correct_refusal_rate"] == 1
    assert summary["wrong_refusal_rate"] == 1
    assert summary["faithfulness"] is None
    folder = container.evaluation.directory(run.id)
    payload = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    assert len(payload["results"]) == 24
    with (folder / "results.csv").open(encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 24
    # The user's own knowledge base must stay untouched.
    assert container.vector_store.count() == 0


def test_all_labels_point_to_existing_sections(container):
    """Runs the whole label check on the real sample documents."""
    run = container.evaluation.start(experiments=["A"])
    assert run.error is None
    assert run.summary["A"]["questions"] == len(load_questions(DATASET))


def test_only_one_run_at_a_time(container):
    from app.database.models import EvaluationRun

    with container.db.session() as session:
        session.add(EvaluationRun(config={}, status="running"))
    with pytest.raises(ConflictError):
        container.evaluation.start(experiments=["A"])
    with pytest.raises(ValidationFailedError):
        container.evaluation.start(experiments=["Z"])
