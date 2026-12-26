"""Conversations and questions: runs a pipeline and stores the outcome."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.agents.baseline import BaselinePipeline
from app.agents.claims import strip_markers
from app.agents.graph import AgentWorkflow
from app.agents.state import AnswerResult, Emit, RunContext
from app.core.config import RuntimeSettings, Settings
from app.core.errors import AppError, NotFoundError, StoppedError, ValidationFailedError
from app.database.models import (
    Citation,
    Conversation,
    Document,
    Feedback,
    Message,
    QueryMetric,
    utcnow,
)
from app.database.session import Database
from app.llm.provider import LLMClient
from app.retrieval.types import SearchFilters

Mode = Literal["baseline", "agentic"]
HISTORY_MESSAGES = 6


class ChatService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        workflow: AgentWorkflow,
        baseline: BaselinePipeline,
        llm: Callable[[], LLMClient],
        runtime: Callable[[], RuntimeSettings],
    ) -> None:
        self._settings = settings
        self._db = db
        self._workflow = workflow
        self._baseline = baseline
        self._llm = llm
        self._runtime = runtime

    # Questions ----------------------------------------------------------------------------

    def ask(
        self,
        question: str,
        *,
        mode: Mode = "agentic",
        conversation_id: str | None = None,
        filters: SearchFilters | None = None,
        emit: Emit | None = None,
    ) -> Message:
        filters = filters or SearchFilters()
        self._check_documents(filters)
        conversation_id, history = self._open(conversation_id, question, mode)
        llm = self._llm()
        context = RunContext(
            llm=llm,
            params=self._runtime(),
            filters=filters,
            deadline=time.monotonic() + self._settings.query_timeout_seconds,
            emit=emit,
        )
        started = time.perf_counter()
        try:
            if mode == "agentic":
                result = self._workflow.run(question, context, history)
            else:
                result = self._baseline.run(question, context)
        except AppError as error:
            latency = (time.perf_counter() - started) * 1000
            self._store_failure(conversation_id, mode, error, latency)
            raise
        latency = (time.perf_counter() - started) * 1000
        return self._store(conversation_id, mode, result, latency, f"{llm.provider}/{llm.model}")

    def _open(
        self, conversation_id: str | None, question: str, mode: Mode
    ) -> tuple[str, list[tuple[str, str]]]:
        """Store the question first, so it is not lost when the model fails."""
        with self._db.session() as session:
            if conversation_id:
                conversation = session.get(Conversation, conversation_id)
                if conversation is None:
                    raise NotFoundError("The conversation does not exist.")
                previous = session.scalars(
                    select(Message)
                    .where(
                        Message.conversation_id == conversation_id,
                        Message.status.is_distinct_from("error"),
                    )
                    .order_by(Message.created_at.desc())
                    .limit(HISTORY_MESSAGES)
                ).all()
                history = [(m.role, strip_markers(m.content)) for m in reversed(previous)]
                if not history:
                    conversation.title = _title(question)
            else:
                conversation = Conversation(title=_title(question))
                session.add(conversation)
                session.flush()
                history = []
            session.add(
                Message(conversation_id=conversation.id, role="user", content=question, mode=mode)
            )
            conversation.updated_at = utcnow()
            return conversation.id, history

    def _store(
        self, conversation_id: str, mode: Mode, result: AnswerResult, latency: float, model: str
    ) -> Message:
        details: dict[str, Any] = {
            "category": result.category,
            "standalone_question": result.standalone_question,
            "queries": result.queries,
            "trace": result.trace,
            "warnings": result.warnings,
            "checks": result.checks,
            "retries": result.retries,
            "latency_ms": round(latency, 1),
            "retrieval_ms": round(result.retrieval_ms, 1),
            "model": model,
            "retrieved": [
                {**asdict(chunk), "text": chunk.text[:700]} for chunk in result.retrieved[:20]
            ],
        }
        with self._db.session() as session:
            if session.get(Conversation, conversation_id) is None:
                raise NotFoundError("The conversation was deleted before the answer was ready.")
            message = Message(
                conversation_id=conversation_id,
                role="assistant",
                content=result.answer,
                mode=mode,
                status=result.status,
                details=details,
                citations=[Citation(**asdict(citation)) for citation in result.citations],
            )
            session.add(message)
            session.add(
                QueryMetric(
                    mode=mode,
                    status=result.status,
                    category=result.category,
                    latency_ms=latency,
                    retrieval_ms=result.retrieval_ms,
                    retries=result.retries,
                )
            )
            session.get(Conversation, conversation_id).updated_at = utcnow()
            session.flush()
            message_id = message.id
        return self.message(message_id)

    def _store_failure(
        self, conversation_id: str, mode: Mode, error: AppError, latency: float
    ) -> None:
        with self._db.session() as session:
            if session.get(Conversation, conversation_id) is None:
                return
            session.add(
                Message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=error.message,
                    mode=mode,
                    status="error",
                    details={"error_code": error.code, "latency_ms": round(latency, 1)},
                )
            )
            if not isinstance(error, StoppedError):
                session.add(QueryMetric(mode=mode, status="error", latency_ms=latency))

    def _check_documents(self, filters: SearchFilters) -> None:
        if filters.document_ids:
            with self._db.session() as session:
                found = session.scalar(
                    select(func.count()).where(Document.id.in_(filters.document_ids))
                )
            if found != len(set(filters.document_ids)):
                raise ValidationFailedError("A selected document does not exist any more.")

    # Conversations ------------------------------------------------------------------------

    def create_conversation(self, title: str | None = None) -> Conversation:
        with self._db.session() as session:
            conversation = Conversation(title=title or "New conversation")
            session.add(conversation)
        return conversation

    def list_conversations(self, limit: int = 100) -> list[tuple[Conversation, int]]:
        count = (
            select(func.count()).where(Message.conversation_id == Conversation.id).scalar_subquery()
        )
        with self._db.session() as session:
            rows = session.execute(
                select(Conversation, count).order_by(Conversation.updated_at.desc()).limit(limit)
            )
            return [(conversation, total) for conversation, total in rows]

    def conversation(self, conversation_id: str) -> Conversation:
        with self._db.session() as session:
            conversation = session.scalar(
                select(Conversation)
                .where(Conversation.id == conversation_id)
                .options(
                    selectinload(Conversation.messages).selectinload(Message.citations),
                    selectinload(Conversation.messages).selectinload(Message.feedback),
                )
            )
            if conversation is None:
                raise NotFoundError("The conversation does not exist.")
            return conversation

    def delete_conversation(self, conversation_id: str) -> None:
        with self._db.session() as session:
            conversation = session.get(Conversation, conversation_id)
            if conversation is None:
                raise NotFoundError("The conversation does not exist.")
            session.delete(conversation)

    def message(self, message_id: str) -> Message:
        with self._db.session() as session:
            message = session.scalar(
                select(Message)
                .where(Message.id == message_id)
                .options(selectinload(Message.citations), selectinload(Message.feedback))
            )
            if message is None:
                raise NotFoundError("The message does not exist.")
            return message

    def give_feedback(self, message_id: str, rating: str, comment: str | None) -> Feedback:
        with self._db.session() as session:
            message = session.get(Message, message_id)
            if message is None or message.role != "assistant":
                raise NotFoundError("The answer does not exist.")
            feedback = session.scalar(select(Feedback).where(Feedback.message_id == message_id))
            if feedback is None:
                feedback = Feedback(message_id=message_id, rating=rating, comment=comment)
                session.add(feedback)
            else:
                feedback.rating, feedback.comment = rating, comment
        return feedback


def _title(question: str) -> str:
    line = " ".join(question.split())
    return line if len(line) <= 80 else line[:77].rstrip() + "..."
