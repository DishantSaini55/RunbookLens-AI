"""Incident analyzer: evidence from runbooks and past incidents, then a checked report."""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Callable
from itertools import chain, zip_longest
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.agents import prompts
from app.agents.claims import best_excerpt, invented_specifics, lexical_support, split_claims
from app.agents.conflicts import drop_older_versions, forbidden_command, retells_event
from app.agents.grounding import (
    ATTACH_SUPPORT,
    OVERRULE_SUPPORT,
    build_context,
    confirm_claim,
    render_context,
    titled_sources,
)
from app.agents.guard import neutralize, redact_secrets
from app.core.config import RuntimeSettings, Settings
from app.core.errors import NotFoundError, QueryTimeoutError
from app.database.models import Citation, IncidentReport
from app.database.session import Database
from app.llm.provider import LLMClient
from app.retrieval.retriever import HybridRetriever
from app.retrieval.types import RetrievedChunk, SearchFilters

MAX_LOG_LINES_IN_PROMPT = 40
COPY_SUPPORT = 0.8  # share of words from which a sentence counts as copied


class IncidentRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=8000)
    logs: str = Field(default="", max_length=200_000)
    affected_services: list[str] = Field(default_factory=list, max_length=20)
    document_ids: list[str] = Field(default_factory=list, max_length=20)


# What the model fills in. Short lists keep small local models inside the schema.


# Sources come first in each item: the model then writes from a source it has already chosen.


class DraftCause(BaseModel):
    source_ids: list[int] = Field(max_length=6)
    basis: Literal["documented", "inferred"]
    cause: str = Field(max_length=500)


class DraftStep(BaseModel):
    source_ids: list[int] = Field(max_length=6)
    step: str = Field(max_length=500)


class IncidentDraft(BaseModel):
    summary: str = Field(max_length=1500)
    impact: str = Field(max_length=1000)
    possible_causes: list[DraftCause] = Field(max_length=5)
    troubleshooting_steps: list[DraftStep] = Field(max_length=10)
    recovery_and_verification: list[DraftStep] = Field(max_length=8)
    preventive_measures: list[DraftStep] = Field(max_length=6)
    missing_information: list[str] = Field(max_length=8)


class LogSignals(BaseModel):
    lines: int = 0
    first_timestamp: str | None = None
    last_timestamp: str | None = None
    top_errors: list[tuple[str, int]] = []
    error_codes: list[str] = []


_LEVEL = re.compile(r"\b(?:ERROR|FATAL|CRITICAL|PANIC|SEVERE|WARN(?:ING)?|Exception|Traceback)\b")
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
)
_CODE = re.compile(
    r"\b(?:[A-Z][A-Z0-9]+(?:[-_][A-Z0-9]+)+|[A-Z][a-zA-Z]+(?:Error|Exception)|HTTP[ /]?[45]\d{2})\b"
)
_VARIABLE = re.compile(
    r"\b(?![45]\d\d\b)(?:0x[0-9a-f]+|[0-9a-f]{8}-[0-9a-f-]{27}|\d+(?:\.\d+)*)\b", re.IGNORECASE
)

_TABLE_ROW = re.compile(r"\w: [^|`\n]+ \| \w[\w ]*: ")


def analyze_logs(logs: str) -> LogSignals:
    """Count error messages after masking values, so repeated errors group together."""
    lines = [line for line in logs.splitlines() if line.strip()]
    timestamps = _TIMESTAMP.findall(logs)
    messages: Counter[str] = Counter()
    for line in lines:
        if _LEVEL.search(line):
            text = _TIMESTAMP.sub("", line)
            messages[re.sub(r"\s+", " ", _VARIABLE.sub("#", text)).strip()[:200]] += 1
    return LogSignals(
        lines=len(lines),
        first_timestamp=min(timestamps, default=None),
        last_timestamp=max(timestamps, default=None),
        top_errors=messages.most_common(5),
        error_codes=[code for code, _ in Counter(_CODE.findall(logs)).most_common(8)],
    )


class IncidentService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        retriever: HybridRetriever,
        llm: Callable[[], LLMClient],
        runtime: Callable[[], RuntimeSettings],
    ) -> None:
        self._settings = settings
        self._db = db
        self._retriever = retriever
        self._llm = llm
        self._runtime = runtime

    def analyze(self, request: IncidentRequest) -> IncidentReport:
        started = time.perf_counter()
        request = request.model_copy(
            update={
                "description": redact_secrets(request.description),
                "logs": redact_secrets(request.logs),
            }
        )
        params = self._runtime()
        llm = self._llm()
        signals = analyze_logs(request.logs)
        evidence, outdated = drop_older_versions(self._collect_evidence(request, signals, params))
        texts, chunks, _ = build_context(evidence, params.max_context_chars)
        messages = self._messages(request, signals, texts, chunks)
        draft = llm.structured(messages, IncidentDraft)
        if chunks and not (draft.troubleshooting_steps or draft.recovery_and_verification):
            # Small models sometimes retell a past incident and stop. Ask once more for the steps.
            draft = llm.structured([*messages, ("human", prompts.INCIDENT_STEPS)], IncidentDraft)
        services = ", ".join(request.affected_services)
        given = f"{request.title}\n{services}\n{request.description}\n{request.logs}"

        def supported(claim: str, sources: list[str]) -> bool:
            overlap = max(lexical_support(claim, source) for source in sources)
            return overlap >= OVERRULE_SUPPORT or confirm_claim(claim, sources, llm)

        report, citations = _validate(
            draft, texts, chunks, given, request.description[:600], supported
        )
        report["validation_notes"].extend(
            f"{name} was left out because a newer version of it was found." for name in outdated
        )
        elapsed = time.perf_counter() - started
        if elapsed > self._settings.query_timeout_seconds:
            raise QueryTimeoutError("The report took longer than the configured time limit.")
        report["log_signals"] = signals.model_dump()
        stored_request = request.model_dump()
        stored_request["logs"] = request.logs[:20_000]
        row = IncidentReport(
            title=request.title,
            status="complete" if chunks else "no_evidence",
            request=stored_request,
            report=report,
            model=f"{llm.provider}/{llm.model}",
            latency_ms=round(elapsed * 1000, 1),
            citations=[Citation(**citation) for citation in citations],
        )
        with self._db.session() as session:
            session.add(row)
        return self.get(row.id)

    def _collect_evidence(
        self, request: IncidentRequest, signals: LogSignals, params: RuntimeSettings
    ) -> list[RetrievedChunk]:
        """Search for each signal on its own and take the best passage of each in turn.

        One ranking over all signals would let the most frequent symptom, such as HTTP 503, push
        out the passages about its cause.
        """
        filters = SearchFilters(document_ids=tuple(request.document_ids))
        description = f"{request.title}. {request.description[:500]}"
        queries = [description]
        if request.affected_services:
            queries.append(f"{' '.join(request.affected_services)} {request.title}")
        if signals.error_codes:
            queries.append(" ".join(signals.error_codes[:5]))
        queries.extend(message for message, _ in signals.top_errors[:2])
        rankings: list[list[RetrievedChunk]] = []
        for query in queries:
            result = self._retriever.retrieve(
                query, strategy="hybrid_rerank", params=params, filters=filters, top_k=6
            )
            rankings.append(
                [c for c in result.chunks if (c.rerank_score or 0.0) >= params.relevance_threshold]
            )
        chosen: dict[str, RetrievedChunk] = {}
        for chunk in chain.from_iterable(zip_longest(*rankings)):
            if chunk is not None:
                chosen.setdefault(chunk.id, chunk)
        return list(chosen.values())[: max(params.top_k + 3, 8)]

    @staticmethod
    def _messages(
        request: IncidentRequest,
        signals: LogSignals,
        texts: list[str],
        chunks: list[RetrievedChunk],
    ) -> list[tuple[str, str]]:
        lines = [line for line in request.logs.splitlines() if line.strip()]
        important = [line for line in lines if _LEVEL.search(line)] or lines
        excerpt, _ = neutralize("\n".join(x[:300] for x in important[:MAX_LOG_LINES_IN_PROMPT]))
        description, _ = neutralize(request.description)
        frequent = "\n".join(f"{count}x {message}" for message, count in signals.top_errors)
        sources = render_context(texts, chunks) if chunks else "No relevant source was found."
        return [
            ("system", prompts.INCIDENT),
            (
                "human",
                f"<sources>\n{sources}\n</sources>\n\n"
                f"Incident title: {request.title}\n"
                f"Affected services: {', '.join(request.affected_services) or 'not stated'}\n"
                f"Description:\n{description}\n\n"
                f"<logs>\n{excerpt or 'none provided'}\n</logs>\n"
                f"Most frequent errors:\n{neutralize(frequent)[0] or 'none'}\n\n"
                "Write the incident report. Take every step from a source, with its commands, and "
                "put the number of that source in source_ids. Leave a list empty when no source "
                "has a step for it.",
            ),
        ]

    def get(self, report_id: str) -> IncidentReport:
        with self._db.session() as session:
            report = session.scalar(
                select(IncidentReport)
                .where(IncidentReport.id == report_id)
                .options(selectinload(IncidentReport.citations))
            )
            if report is None:
                raise NotFoundError("The incident report does not exist.")
            return report

    def list(self, limit: int = 50) -> list[IncidentReport]:
        with self._db.session() as session:
            return list(
                session.scalars(
                    select(IncidentReport)
                    .order_by(IncidentReport.created_at.desc())
                    .limit(limit)
                    .options(selectinload(IncidentReport.citations))
                )
            )

    def delete(self, report_id: str) -> None:
        with self._db.session() as session:
            report = session.get(IncidentReport, report_id)
            if report is None:
                raise NotFoundError("The incident report does not exist.")
            session.delete(report)


def _validate(
    draft: IncidentDraft,
    texts: list[str],
    chunks: list[RetrievedChunk],
    given: str,
    description: str,
    supported: Callable[[str, list[str]], bool],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Keep only what the evidence allows.

    * The summary and the impact describe this incident, so the user's input must support them. A
      source about a past incident does not count.
    * Source numbers that do not exist, or do not support the statement, are removed.
    * A "documented" cause without a source becomes "inferred".
    * A step is marked as general advice when it has no source, and dropped when it contains a
      command or number that neither a source nor the user's own input contains, or a command
      that a source forbids.
    """
    numbering: dict[int, int] = {}
    citing: dict[int, list[str]] = {}
    notes: list[str] = []
    titled = titled_sources(texts, chunks)

    def cite(source_ids: list[int], text: str) -> list[int]:
        known = [source for source in dict.fromkeys(source_ids) if 1 <= source <= len(chunks)]
        if not known or not supported(text, [titled[source - 1] for source in known]):
            # The model may have named the wrong source. Accept another one on a clear match.
            overlap, best = max(
                ((lexical_support(text, source), -i) for i, source in enumerate(titled, 1)),
                default=(0.0, 0),
            )
            if overlap < ATTACH_SUPPORT:
                return []
            known = [-best]
        markers = []
        for source in known:
            markers.append(numbering.setdefault(source, len(numbering) + 1))
            citing.setdefault(source, []).append(text)
        return markers

    def copied(claim: str) -> bool:
        """The sentence comes from a source and not from the input."""
        from_source = max((lexical_support(claim, source) for source in titled), default=0.0)
        return from_source >= COPY_SUPPORT and lexical_support(claim, given) < COPY_SUPPORT

    def about_this_incident(text: str, field: str) -> str:
        kept = [
            claim.text
            for claim in split_claims(text)
            if not invented_specifics(claim.text, [given])
            and not copied(claim.text)
            and supported(claim.text, [given])
        ]
        if len(kept) < len(split_claims(text)):
            notes.append(f"Statements that your input does not support were removed from {field}.")
        return " ".join(kept)

    causes = []
    for cause in draft.possible_causes:
        markers = cite(cause.source_ids, cause.cause)
        documented = cause.basis == "documented" and bool(markers)
        causes.append(
            {
                "cause": cause.cause,
                "basis": "documented" if documented else "inferred",
                "citations": markers,
            }
        )

    seen: set[str] = set()

    def steps(items: list[DraftStep]) -> list[dict[str, Any]]:
        kept = []
        for draft_step in items:
            step = re.sub(r"^\s*\d{1,2}[.)]\s+", "", draft_step.step)
            item = draft_step.model_copy(update={"step": step})  # the report numbers the steps
            key = re.sub(r"\W+", " ", item.step).strip().lower()
            if key in seen or _TABLE_ROW.search(item.step):
                continue  # a repeated step, or a copied table row, which is no action
            seen.add(key)
            invented = invented_specifics(item.step, [*titled, given])
            if invented:
                notes.append(
                    "A suggested step was removed because no source contains: "
                    + ", ".join(invented[:3])
                )
                continue
            if command := forbidden_command(item.step, texts):
                notes.append(
                    f"A suggested step was removed because a source says not to run: {command}"
                )
                continue
            best = max(
                range(len(titled)),
                key=lambda i: lexical_support(item.step, titled[i]),
                default=None,
            )
            if best is not None and retells_event(item.step, chunks[best].document_name):
                continue
            markers = cite(item.source_ids, item.step)
            kept.append({"step": item.step, "citations": markers, "documented": bool(markers)})
        return kept

    report = {
        "summary": about_this_incident(draft.summary, "the summary") or description,
        "impact": about_this_incident(draft.impact, "the impact")
        or "Your input does not clearly state an impact.",
        "possible_causes": causes,
        "troubleshooting_steps": steps(draft.troubleshooting_steps),
        "recovery_and_verification": steps(draft.recovery_and_verification),
        "preventive_measures": steps(draft.preventive_measures),
        "missing_information": draft.missing_information,
        "validation_notes": notes,
    }
    if not chunks:
        report["validation_notes"].append(
            "No runbook or past incident matched. All content is inferred from the input."
        )
    documents: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        entry = documents.setdefault(
            chunk.document_id,
            {
                "document_id": chunk.document_id,
                "document_name": chunk.document_name,
                "sections": [],
            },
        )
        if chunk.section and chunk.section not in entry["sections"]:
            entry["sections"].append(chunk.section)
    report["relevant_documents"] = list(documents.values())
    citations = []
    for source, marker in numbering.items():
        chunk = chunks[source - 1]
        citations.append(
            {
                "marker": marker,
                "document_id": chunk.document_id,
                "document_name": chunk.document_name,
                "chunk_id": chunk.id,
                "page": chunk.page,
                "section": chunk.section,
                "excerpt": best_excerpt(texts[source - 1], citing[source]),
            }
        )
    return report, citations
