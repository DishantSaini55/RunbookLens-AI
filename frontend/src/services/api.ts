import type * as T from "../types/api";

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(BASE + path, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("Cannot reach the RunbookLens server. Is it running?", "offline", 0);
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { error?: T.ApiErrorBody } | null;
    const offline = response.status >= 500 && !body?.error;
    throw new ApiError(
      body?.error?.message ??
        (offline ? "Cannot reach the RunbookLens server. Is it running?" : "The request failed."),
      body?.error?.code ?? "http_error",
      response.status,
    );
  }
  return response;
}

async function json<R>(path: string, init?: RequestInit): Promise<R> {
  return (await (await send(path, init)).json()) as R;
}

function withBody(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export interface Question {
  question: string;
  mode: T.Mode;
  conversation_id?: string;
  document_ids?: string[];
}

/** Splits a byte stream into server-sent events. Exported for the tests. */
export function createEventParser(onEvent: (event: T.StreamEvent) => void) {
  let buffer = "";
  return (text: string) => {
    buffer += text;
    let end = buffer.indexOf("\n\n");
    while (end !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      if (block.startsWith("data: ")) onEvent(JSON.parse(block.slice(6)) as T.StreamEvent);
      end = buffer.indexOf("\n\n");
    }
  };
}

export const api = {
  dashboard: () => json<T.Dashboard>("/dashboard"),
  providers: () => json<T.Providers>("/providers"),
  settings: () => json<T.SettingsResponse>("/settings"),
  saveSettings: (values: Partial<T.RuntimeSettings>) =>
    json<T.SettingsResponse>("/settings", withBody("PUT", values)),
  deleteCollection: (name: string) =>
    send(`/collections/${encodeURIComponent(name)}`, { method: "DELETE" }),

  documents: (filters: { search?: string; file_type?: string; status?: string; limit?: number }) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) if (value) query.set(key, String(value));
    return json<{ items: T.Doc[]; total: number }>(`/documents?${query}`);
  },
  chunks: (id: string) => json<T.Chunk[]>(`/documents/${id}/chunks`),
  upload: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return json<{ items: T.UploadItem[] }>("/documents", { method: "POST", body: form });
  },
  reindex: (id: string) => json<T.Job>(`/documents/${id}/reindex`, { method: "POST" }),
  deleteDocument: (id: string) => send(`/documents/${id}`, { method: "DELETE" }),
  jobs: () => json<T.Job[]>("/ingestion/jobs?limit=50"),

  conversations: () => json<T.ConversationSummary[]>("/conversations"),
  conversation: (id: string) => json<T.ConversationDetail>(`/conversations/${id}`),
  deleteConversation: (id: string) => send(`/conversations/${id}`, { method: "DELETE" }),
  feedback: (message_id: string, rating: "up" | "down", comment?: string) =>
    json("/feedback", withBody("POST", { message_id, rating, comment })),

  async ask(body: Question, onEvent: (event: T.StreamEvent) => void, signal: AbortSignal) {
    const response = await send("/query/stream", { ...withBody("POST", body), signal });
    const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
    const parse = createEventParser(onEvent);
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      parse(value);
    }
  },

  incidents: () => json<T.IncidentSummary[]>("/incidents"),
  incident: (id: string) => json<T.Incident>(`/incidents/${id}`),
  createIncident: (body: T.IncidentInput) => json<T.Incident>("/incidents", withBody("POST", body)),
  deleteIncident: (id: string) => send(`/incidents/${id}`, { method: "DELETE" }),
  incidentExportUrl: (id: string, format: "markdown" | "pdf") =>
    `${BASE}/incidents/${id}/export?format=${format}`,

  dataset: () => json<T.Dataset>("/evaluations/dataset"),
  evaluations: () => json<T.Evaluation[]>("/evaluations"),
  startEvaluation: (body: {
    experiments: T.Experiment[];
    question_limit: number | null;
    use_judge: boolean;
  }) => json<T.Evaluation>("/evaluations", withBody("POST", body)),
  evaluationDownloadUrl: (id: string, format: "csv" | "json") =>
    `${BASE}/evaluations/${id}/download?format=${format}`,
};
