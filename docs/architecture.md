# Architecture

RunbookLens is one FastAPI process, one React application and two embedded stores. It is built for
one user on one computer.

```mermaid
flowchart LR
    subgraph Browser
        UI[React dashboard]
    end
    subgraph Server["FastAPI process"]
        API[API routes]
        CHAT[Chat service]
        INC[Incident service]
        ING[Ingestion service]
        EVAL[Evaluation service]
        AGENT[LangGraph workflow]
        BASE[Baseline pipeline]
        RET[Hybrid retriever]
        BM25[(BM25 index<br/>in memory)]
        EMB[Embedding model]
        CE[Cross-encoder]
    end
    SQL[(SQLite)]
    VEC[(ChromaDB)]
    FILES[(Uploaded files)]
    LLM[Ollama or an<br/>OpenAI-compatible API]

    UI -- "JSON and server-sent events" --> API
    API --> CHAT & INC & ING & EVAL
    CHAT --> AGENT & BASE
    EVAL --> AGENT & BASE
    AGENT & BASE & INC --> RET
    AGENT & BASE & INC --> LLM
    RET --> VEC & BM25 & EMB & CE
    ING --> EMB & VEC & BM25 & FILES
    CHAT & INC & ING & EVAL --> SQL
```

## Folders

| Folder | Content |
|---|---|
| `backend/app/api` | HTTP routes. They translate requests and hold no logic |
| `backend/app/services` | Use cases: ingestion, chat, incidents, evaluation, settings, dashboard. `container.py` builds and connects everything |
| `backend/app/agents` | The LangGraph workflow, the baseline, prompts, claim checks, source conflicts and injection handling |
| `backend/app/retrieval` | ChromaDB store, BM25 index, rank fusion, reranker and the retriever that combines them |
| `backend/app/ingestion` | File validation, parsers, cleaning and chunking |
| `backend/app/evaluation` | Metrics, experiment runner and the RAGAS judge |
| `backend/app/llm`, `embeddings` | Model providers behind small interfaces |
| `backend/app/database`, `backend/alembic` | Tables, sessions and migrations |
| `frontend/src` | Pages, components, API client and types |
| `evaluations` | Labelled questions and measured results |
| `sample_data` | Synthetic company documents |
| `scripts` | Setup, start, seeding, benchmark and charts |

## Where data lives

SQLite is the source of truth. ChromaDB and BM25 hold derived data that can be rebuilt.

| Table | Purpose |
|---|---|
| `documents`, `chunks` | Files, their hash and status, and the text of each chunk |
| `ingestion_jobs` | Progress and result of each indexing run |
| `conversations`, `messages`, `citations`, `feedback` | Chat history. A citation keeps its excerpt, so old answers stay readable after a document is deleted |
| `incident_reports` | Input after secrets were removed, and the checked report |
| `query_metrics` | One row per answer: mode, status, total time and retrieval time |
| `evaluation_runs` | Benchmark configuration, progress and summary |
| `app_settings` | Values changed on the Settings page |

Alembic migrations run at startup.

## Indexing a file

1. Check the name, type, size and content. The extension must match the real format, and ZIP-based
   formats have a limit for their uncompressed size.
2. Hash the bytes. A file that is already present is refused as a duplicate.
3. Parse it into segments with a page or section, clean the text and split it into chunks.
4. Embed only the chunks whose id is new. The id contains a hash of the text, section and name, so
   unchanged chunks keep their vector when a document is indexed again.
5. Write the new vectors, then the rows in SQLite, then the BM25 entries, and remove old vectors.

One worker thread handles the jobs. When the process stops in the middle, the next start marks the
job as failed and removes vectors that no row refers to.

## Answering a question

`POST /query/stream` starts a worker thread that runs the workflow. Each node reports its start,
its end and its details to a queue, and the route turns them into server-sent events. The browser
shows the draft while it is written, marked as unchecked. The last event has the checked answer as
it was stored. When the browser closes the connection, the next event raises an error in the worker
and the work ends.

The nodes are described in [rag-pipeline.md](rag-pipeline.md).

## Models behind interfaces

`Embedder`, `Reranker` and `LLMClient` are Python protocols. The tests pass fakes, so they need no
network, key or GPU. Settings choose Ollama or an OpenAI-compatible API at run time.

There is no fallback between models. If the chosen model does not answer, the user gets an error
that says so.

## Security

| Risk | Handling |
|---|---|
| API keys | They are read from `.env` on the server. No route returns them, and the UI cannot set them |
| Prompt injection in documents | Sentences that address the model are removed, sources are marked as data, and claims are checked. The model has no tools, so it cannot act |
| Dangerous commands | Nothing is executed. Commands and numbers that no source contains are removed from answers |
| Secrets in pasted logs | Common patterns are replaced before storage and before the model sees them |
| Malicious files | Type and content checks, limits for size, pages and decompression, and generated storage paths |
| Other websites calling the local API | An allow-list for `Host` and CORS. Ports are bound to 127.0.0.1 |
| Model output in the browser | Markdown is rendered without raw HTML, images or links |

There is no login. Do not make the application reachable from a network without adding
authentication, authorization and TLS.

## Limits of this design

- BM25 is kept in memory and scored in Python. That is fine for thousands of chunks, not millions.
- One process owns SQLite, ChromaDB and BM25, so it cannot be scaled to several workers.
- Citations are checked by word overlap and by a language model. Both can be wrong.
