# Installation and operation

## Requirements

- Python 3.11 and Node.js 22.12 or newer, or Docker
- About 4 GB of disk for Python packages and models, plus 2 GB for the language model
- [Ollama](https://ollama.com), or a key for an OpenAI-compatible API
- A GPU helps the language model. The embedding and reranking models run on the CPU

## Windows without Docker

```powershell
git clone https://github.com/DishantSaini55/RunbookLens-AI.git
cd RunbookLens-AI
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
ollama pull qwen2.5:3b
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

Open <http://127.0.0.1:5173>. To load the sample documents, run this in a second terminal:

```powershell
.venv\Scripts\python.exe scripts\seed_documents.py
```

Use a short folder such as `C:\dev`. Some Node.js tools fail when the full path is longer than 260
characters.

## Linux and macOS without Docker

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0   # Linux
# pip install torch==2.16.0                                                  # macOS
pip install -r backend/requirements-dev.txt
npm ci --prefix frontend
cp .env.example .env
ollama pull qwen2.5:3b

(cd backend && uvicorn app.main:app --port 8000) &
npm run dev --prefix frontend
```

## Docker

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8080>. The backend waits for no model: without one the pages work, and
questions return an error that says what is missing.

Ollama can run in three places:

| Place | What to do |
|---|---|
| On this computer, with Docker Desktop | Nothing. The container uses `host.docker.internal` |
| On this computer, with Docker on Linux | Start Ollama with `OLLAMA_HOST=0.0.0.0` and block port 11434 from other computers in the firewall |
| In a container | `docker compose --profile ollama up --build`. It downloads the model and runs on the CPU |

RAGAS is not in the default image. Add it with:

```bash
docker compose build --build-arg REQUIREMENTS=requirements-eval.txt backend
```

### Data

| Volume | Content |
|---|---|
| `app-data` | SQLite, ChromaDB, uploaded files, evaluation results |
| `model-cache` | Embedding and reranking models |
| `ollama-models` | Language models of the optional container |

`docker compose down` keeps the volumes. `docker compose down --volumes` deletes them.

For a backup, stop the application and copy the data folder or volume. SQLite, ChromaDB and the
uploads belong together.

## Configuration

Copy `.env.example` to `.env`. The file explains every value. The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama` or `openai` |
| `LLM_MODEL` | `qwen2.5:3b` | Model name at the provider |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Outside Docker. On Windows, `localhost` adds about two seconds to each new connection |
| `DOCKER_OLLAMA_URL` | `http://host.docker.internal:11434` | Inside Docker |
| `OPENAI_API_KEY` | empty | Only on the server. It is never sent to the browser |
| `OPENAI_BASE_URL` | OpenAI | Any compatible API |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | After a change, index the documents again |
| `MODEL_DEVICE` | `cpu` | `cuda` needs a CUDA build of PyTorch |
| `DATA_DIR` | `data` | SQLite, ChromaDB and uploads |

Values of the Settings page are saved in SQLite and win over `.env`.

With the OpenAI provider, questions and retrieved passages leave your computer.

## Checks

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m pytest
npm test --prefix frontend
npm run build --prefix frontend
```

GitHub Actions runs the same checks. It also builds both images, starts them, and checks that data
survives a restart.

## Problems

| Symptom | Cause and fix |
|---|---|
| "Cannot reach the ollama server" | Start Ollama, or check `OLLAMA_BASE_URL` |
| "Run 'ollama pull ...'" | The configured model is not installed |
| The first answer takes a minute or more | The models are being loaded. Later answers are faster |
| A scanned PDF is refused | It has no text layer. OCR is not included |
| Documents need reindexing | The chunk settings or the embedding model changed. Use the button on the Settings page |

## Before other people can use it

The application has no login and is bound to this computer. A shared installation needs at least
authentication, authorization per document, TLS, rate limits and an audit log. Do not publish the
ports without them.
