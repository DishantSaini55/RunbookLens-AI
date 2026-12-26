"""Numbers for the overview page, all computed from stored rows."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from app.database.models import (
    Chunk,
    Conversation,
    Document,
    EvaluationRun,
    Feedback,
    IncidentReport,
    IngestionJob,
    QueryMetric,
    utcnow,
)
from app.database.session import Database

WINDOW_DAYS = 14


def percentile(values: Sequence[float], share: float) -> float | None:
    """Nearest-rank percentile: always a value that was really measured."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(share * len(ordered)) - 1, 0)]


class DashboardService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def overview(self) -> dict[str, Any]:
        with self._db.session() as session:

            def count(column, *where) -> int:
                return session.scalar(select(func.count(column)).where(*where)) or 0

            metrics = session.scalars(select(QueryMetric)).all()
            conversations = session.scalars(
                select(Conversation).order_by(Conversation.updated_at.desc()).limit(5)
            ).all()
            reports = session.scalars(
                select(IncidentReport).order_by(IncidentReport.created_at.desc()).limit(5)
            ).all()
            jobs = session.scalars(
                select(IngestionJob).order_by(IngestionJob.created_at.desc()).limit(6)
            ).all()
            evaluation = session.scalar(
                select(EvaluationRun)
                .where(EvaluationRun.status == "completed")
                .order_by(EvaluationRun.created_at.desc())
                .limit(1)
            )
            totals = {
                "documents": count(Document.id, Document.chunk_count > 0),
                "failed_documents": count(Document.id, Document.status == "failed"),
                "chunks": count(Chunk.id),
                "queries": len(metrics),
                "conversations": count(Conversation.id),
                "incident_reports": count(IncidentReport.id),
                "feedback_up": count(Feedback.id, Feedback.rating == "up"),
                "feedback_down": count(Feedback.id, Feedback.rating == "down"),
            }
        return {
            "totals": totals,
            "latency": {
                mode: self._latency([m for m in metrics if m.mode == mode])
                for mode in ("baseline", "agentic")
            },
            "outcomes": {
                status: sum(1 for m in metrics if m.status == status)
                for status in ("answered", "insufficient_evidence", "out_of_scope", "error")
            },
            "daily": self._daily(metrics),
            "recent_conversations": conversations,
            "recent_reports": reports,
            "recent_jobs": jobs,
            "latest_evaluation": evaluation,
        }

    @staticmethod
    def _latency(metrics: Sequence[QueryMetric]) -> dict[str, float | int | None]:
        values = [m.latency_ms for m in metrics if m.status != "error"]
        retrieval = [m.retrieval_ms for m in metrics if m.status != "error" and m.retrieval_ms]
        return {
            "count": len(values),
            "average_ms": sum(values) / len(values) if values else None,
            "p95_ms": percentile(values, 0.95),
            "average_retrieval_ms": sum(retrieval) / len(retrieval) if retrieval else None,
        }

    @staticmethod
    def _daily(metrics: Sequence[QueryMetric]) -> list[dict[str, Any]]:
        today = utcnow().date()
        days = [today - timedelta(days=offset) for offset in reversed(range(WINDOW_DAYS))]
        counts = {(day, mode): 0 for day in days for mode in ("baseline", "agentic")}
        for metric in metrics:
            key = (metric.created_at.date(), metric.mode)
            if key in counts:
                counts[key] += 1
        return [
            {
                "date": day.isoformat(),
                "baseline": counts[day, "baseline"],
                "agentic": counts[day, "agentic"],
            }
            for day in days
        ]
