"""Typed state, context and structured outputs of the agent graph."""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field

from app.core.config import RuntimeSettings
from app.llm.provider import LLMClient
from app.retrieval.types import RetrievedChunk, SearchFilters

Category = Literal[
    "knowledge",
    "troubleshooting",
    "comparison",
    "summarization",
    "incident_analysis",
    "out_of_scope",
]
AnswerStatus = Literal["answered", "insufficient_evidence", "out_of_scope"]
Emit = Callable[[dict[str, Any]], None]


# Structured model outputs ------------------------------------------------------------------
# All fields are required, because small models skip optional ones. Labels are used instead of
# booleans, because small models answer booleans with a strong bias.


class QueryClassification(BaseModel):
    category: Category


class StandaloneQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class EvidenceAssessment(BaseModel):
    supporting_quote: str = Field(max_length=1500)
    coverage: Literal["full", "partial", "none"]
    missing: str = Field(max_length=400)


class RewrittenQuery(BaseModel):
    query: str = Field(min_length=1, max_length=400)


class GroundednessCheck(BaseModel):
    unsupported_claims: list[int]


class ClaimVerdict(BaseModel):
    verdict: Literal["supported", "contradicted", "not_mentioned"]


class AnswerQuality(BaseModel):
    reason: str = Field(max_length=600)
    response: Literal["direct", "partial", "unrelated"]


# Graph data -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RoutePlan:
    top_k: int
    balance_documents: bool = False
    # Read these documents from start to end instead of searching for similar passages.
    read_document_ids: tuple[str, ...] = ()


@dataclass(slots=True)
class CitationData:
    marker: int
    document_id: str
    document_name: str
    chunk_id: str
    page: int | None
    section: str | None
    excerpt: str


@dataclass(slots=True)
class AnswerResult:
    status: AnswerStatus
    answer: str
    citations: list[CitationData] = field(default_factory=list)
    category: str | None = None
    standalone_question: str | None = None
    queries: list[str] = field(default_factory=list)
    retrieved: list[RetrievedChunk] = field(default_factory=list)
    context: list[str] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)
    retries: int = 0
    retrieval_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class RunContext:
    """Per-run dependencies. Kept out of the state because they are not data."""

    llm: LLMClient
    params: RuntimeSettings
    filters: SearchFilters
    deadline: float
    emit: Emit | None = None


class AgentState(TypedDict, total=False):
    # Input
    question: str
    history: list[tuple[str, str]]
    # Understanding
    standalone_question: str
    category: Category
    plan: RoutePlan
    # Retrieval loop
    search_query: str
    queries: Annotated[list[str], operator.add]
    vector_hits: list[RetrievedChunk]
    keyword_hits: list[RetrievedChunk]
    candidates: list[RetrievedChunk]
    evidence: list[RetrievedChunk]
    sufficient: bool
    missing: str
    retrieval_attempts: int
    # Generation loop
    context: list[str]
    context_chunks: list[RetrievedChunk]
    draft: str
    generation_attempts: int
    feedback: str
    model_abstained: bool
    unsupported: list[int]
    supported_count: int
    best_draft: dict[str, Any]
    needs_correction: bool
    addresses_question: bool
    # Output
    status: AnswerStatus
    warnings: Annotated[list[str], operator.add]
    checks: Annotated[dict[str, Any], operator.or_]
    trace: Annotated[list[dict[str, Any]], operator.add]
    result: AnswerResult
