# Build context: the repository root.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/models APP_ENV=production DATA_DIR=/app/data
WORKDIR /app

# The CPU build of PyTorch saves several gigabytes compared to the default one.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0
COPY backend/requirements.txt backend/requirements-eval.txt backend/
# Set to requirements-eval.txt to add the RAGAS metrics.
ARG REQUIREMENTS=requirements.txt
RUN pip install -r backend/${REQUIREMENTS}

COPY backend backend
COPY scripts scripts
COPY sample_data sample_data
COPY evaluations/datasets evaluations/datasets

RUN useradd --create-home app && mkdir -p data models && chown app:app data models
USER app
WORKDIR /app/backend
VOLUME ["/app/data", "/app/models"]
EXPOSE 8000

# The application creates and migrates its database when it starts.
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
