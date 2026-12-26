from __future__ import annotations

import gc
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.container import Container
from fakes import HashEmbedder, OverlapReranker, ScriptedLLM

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        data_dir=tmp_path / "data",
        llm_provider="ollama",
        llm_model="scripted",
        log_level="ERROR",
        relevance_threshold=0.2,
        max_upload_mb=1,
    )


@pytest.fixture
def llm() -> ScriptedLLM:
    return ScriptedLLM()


@pytest.fixture
def make_container(settings: Settings, llm: ScriptedLLM) -> Iterator[Callable[..., Container]]:
    """Each call simulates a new application start on the same data directory."""
    opened: list[Container] = []

    def make(**overrides) -> Container:
        options = {
            "embedder": HashEmbedder(),
            "reranker": OverlapReranker(),
            "llm_factory": lambda *_: llm,
            "run_inline": True,
        }
        container = Container(settings, **{**options, **overrides})
        opened.append(container)
        return container

    yield make
    for container in opened:
        container.close()
    gc.collect()


@pytest.fixture
def container(make_container) -> Container:
    return make_container()


@pytest.fixture
def client(settings: Settings, make_container) -> Iterator[TestClient]:
    app = create_app(settings, lambda _: make_container())
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


POOL = b"""# Database Runbook

## Pool exhaustion

Connection pool exhaustion shows error DB-1001. Run `SHOW POOLS;` in PgBouncer. Raise the pool
size to at most 50 connections.

## Password rotation

After a password rotation restart the deployment to read the new Vault secret.
"""
CACHE = b"""# Cache Runbook

## Redis memory

When Redis memory is full, check the eviction policy with `redis-cli INFO memory`. The limit is
8 GB.
"""


@pytest.fixture
def library(container: Container) -> Container:
    container.ingestion.upload("database.md", POOL)
    container.ingestion.upload("cache.md", CACHE)
    return container
