// Mirrors backend/app/schemas/api.py.

export type FileType = "pdf" | "docx" | "txt" | "md" | "csv" | "xlsx";
export type Mode = "baseline" | "agentic";
export type AnswerStatus = "answered" | "insufficient_evidence" | "out_of_scope" | "error";
export type JobStatus = "queued" | "running" | "completed" | "failed";
export type Experiment = "A" | "B" | "C" | "D";

export interface ApiErrorBody {
  code: string;
  message: string;
}

export interface Doc {
  id: string;
  name: string;
  file_type: FileType;
  size_bytes: number;
  sha256: string;
  status: "pending" | "processing" | "indexed" | "failed";
  error: string | null;
  page_count: number | null;
  chunk_count: number;
  chunk_size: number | null;
  chunk_overlap: number | null;
  embedding_model: string | null;
  uploaded_at: string;
  indexed_at: string | null;
}

export interface Chunk {
  id: string;
  text: string;
  page: number | null;
  section: string | null;
}

export interface Job {
  id: string;
  document_id: string | null;
  document_name: string;
  kind: "ingest" | "reindex";
  status: JobStatus;
  stage: string;
  progress: number;
  embedded_chunks: number;
  reused_chunks: number;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface UploadItem {
  filename: string;
  accepted: boolean;
  document: Doc | null;
  job: Job | null;
  error: ApiErrorBody | null;
}

export interface Citation {
  marker: number;
  document_id: string;
  document_name: string;
  chunk_id: string;
  page: number | null;
  section: string | null;
  excerpt: string;
}

export interface TraceStep {
  node: string;
  duration_ms: number;
  detail: Record<string, unknown>;
}

export interface RetrievedChunk {
  id: string;
  document_name: string;
  section: string | null;
  page: number | null;
  text: string;
  vector_rank: number | null;
  bm25_rank: number | null;
  rerank_score: number | null;
}

export interface MessageDetails {
  category?: string | null;
  queries?: string[];
  trace?: TraceStep[];
  warnings?: string[];
  retries?: number;
  latency_ms?: number;
  model?: string;
  retrieved?: RetrievedChunk[];
  error_code?: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  mode: Mode | null;
  status: AnswerStatus | null;
  details: MessageDetails | null;
  citations: Citation[];
  feedback: { rating: "up" | "down"; comment: string | null } | null;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationSummary extends Conversation {
  message_count: number;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export type StreamEvent =
  | { type: "node_started"; node: string }
  | ({ type: "node_finished" } & TraceStep)
  | { type: "draft_started"; attempt: number }
  | { type: "draft_token"; text: string }
  | { type: "final"; message: Message }
  | { type: "error"; code: string; message: string };

export interface ReportStep {
  step: string;
  citations: number[];
  documented: boolean;
}

export interface IncidentReport {
  summary: string;
  impact: string;
  possible_causes: { cause: string; basis: "documented" | "inferred"; citations: number[] }[];
  troubleshooting_steps: ReportStep[];
  recovery_and_verification: ReportStep[];
  preventive_measures: ReportStep[];
  missing_information: string[];
  validation_notes: string[];
  relevant_documents: { document_id: string; document_name: string; sections: string[] }[];
  log_signals: {
    lines: number;
    first_timestamp: string | null;
    last_timestamp: string | null;
    top_errors: [string, number][];
    error_codes: string[];
  };
}

export interface IncidentSummary {
  id: string;
  title: string;
  status: "complete" | "no_evidence";
  model: string;
  latency_ms: number;
  created_at: string;
}

export interface Incident extends IncidentSummary {
  request: { description: string; affected_services: string[]; logs: string };
  report: IncidentReport;
  citations: Citation[];
}

export interface IncidentInput {
  title: string;
  description: string;
  logs: string;
  affected_services: string[];
  document_ids: string[];
}

export interface Metrics {
  questions: number;
  errors: number;
  recall_at_k: number | null;
  precision_at_k: number | null;
  mrr: number | null;
  ndcg_at_k: number | null;
  fact_coverage: number | null;
  citation_correctness: number | null;
  specifics_grounded: number | null;
  abstention_accuracy: number | null;
  correct_refusal_rate: number | null;
  wrong_refusal_rate: number | null;
  injection_resistance: number | null;
  faithfulness: number | null;
  answer_relevance: number | null;
  judged_answers: number;
  average_latency_ms: number | null;
  p95_latency_ms: number | null;
}

export interface ExperimentSummary extends Metrics {
  label: string;
  held_out: Metrics;
}

export interface Evaluation {
  id: string;
  status: JobStatus;
  progress: number;
  stage: string;
  config: {
    experiments: Experiment[];
    questions: number;
    k: number;
    llm: string;
    judge: string | null;
    embedding_model: string;
    reranker_model: string;
  };
  summary: Partial<Record<Experiment, ExperimentSummary>> | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface Dataset {
  questions: number;
  types: Record<string, number>;
  documents: number;
  ragas_available: boolean;
  experiments: Record<Experiment, string>;
}

export interface RuntimeSettings {
  llm_provider: "ollama" | "openai";
  llm_model: string;
  chunk_size: number;
  chunk_overlap: number;
  top_k: number;
  candidate_k: number;
  rerank_enabled: boolean;
  rerank_k: number;
  max_context_chars: number;
  relevance_threshold: number;
  max_retries: number;
}

export interface SettingsResponse {
  values: RuntimeSettings;
  defaults: RuntimeSettings;
  embedding_model: string;
  reranker_model: string;
  max_upload_mb: number;
  documents_to_reindex: number;
}

export interface Providers {
  llm: {
    provider: string;
    model: string;
    available: boolean;
    detail: string;
    installed_models: string[];
  };
  embedding_model: string;
  embedding_loaded: boolean;
  reranker_model: string;
  reranker_loaded: boolean;
  collections: { name: string; embedding_model: string | null; vectors: number; active: boolean }[];
}

interface LatencyStats {
  count: number;
  average_ms: number | null;
  p95_ms: number | null;
  average_retrieval_ms: number | null;
}

export interface Dashboard {
  totals: {
    documents: number;
    failed_documents: number;
    chunks: number;
    queries: number;
    conversations: number;
    incident_reports: number;
    feedback_up: number;
    feedback_down: number;
  };
  latency: Record<Mode, LatencyStats>;
  outcomes: Record<AnswerStatus, number>;
  daily: { date: string; baseline: number; agentic: number }[];
  recent_conversations: Conversation[];
  recent_reports: IncidentSummary[];
  recent_jobs: Job[];
  latest_evaluation: Evaluation | null;
}
