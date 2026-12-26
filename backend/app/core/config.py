"""Application configuration.

Two layers, deliberately separate:

* ``Settings``  - read once from the environment. Holds secrets, URLs and paths.
* ``RuntimeSettings`` - retrieval and model options an operator may change from the
  Settings page. Persisted in SQLite. Never contains secrets or endpoint URLs: letting
  the browser change the base URL would let it redirect the server-side API key.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]

LLMProviderName = Literal["ollama", "openai"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_env: Literal["development", "production", "test"] = "development"
    log_level: str = "INFO"
    log_json: bool = True
    data_dir: Path = REPO_ROOT / "data"
    sample_data_dir: Path = REPO_ROOT / "sample_data"
    evaluations_dir: Path = REPO_ROOT / "evaluations"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    allowed_hosts: str = "localhost,127.0.0.1,backend,testserver"

    # LLM
    llm_provider: LLMProviderName = "ollama"
    llm_model: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_num_ctx: int = Field(8192, ge=2048)
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr = SecretStr("")
    llm_structured_method: Literal["json_schema", "function_calling", "json_mode"] = "json_schema"
    llm_timeout_seconds: float = Field(180, gt=0)
    llm_max_retries: int = Field(2, ge=0, le=5)
    llm_max_output_tokens: int = Field(900, ge=64)

    # Local models
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_query_prefix: str = "Represent this sentence for searching relevant passages: "
    embedding_batch_size: int = Field(32, ge=1, le=512)
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    model_device: str = "cpu"

    # Defaults for the values that can be changed at runtime
    chunk_size: int = 1000
    chunk_overlap: int = 150
    top_k: int = 5
    candidate_k: int = 20
    rerank_k: int = 15
    max_context_chars: int = 9000
    relevance_threshold: float = 0.02
    max_retries: int = 2

    # Limits
    max_upload_mb: int = Field(20, ge=1)
    max_files_per_upload: int = Field(20, ge=1)
    max_uncompressed_mb: int = Field(200, ge=1)
    max_pages: int = Field(2000, ge=1)
    query_timeout_seconds: float = Field(300, gt=0)

    @field_validator("data_dir", "sample_data_dir", "evaluations_dir")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @property
    def database_path(self) -> Path:
        return self.data_dir / "runbooklens.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.database_path.as_posix()}"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        return [item.strip() for item in self.allowed_hosts.split(",") if item.strip()]


class RuntimeSettings(BaseModel):
    llm_provider: LLMProviderName
    llm_model: str = Field(max_length=200)
    chunk_size: int = Field(ge=200, le=4000)
    chunk_overlap: int = Field(ge=0, le=1000)
    top_k: int = Field(ge=1, le=20)
    candidate_k: int = Field(ge=1, le=100)
    rerank_enabled: bool = True
    rerank_k: int = Field(ge=1, le=50)
    max_context_chars: int = Field(ge=1000, le=60000)
    relevance_threshold: float = Field(ge=0, le=1)
    max_retries: int = Field(ge=0, le=4)

    @model_validator(mode="after")
    def _consistent(self) -> RuntimeSettings:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("Chunk overlap must be smaller than chunk size.")
        if self.candidate_k < self.top_k:
            raise ValueError("Candidates must be at least Top K.")
        if self.rerank_k < self.top_k:
            raise ValueError("Passages to rerank must be at least Top K.")
        return self

    @classmethod
    def from_settings(cls, settings: Settings) -> RuntimeSettings:
        names = set(cls.model_fields) - {"rerank_enabled"}
        return cls(**{name: getattr(settings, name) for name in names})


@lru_cache
def get_settings() -> Settings:
    return Settings()
