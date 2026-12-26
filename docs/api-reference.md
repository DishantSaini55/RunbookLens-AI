# API reference

All routes start with `/api/v1`. The running server has interactive documentation at `/docs`.

Errors always look like this:

```json
{ "error": { "code": "llm_unavailable", "message": "Cannot reach the ollama server.", "details": {} } }
```

| Status | Codes |
|---|---|
| 404 | `not_found` |
| 409 | `conflict`, `duplicate_document` |
| 413 | `file_too_large`, `request_too_large` |
| 415 | `unsupported_file` |
| 422 | `validation_failed`, `corrupt_document` |
| 503, 504 | `llm_unavailable`, `llm_timeout` |

## System

| Method and path | Purpose |
|---|---|
| `GET /health` | State of the database, vector store and keyword index |
| `GET /dashboard` | Numbers for the overview page |
| `GET /providers` | Model availability and ChromaDB collections. Never contains keys |
| `GET /settings`, `PUT /settings` | Read or change model, retrieval and chunk settings |
| `DELETE /collections/{name}` | Delete the collection of an embedding model that is not in use |
| `GET /workflow` | The compiled LangGraph as Mermaid text |

## Documents

| Method and path | Purpose |
|---|---|
| `POST /documents` | Upload up to 20 files in the form field `files`. Each file is accepted or refused on its own |
| `GET /documents` | List with `search`, `file_type`, `status`, `limit` and `offset` |
| `GET /documents/{id}`, `GET /documents/{id}/chunks` | Details and indexed passages |
| `POST /documents/{id}/reindex` | Index again with the current settings |
| `DELETE /documents/{id}` | Remove the file, its rows and its vectors |
| `GET /ingestion/jobs`, `GET /ingestion/jobs/{id}` | Progress |

```bash
curl -F "files=@runbook.pdf" http://127.0.0.1:8000/api/v1/documents
```

## Copilot

| Method and path | Purpose |
|---|---|
| `POST /query` | Ask and wait for the answer |
| `POST /query/stream` | Ask and receive events |
| `POST /conversations`, `GET /conversations` | Create or list |
| `GET /conversations/{id}`, `DELETE /conversations/{id}` | Read with all messages, or delete |
| `POST /feedback` | `message_id`, `rating` (`up` or `down`) and an optional `comment` |

Body of both query routes. Only `question` is required:

```json
{
  "question": "How do I recover the order platform?",
  "mode": "agentic",
  "conversation_id": null,
  "document_ids": [],
  "file_types": []
}
```

`mode` is `agentic` or `baseline`. An answer has one of these states: `answered`,
`insufficient_evidence`, `out_of_scope` or `error`.

Events of the stream, each as one `data:` line with JSON:

| `type` | Other fields |
|---|---|
| `node_started` | `node` |
| `node_finished` | `node`, `duration_ms`, `detail` |
| `draft_started` | `attempt` |
| `draft_token` | `text`. Not checked yet |
| `final` | `message`, as stored |
| `error` | `code`, `message` |

Closing the connection stops the work.

## Incidents

| Method and path | Purpose |
|---|---|
| `POST /incidents` | `title`, `description`, and optionally `logs`, `affected_services`, `document_ids` |
| `GET /incidents`, `GET /incidents/{id}`, `DELETE /incidents/{id}` | History |
| `GET /incidents/{id}/export?format=pdf` | Download as `pdf` or `markdown` |

## Evaluation

| Method and path | Purpose |
|---|---|
| `GET /evaluations/dataset` | Size of the benchmark and available experiments |
| `POST /evaluations` | `experiments` (A to D), `question_limit`, `use_judge`. One run at a time |
| `GET /evaluations`, `GET /evaluations/{id}` | Runs with progress and summary |
| `GET /evaluations/{id}/download?format=csv` | All answers and scores as `csv` or `json` |
