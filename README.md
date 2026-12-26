# RunbookLens AI

**Answers for IT support from your own runbooks, with the evidence next to every statement.**

RunbookLens is a self-hosted copilot for runbooks, policies and incident reports. It combines
keyword and vector search, reranks the results and runs a LangGraph workflow that checks its own
evidence and claims. When the documents do not contain the answer, it says so.

![Copilot with sources](docs/screenshots/copilot.png)

## The problem

During an outage, the right procedure is in one of hundreds of documents. Keyword search misses
passages with other words. A chatbot answers quickly, but may invent a command or quote a procedure
that was replaced two years ago. In operations, a confident wrong command is worse than no answer.

| Situation | What RunbookLens does |
|---|---|
| "The order API returns 503. What do I check first?" | Gives the documented steps and links each one to its passage |
| "What changed between the 2023 and 2025 recovery procedures?" | Reads both and names the document behind each point |
| A new incident with 2,000 log lines | Groups the errors, finds matching runbooks and writes a report for PDF or Markdown |
| "What is the admin password?" | Refuses, because the question cannot be answered from the documents |

It recommends documented actions. It never executes anything.

## Features

- **Copilot**: live progress, streamed drafts, citations with excerpts, all retrieved passages, a
  trace of every workflow step, follow-up questions, feedback, and a choice between the agentic
  workflow and a simple baseline
- **Knowledge base**: PDF, DOCX, TXT, Markdown, CSV and XLSX, with drag and drop, validation,
  duplicate detection, progress, search, filters and reindexing that embeds only what changed
- **Incident analyzer**: structured reports that separate documented facts from inference, remove
  secrets from logs, prefer the newest version of a procedure, and drop commands that a source
  forbids
- **Evaluation**: four pipelines on 57 labelled questions, from the browser or the command line
- **Settings**: model, chunking, retrieval and reranking at run time. Keys stay on the server
- **Local by default**: with Ollama, no document leaves the computer

| | |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Workflow trace](docs/screenshots/workflow.png) |
| ![Incident report](docs/screenshots/incident.png) | ![Evaluation](docs/screenshots/evaluation.png) |
| ![Knowledge base](docs/screenshots/knowledge.png) | ![Settings](docs/screenshots/settings.png) |

## Results

Measured on 41 held-out questions with `qwen2.5:3b` on one laptop. No number here is an estimate.

| | A: Vector | B: + BM25 and RRF | C: + reranking | D: Agentic |
|---|---|---|---|---|
| Recall@5 | 88% | 92% | 94% | 91% |
| MRR | 0.79 | 0.85 | 0.92 | 0.92 |
| Key facts | 79% | 85% | 83% | 83% |
| Citation correctness | 81% | 78% | 79% | 81% |
| Refusal accuracy | 93% | 98% | 95% | 93% |
| Average time | 0.6 s | 0.7 s | 1.1 s | 4.2 s |
| P95 time | 1.2 s | 2.5 s | 2.0 s | 12.7 s |

![Retrieval quality](docs/images/benchmark-retrieval.svg)

- **Better retrieval helped.** From A to C, the first relevant passage moved up (MRR 0.79 to 0.92).
  This difference is larger than chance would explain.
- **The agentic workflow did not beat pipeline C** on these questions. It was about four times
  slower, and it refused one more question that it could have answered. For short questions with a
  small model, C is the better choice.
- What D adds is not in this table: follow-up questions, repeated searches, removal of unsupported
  claims, and a trace that shows why an answer was given or refused.
- All four refused every unanswerable question and resisted all injection tests. The question set is
  small, so this does not mean that they always will.

Method, all metrics, uncertainty and limits: [evaluation](docs/evaluation.md). Raw data:
[evaluations/reports/latest](evaluations/reports/latest).

## How it works

```mermaid
flowchart LR
    UI[React dashboard] -- "JSON, server-sent events" --> API[FastAPI]
    API --> AGENT[LangGraph workflow]
    API --> ING[Ingestion]
    API --> INC[Incident analyzer]
    AGENT & INC --> RET[Hybrid retriever]
    AGENT & INC --> LLM[Ollama or OpenAI API]
    RET --> V[(ChromaDB)]
    RET --> B[(BM25)]
    RET --> CE[Cross-encoder]
    ING --> V & B
    API & ING --> S[(SQLite)]
```

**Hybrid retrieval.** Vector search finds passages with the same meaning. BM25 finds exact terms
such as `DB-1001` or `max_connections`. Reciprocal Rank Fusion joins both lists by rank, because
their scores have different scales. A cross-encoder then reads the question together with each of the
best 15 passages and puts them in order.

**ChromaDB** stores the vectors on disk, in one collection per embedding model, since vectors of
different models cannot be compared. SQLite is the source of truth. After a crash, the vectors are
compared with it and repaired.

**The workflow** has two bounded loops: it can search again and write again.

```mermaid
flowchart TD
    Q([Question]) --> C[Classify and route]
    C -- outside the documents --> F
    C --> R[Retrieve, fuse, rerank, grade]
    R --> E{Evidence enough?}
    E -- "no" --> W[Rewrite the search] --> R
    E -- "no retries left" --> F
    E -- "yes" --> G[Write the answer from numbered sources]
    G --> V{Citations and claims valid?}
    V -- "no" --> G
    V -- "yes" --> A{Answers the question?}
    A -- "no" --> W
    A -- "yes" --> F([Final answer or refusal])
```

The evidence check asks the model for a quote and then looks for that quote in the sources. Numbers
and commands are checked by exact rules, other claims by the model one at a time. Claims that fail
are removed, and the user sees that.

More detail: [architecture](docs/architecture.md), [RAG pipeline](docs/rag-pipeline.md),
[interview guide](docs/interview-guide.md).

## Technology

| Area | Used |
|---|---|
| Retrieval | ChromaDB, rank-bm25, Sentence Transformers (`bge-small-en-v1.5`, `ms-marco-MiniLM-L-6-v2`) |
| Workflow | LangGraph, LangChain |
| Models | Ollama (default `qwen2.5:3b`) or an OpenAI-compatible API |
| Backend | Python 3.11, FastAPI, Pydantic, SQLAlchemy, Alembic, SQLite |
| Frontend | React, TypeScript, Vite, Tailwind CSS, Recharts, Lucide |
| Quality | Pytest, Vitest, Ruff, RAGAS, GitHub Actions |
| Operation | Docker Compose, nginx |

## Installation

### Windows

You need Python 3.11, Node.js 22.12 or newer, and [Ollama](https://ollama.com).

```powershell
git clone https://github.com/DishantSaini55/RunbookLens-AI.git
cd RunbookLens-AI
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
ollama pull qwen2.5:3b
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

Open <http://127.0.0.1:5173>. To load the sample documents, use a second terminal:

```powershell
.venv\Scripts\python.exe scripts\seed_documents.py
```

### Docker

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8080>. Ollama runs on your computer, or in a container with
`docker compose --profile ollama up --build`. Data is kept in named volumes.

Linux, macOS, backup and common problems: [deployment](docs/deployment.md).

### Configuration

Copy `.env.example` to `.env`. Every value is explained there.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama` or `openai` |
| `LLM_MODEL` | `qwen2.5:3b` | Model name |
| `OPENAI_API_KEY` | empty | Only for `openai`. Never sent to the browser |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Index the documents again after a change |
| `TOP_K`, `CANDIDATE_K`, `RERANK_K` | 5, 20, 15 | Can also be changed on the Settings page |

## API

| Route | Purpose |
|---|---|
| `POST /api/v1/documents` | Upload files |
| `POST /api/v1/query`, `/query/stream` | Ask a question |
| `POST /api/v1/incidents` | Analyze an incident |
| `POST /api/v1/evaluations` | Start a benchmark |

Interactive documentation is at <http://127.0.0.1:8000/docs>. All routes: [API
reference](docs/api-reference.md).

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
npm test --prefix frontend
```

The tests replace all models with fakes, so they need no key, GPU or download. They cover parsers,
search, fusion, every branch of the workflow, claim checks, the API, crash recovery and the metrics.

One extra test runs the whole path with your real model:

```powershell
$env:RUN_REAL_LLM_TESTS = "1"; .venv\Scripts\python.exe -m pytest -m real_llm
```

## Limits

- **One user, no login.** Ports are bound to this computer. Do not expose them.
- **A small model makes mistakes.** The checks catch many of them, not all. A person must review
  every step.
- **The benchmark is small and synthetic.** See [evaluation](docs/evaluation.md).
- Scanned PDFs need OCR first. Tables in PDFs are read as text.
- BM25 is kept in memory, which suits thousands of passages and not millions.
- Newer versions of a document are recognized by a year or version in the file name.

## Ideas for later

Accounts with permissions per document, OCR, connectors for wikis and ticket systems, a larger
question set from real users, and use of the feedback to find gaps in the documents.

## Acknowledgements

- [Advanced-RAG-LangGraph](https://github.com/chitralputhran/Advanced-RAG-LangGraph) by Chitral
  Puthran (MIT) was studied as an educational reference for agentic RAG. No code was copied.
- Yan et al., [Corrective Retrieval Augmented Generation](https://arxiv.org/abs/2401.15884)
- Asai et al., [Self-RAG](https://arxiv.org/abs/2310.11511)
- Cormack, Clarke and Buettcher, *Reciprocal Rank Fusion outperforms Condorcet and individual Rank
  Learning Methods*, SIGIR 2009
- Es et al., [RAGAS](https://arxiv.org/abs/2309.15217)

The company "Halvorsen Freight" and all sample documents are invented.

## License

[MIT](LICENSE). Models have their own licenses. `qwen2.5:3b` is under the Qwen Research License,
which does not allow commercial use. Choose another model for that, for example `qwen2.5:7b`
(Apache 2.0).
