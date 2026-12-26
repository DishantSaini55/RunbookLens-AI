"""Request and response models of the HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import RuntimeSettings
from app.llm.provider import ProviderHealth


class FromRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}


class ErrorResponse(BaseModel):
    error: ErrorBody


class DocumentOut(FromRow):
    id: str
    name: str
    file_type: str
    size_bytes: int
    sha256: str
    status: str
    error: str | None
    page_count: int | None
    chunk_count: int
    chunk_size: int | None
    chunk_overlap: int | None
    embedding_model: str | None
    uploaded_at: datetime
    indexed_at: datetime | None


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    total: int


class ChunkOut(FromRow):
    id: str
    text: str
    page: int | None
    section: str | None


class JobOut(FromRow):
    id: str
    document_id: str | None
    document_name: str
    kind: str
    status: str
    stage: str
    progress: int
    embedded_chunks: int
    reused_chunks: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class UploadItem(BaseModel):
    filename: str
    accepted: bool
    document: DocumentOut | None = None
    job: JobOut | None = None
    error: ErrorBody | None = None


class UploadResponse(BaseModel):
    items: list[UploadItem]


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    mode: Literal["baseline", "agentic"] = "agentic"
    conversation_id: str | None = Field(default=None, max_length=32)
    document_ids: list[str] = Field(default_factory=list, max_length=50)
    file_types: list[Literal["pdf", "docx", "txt", "md", "csv", "xlsx"]] = Field(
        default_factory=list
    )

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The question is empty")
        return value.strip()


class CitationOut(FromRow):
    marker: int
    document_id: str
    document_name: str
    chunk_id: str
    page: int | None
    section: str | None
    excerpt: str


class FeedbackOut(FromRow):
    message_id: str
    rating: str
    comment: str | None


class MessageOut(FromRow):
    id: str
    conversation_id: str
    role: str
    content: str
    mode: str | None
    status: str | None
    details: dict[str, Any] | None
    citations: list[CitationOut]
    feedback: FeedbackOut | None
    created_at: datetime


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationOut(FromRow):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationSummary(ConversationOut):
    message_count: int


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class FeedbackIn(BaseModel):
    message_id: str = Field(max_length=32)
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=2000)


class IncidentSummary(FromRow):
    id: str
    title: str
    status: str
    model: str
    latency_ms: float
    created_at: datetime


class IncidentOut(IncidentSummary):
    request: dict[str, Any]
    report: dict[str, Any]
    citations: list[CitationOut]


class EvaluationRequest(BaseModel):
    experiments: list[Literal["A", "B", "C", "D"]] = Field(default=["A", "B", "C", "D"])
    question_limit: int | None = Field(default=None, ge=1, le=500)
    use_judge: bool = False


class EvaluationOut(FromRow):
    id: str
    status: str
    progress: int
    stage: str
    config: dict[str, Any]
    summary: dict[str, Any] | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm_provider: Literal["ollama", "openai"] | None = None
    llm_model: str | None = Field(default=None, max_length=200)
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    top_k: int | None = None
    candidate_k: int | None = None
    rerank_enabled: bool | None = None
    rerank_k: int | None = None
    max_context_chars: int | None = None
    relevance_threshold: float | None = None
    max_retries: int | None = None


class SettingsOut(BaseModel):
    values: RuntimeSettings
    defaults: RuntimeSettings
    embedding_model: str
    reranker_model: str
    max_upload_mb: int
    documents_to_reindex: int


class ProvidersOut(BaseModel):
    llm: ProviderHealth
    embedding_model: str
    embedding_loaded: bool
    reranker_model: str
    reranker_loaded: bool
    collections: list[dict[str, Any]]


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: bool
    vector_store: bool
    vectors: int
    keyword_index: int


class DailyCount(BaseModel):
    date: str
    baseline: int
    agentic: int


class DashboardOut(FromRow):
    totals: dict[str, int]
    latency: dict[str, dict[str, float | int | None]]
    outcomes: dict[str, int]
    daily: list[DailyCount]
    recent_conversations: list[ConversationOut]
    recent_reports: list[IncidentSummary]
    recent_jobs: list[JobOut]
    latest_evaluation: EvaluationOut | None
