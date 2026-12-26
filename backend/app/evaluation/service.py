"""Starts evaluation runs, one at a time, on a corpus separate from the user's documents."""

from __future__ import annotations

import importlib.metadata
import logging
import platform
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.core.errors import (
    AppError,
    ConflictError,
    DuplicateDocumentError,
    LLMUnavailableError,
    NotFoundError,
    ValidationFailedError,
)
from app.database.models import EvaluationRun, utcnow
from app.database.session import Database
from app.evaluation.runner import (
    EXPERIMENTS,
    ExperimentRunner,
    load_questions,
    select_questions,
    summarize_experiments,
    write_results,
)
from app.ingestion.chunking import document_id_for, sha256_hex
from app.ingestion.validation import SUPPORTED_TYPES

if TYPE_CHECKING:
    from app.services.container import Container

logger = logging.getLogger(__name__)
DATASET = "benchmark.json"


class EvaluationService:
    def __init__(self, db: Database, container: Container, *, run_inline: bool = False) -> None:
        self._db = db
        self._container = container
        self._executor = None if run_inline else ThreadPoolExecutor(1, "evaluation")

    def dataset(self) -> dict[str, Any]:
        questions = load_questions(self._dataset_path)
        types: dict[str, int] = {}
        for question in questions:
            types[question.type] = types.get(question.type, 0) + 1
        return {
            "questions": len(questions),
            "types": types,
            "documents": len(self._corpus()),
            "ragas_available": _version("ragas") is not None,
            "experiments": EXPERIMENTS,
        }

    def start(
        self,
        *,
        experiments: list[str],
        question_limit: int | None = None,
        use_judge: bool = False,
        output_dir: Path | None = None,
    ) -> EvaluationRun:
        unknown = set(experiments) - set(EXPERIMENTS)
        if unknown or not experiments:
            raise ValidationFailedError("Choose at least one of the experiments A, B, C and D.")
        if use_judge and _version("ragas") is None:
            raise ValidationFailedError(
                "RAGAS is not installed on the server. Install backend/requirements-eval.txt."
            )
        health = self._container.llm().health()
        if not health.available:
            raise LLMUnavailableError(f"The evaluation needs a working model. {health.detail}")
        questions = select_questions(load_questions(self._dataset_path), question_limit)
        params = self._container.runtime()
        settings = self._container.settings
        config = {
            "experiments": sorted(set(experiments)),
            "questions": len(questions),
            "k": params.top_k,
            "llm": f"{health.provider}/{health.model}",
            "judge": f"RAGAS with {health.provider}/{health.model}" if use_judge else None,
            "embedding_model": settings.embedding_model,
            "reranker_model": settings.reranker_model,
            "parameters": params.model_dump(exclude={"llm_provider", "llm_model"}),
            "platform": f"{platform.system()} {platform.machine()}",
            "device": settings.model_device,
            "versions": {
                name: _version(name)
                for name in ("chromadb", "langgraph", "sentence-transformers", "ragas")
            },
        }
        with self._db.session() as session:
            if session.scalar(
                select(EvaluationRun.id).where(EvaluationRun.status.in_(("queued", "running")))
            ):
                raise ConflictError("An evaluation is already running.")
            run = EvaluationRun(config=config)
            session.add(run)
        directory = output_dir or self.directory(run.id)
        if self._executor:
            self._executor.submit(self._execute, run.id, questions, use_judge, directory)
        else:
            self._execute(run.id, questions, use_judge, directory)
        return self.get(run.id)

    def directory(self, run_id: str) -> Path:
        return self._container.settings.data_dir / "evaluations" / run_id

    def get(self, run_id: str) -> EvaluationRun:
        with self._db.session() as session:
            run = session.get(EvaluationRun, run_id)
            if run is None:
                raise NotFoundError("The evaluation run does not exist.")
            return run

    def list(self, limit: int = 30) -> list[EvaluationRun]:
        with self._db.session() as session:
            return list(
                session.scalars(
                    select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(limit)
                )
            )

    def recover(self) -> None:
        with self._db.session() as session:
            for run in session.scalars(
                select(EvaluationRun).where(EvaluationRun.status.in_(("queued", "running")))
            ):
                run.status, run.finished_at = "failed", utcnow()
                run.error = "The server stopped before this run finished."

    def close(self) -> None:
        if self._executor:
            self._executor.shutdown(wait=False, cancel_futures=True)

    # Work ---------------------------------------------------------------------------------

    @property
    def _dataset_path(self) -> Path:
        return self._container.settings.evaluations_dir / "datasets" / DATASET

    def _corpus(self) -> list[Path]:
        root = self._container.settings.sample_data_dir
        return sorted(
            p
            for p in root.rglob("*")
            if p.is_file() and p.suffix in SUPPORTED_TYPES and p.name != "README.md"
        )

    def _execute(self, run_id: str, questions, use_judge: bool, directory: Path) -> None:
        def progress(percent: int, stage: str) -> None:
            self._update(run_id, status="running", progress=percent, stage=stage[:120])

        try:
            progress(0, "Indexing the benchmark documents")
            with self._container.benchmark() as bench:
                self._sync_corpus(bench)
                llm = self._container.llm()
                judge = None
                if use_judge:
                    from app.evaluation.ragas_judge import RagasJudge

                    judge = RagasJudge(llm, self._container.embedder)
                runner = ExperimentRunner(
                    bench.baseline,
                    bench.workflow,
                    [
                        (chunk.document_name, chunk.section)
                        for document_id, _ in bench.ingestion.catalog()
                        for chunk in bench.ingestion.chunks(document_id)
                    ],
                    llm,
                    self._container.runtime(),
                    self._container.settings.query_timeout_seconds,
                )
                config = self.get(run_id).config
                rows = runner.run(questions, config["experiments"], judge, progress)
            summary = summarize_experiments(rows)
            # The API serves downloads from the data directory, also for command-line runs.
            for target in {directory, self.directory(run_id)}:
                write_results(target, config, summary, rows)
            self._update(
                run_id,
                status="completed",
                progress=100,
                stage="Completed",
                summary=summary,
                finished_at=utcnow(),
            )
        except Exception as error:
            logger.error("evaluation failed", extra={"run_id": run_id}, exc_info=error)
            message = error.message if isinstance(error, AppError) else "See the server log."
            self._update(run_id, status="failed", error=message, finished_at=utcnow())

    def _sync_corpus(self, bench: Container) -> None:
        """Make the benchmark index match the files and the current chunk settings."""
        params = bench.runtime()
        files = {document_id_for(sha256_hex(p.read_bytes())): p for p in self._corpus()}
        for document_id, _ in bench.ingestion.catalog():
            if document_id not in files:
                bench.ingestion.delete(document_id)
        for document_id, path in files.items():
            try:
                bench.ingestion.upload(path.name, path.read_bytes())
            except DuplicateDocumentError:
                document = bench.ingestion.get(document_id)
                wanted = (params.chunk_size, params.chunk_overlap, bench.embedder.model_id)
                if wanted != (
                    document.chunk_size,
                    document.chunk_overlap,
                    document.embedding_model,
                ):
                    bench.ingestion.reindex(document_id)
            document = bench.ingestion.get(document_id)
            if document.error:
                raise ValidationFailedError(f"{path.name} was not indexed: {document.error}")

    def _update(self, run_id: str, **values: Any) -> None:
        with self._db.session() as session:
            run = session.get(EvaluationRun, run_id)
            for name, value in values.items():
                setattr(run, name, value)


def _version(package: str) -> str | None:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None
