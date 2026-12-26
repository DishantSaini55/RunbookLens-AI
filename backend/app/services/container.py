"""Creates and connects all services. The only place that knows concrete classes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app.agents.baseline import BaselinePipeline
from app.agents.graph import AgentWorkflow
from app.core.config import RuntimeSettings, Settings
from app.database.session import Database
from app.embeddings.provider import Embedder, SentenceTransformerEmbedder
from app.evaluation.service import EvaluationService
from app.llm.provider import LLMClient, create_llm
from app.retrieval.bm25_index import BM25Index
from app.retrieval.reranker import CrossEncoderReranker, Reranker
from app.retrieval.retriever import HybridRetriever
from app.retrieval.vector_store import ChromaVectorStore
from app.services.chat_service import ChatService
from app.services.dashboard_service import DashboardService
from app.services.incident_service import IncidentService
from app.services.ingestion_service import IngestionService
from app.services.settings_service import SettingsService

LLMFactory = Callable[[Settings, str, str], LLMClient]


class Container:
    def __init__(
        self,
        settings: Settings,
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
        llm_factory: LLMFactory = create_llm,
        runtime: Callable[[], RuntimeSettings] | None = None,
        run_inline: bool = False,
    ) -> None:
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(settings.database_url)
        self.db.migrate()
        self.settings_service = SettingsService(settings, self.db)
        self.runtime = runtime or self.settings_service.current
        self._llm_factory = llm_factory
        self._llms: dict[tuple[str, str], LLMClient] = {}

        self.embedder = embedder or SentenceTransformerEmbedder(
            settings.embedding_model,
            query_prefix=settings.embedding_query_prefix,
            batch_size=settings.embedding_batch_size,
            device=settings.model_device,
        )
        self.reranker = reranker or CrossEncoderReranker(
            settings.reranker_model, device=settings.model_device
        )
        self.vector_store = ChromaVectorStore(settings.chroma_dir, self.embedder.model_id)
        self.bm25 = BM25Index()
        self.retriever = HybridRetriever(self.embedder, self.vector_store, self.bm25, self.reranker)
        self.ingestion = IngestionService(
            settings,
            self.db,
            self.embedder,
            self.vector_store,
            self.bm25,
            self.runtime,
            run_inline=run_inline,
        )
        self.workflow = AgentWorkflow(self.retriever, self.ingestion.catalog, self.ingestion.chunks)
        self.baseline = BaselinePipeline(self.retriever)
        self.chat = ChatService(
            settings, self.db, self.workflow, self.baseline, self.llm, self.runtime
        )
        self.incidents = IncidentService(settings, self.db, self.retriever, self.llm, self.runtime)
        self.dashboard = DashboardService(self.db)
        self.evaluation = EvaluationService(self.db, self, run_inline=run_inline)
        self.ingestion.recover()
        self.evaluation.recover()

    def llm(self) -> LLMClient:
        """The client for the current settings. Clients are reused between requests."""
        params = self.runtime()
        key = (params.llm_provider, params.llm_model)
        if key not in self._llms:
            self._llms[key] = self._llm_factory(self.settings, *key)
        return self._llms[key]

    @contextmanager
    def benchmark(self) -> Iterator[Container]:
        """A second, isolated knowledge base that shares the loaded models."""
        isolated = self.settings.model_copy(
            update={"data_dir": self.settings.data_dir / "benchmark"}
        )
        bench = Container(
            isolated,
            embedder=self.embedder,
            reranker=self.reranker,
            llm_factory=self._llm_factory,
            runtime=self.runtime,
            run_inline=True,
        )
        try:
            yield bench
        finally:
            bench.close()

    def close(self) -> None:
        self.ingestion.close()
        self.evaluation.close()
        self.db.dispose()
