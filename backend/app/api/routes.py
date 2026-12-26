"""HTTP routes. They translate between HTTP and the services and hold no business logic.

Handlers are plain functions, so FastAPI runs them in worker threads and slow model calls do
not block the event loop.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import threading
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

from anyio import to_thread
from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import text

from app import __version__
from app.core.errors import (
    AppError,
    FileTooLargeError,
    NotFoundError,
    StoppedError,
    ValidationFailedError,
)
from app.core.logging import request_id_var
from app.retrieval.types import SearchFilters
from app.schemas import api as s
from app.services import report_export
from app.services.container import Container
from app.services.incident_service import IncidentRequest

logger = logging.getLogger(__name__)


def get_container(request: Request) -> Container:
    return request.app.state.container


Services = Annotated[Container, Depends(get_container)]
Limit = Annotated[int, Query(ge=1, le=200)]

router = APIRouter(
    prefix="/api/v1",
    responses={
        404: {"model": s.ErrorResponse},
        422: {"model": s.ErrorResponse},
        503: {"model": s.ErrorResponse},
    },
)


# System -----------------------------------------------------------------------------------


@router.get("/health", tags=["System"], summary="Liveness of the API and its stores")
def health(services: Services, response: Response) -> s.HealthOut:
    try:
        with services.db.session() as session:
            session.execute(text("SELECT 1"))
        database = True
    except Exception:
        logger.exception("database health check failed")
        database = False
    try:
        vectors, store = services.vector_store.count(), True
    except Exception:
        logger.exception("vector store health check failed")
        vectors, store = 0, False
    healthy = database and store
    response.status_code = 200 if healthy else 503
    return s.HealthOut(
        status="ok" if healthy else "degraded",
        version=__version__,
        database=database,
        vector_store=store,
        vectors=vectors,
        keyword_index=len(services.bm25),
    )


@router.get("/dashboard", tags=["System"], summary="Statistics computed from stored data")
def dashboard(services: Services) -> s.DashboardOut:
    return s.DashboardOut.model_validate(services.dashboard.overview())


@router.get("/providers", tags=["System"], summary="Model availability")
def providers(services: Services) -> s.ProvidersOut:
    return s.ProvidersOut(
        llm=services.llm().health(),
        embedding_model=services.embedder.model_id,
        embedding_loaded=getattr(services.embedder, "loaded", True),
        reranker_model=services.reranker.model_id,
        reranker_loaded=getattr(services.reranker, "loaded", True),
        collections=services.vector_store.list_collections(),
    )


@router.delete(
    "/collections/{name}", tags=["System"], status_code=204, summary="Delete an unused collection"
)
def delete_collection(name: str, services: Services) -> None:
    if not services.vector_store.delete_collection(name):
        raise NotFoundError("The collection does not exist or is in use.")


@router.get("/settings", tags=["System"])
def read_settings(services: Services) -> s.SettingsOut:
    values = services.settings_service.current()
    documents, _ = services.ingestion.list(status="indexed", limit=10_000, offset=0)
    current = (values.chunk_size, values.chunk_overlap, services.embedder.model_id)
    return s.SettingsOut(
        values=values,
        defaults=services.settings_service.defaults,
        embedding_model=services.embedder.model_id,
        reranker_model=services.reranker.model_id,
        max_upload_mb=services.settings.max_upload_mb,
        documents_to_reindex=sum(
            (d.chunk_size, d.chunk_overlap, d.embedding_model) != current for d in documents
        ),
    )


@router.put("/settings", tags=["System"])
def update_settings(body: s.SettingsUpdate, services: Services) -> s.SettingsOut:
    services.settings_service.update(body.model_dump(exclude_unset=True, exclude_none=True))
    return read_settings(services)


@router.get("/workflow", tags=["System"], summary="The agent graph as a Mermaid diagram")
def workflow(services: Services) -> dict[str, str]:
    return {"mermaid": services.workflow.graph.get_graph().draw_mermaid()}


# Documents --------------------------------------------------------------------------------


def _read_limited(upload: UploadFile, limit_mb: int) -> bytes:
    data = upload.file.read(limit_mb * 1024 * 1024 + 1)
    if len(data) > limit_mb * 1024 * 1024:
        raise FileTooLargeError(f"The file is larger than the {limit_mb} MB limit.")
    return data


@router.post(
    "/documents", tags=["Documents"], status_code=202, summary="Upload one or more documents"
)
def upload_documents(
    services: Services, files: Annotated[list[UploadFile], File()]
) -> s.UploadResponse:
    """Each file is accepted or rejected on its own. Follow the returned jobs for progress."""
    if len(files) > services.settings.max_files_per_upload:
        raise ValidationFailedError(
            f"Upload at most {services.settings.max_files_per_upload} files at once."
        )
    items = []
    for upload in files:
        name = (upload.filename or "unnamed")[:200]
        try:
            data = _read_limited(upload, services.settings.max_upload_mb)
            receipt = services.ingestion.upload(upload.filename, data)
        except AppError as error:
            body = s.ErrorBody(code=error.code, message=error.message, details=error.details)
            items.append(s.UploadItem(filename=name, accepted=False, error=body))
        else:
            items.append(
                s.UploadItem(
                    filename=receipt.document.name,
                    accepted=True,
                    document=s.DocumentOut.model_validate(receipt.document),
                    job=s.JobOut.model_validate(receipt.job),
                )
            )
    return s.UploadResponse(items=items)


@router.get("/documents", tags=["Documents"])
def list_documents(
    services: Services,
    search: Annotated[str, Query(max_length=200)] = "",
    file_type: Annotated[str, Query(max_length=10)] = "",
    status: Annotated[str, Query(max_length=20)] = "",
    limit: Limit = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> s.DocumentPage:
    items, total = services.ingestion.list(
        search=search.strip(), file_type=file_type, status=status, limit=limit, offset=offset
    )
    return s.DocumentPage(items=items, total=total)


@router.get("/documents/{document_id}", tags=["Documents"])
def get_document(document_id: str, services: Services) -> s.DocumentOut:
    return s.DocumentOut.model_validate(services.ingestion.get(document_id))


@router.get("/documents/{document_id}/chunks", tags=["Documents"])
def get_chunks(document_id: str, services: Services) -> list[s.ChunkOut]:
    services.ingestion.get(document_id)
    return [s.ChunkOut.model_validate(chunk) for chunk in services.ingestion.chunks(document_id)]


@router.delete("/documents/{document_id}", tags=["Documents"], status_code=204)
def delete_document(document_id: str, services: Services) -> None:
    services.ingestion.delete(document_id)


@router.post("/documents/{document_id}/reindex", tags=["Documents"], status_code=202)
def reindex_document(document_id: str, services: Services) -> s.JobOut:
    return s.JobOut.model_validate(services.ingestion.reindex(document_id))


@router.get("/ingestion/jobs", tags=["Documents"])
def list_jobs(services: Services, active: bool = False, limit: Limit = 20) -> list[s.JobOut]:
    jobs = services.ingestion.list_jobs(limit=limit, active_only=active)
    return [s.JobOut.model_validate(job) for job in jobs]


@router.get("/ingestion/jobs/{job_id}", tags=["Documents"])
def get_job(job_id: str, services: Services) -> s.JobOut:
    return s.JobOut.model_validate(services.ingestion.get_job(job_id))


# Copilot ----------------------------------------------------------------------------------


def _ask(body: s.QueryRequest, services: Container, emit=None) -> s.MessageOut:
    message = services.chat.ask(
        body.question,
        mode=body.mode,
        conversation_id=body.conversation_id,
        filters=SearchFilters(tuple(body.document_ids), tuple(body.file_types)),
        emit=emit,
    )
    return s.MessageOut.model_validate(message)


@router.post("/query", tags=["Copilot"], summary="Ask a question and wait for the answer")
def query(body: s.QueryRequest, services: Services) -> s.MessageOut:
    return _ask(body, services)


@router.post("/query/stream", tags=["Copilot"], summary="Ask a question, receive live events")
def query_stream(body: s.QueryRequest, services: Services) -> StreamingResponse:
    """Server-sent events: ``node_started``, ``node_finished``, ``draft_started``,
    ``draft_token``, then ``final`` with the stored message or ``error``.

    Drafts are unverified. Only the ``final`` event carries the checked answer.
    """
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    stopped = threading.Event()
    request_id = request_id_var.get()

    def emit(event: dict[str, Any]) -> None:
        if stopped.is_set():
            raise StoppedError("You stopped this answer.")
        events.put(event)

    def work() -> None:
        request_id_var.set(request_id)
        try:
            message = _ask(body, services, emit)
            events.put({"type": "final", "message": message.model_dump(mode="json")})
        except AppError as error:
            events.put({"type": "error", "code": error.code, "message": error.message})
        except Exception:
            logger.exception("streamed query failed")
            events.put(
                {"type": "error", "code": "internal_error", "message": "Something went wrong."}
            )
        finally:
            events.put(None)

    async def stream() -> AsyncIterator[str]:
        threading.Thread(target=work, name="query-stream", daemon=True).start()
        try:
            while True:
                try:
                    event = await to_thread.run_sync(
                        lambda: events.get(timeout=15), abandon_on_cancel=True
                    )
                except queue.Empty:
                    yield ": keep-alive\n\n"  # keeps proxies from closing a slow stream
                    continue
                if event is None:
                    return
                yield f"data: {json.dumps(event, default=str)}\n\n"
        finally:
            stopped.set()  # also reached when the browser closes the connection

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/conversations", tags=["Copilot"], status_code=201)
def create_conversation(body: s.ConversationCreate, services: Services) -> s.ConversationOut:
    return s.ConversationOut.model_validate(services.chat.create_conversation(body.title))


@router.get("/conversations", tags=["Copilot"])
def list_conversations(services: Services, limit: Limit = 100) -> list[s.ConversationSummary]:
    return [
        s.ConversationSummary(
            **s.ConversationOut.model_validate(row).model_dump(), message_count=count
        )
        for row, count in services.chat.list_conversations(limit)
    ]


@router.get("/conversations/{conversation_id}", tags=["Copilot"])
def get_conversation(conversation_id: str, services: Services) -> s.ConversationDetail:
    return s.ConversationDetail.model_validate(services.chat.conversation(conversation_id))


@router.delete("/conversations/{conversation_id}", tags=["Copilot"], status_code=204)
def delete_conversation(conversation_id: str, services: Services) -> None:
    services.chat.delete_conversation(conversation_id)


@router.post("/feedback", tags=["Copilot"], summary="Rate an answer; a second call replaces it")
def give_feedback(body: s.FeedbackIn, services: Services) -> s.FeedbackOut:
    return s.FeedbackOut.model_validate(
        services.chat.give_feedback(body.message_id, body.rating, body.comment)
    )


# Incidents --------------------------------------------------------------------------------


@router.post("/incidents", tags=["Incidents"], status_code=201)
def create_incident(body: IncidentRequest, services: Services) -> s.IncidentOut:
    return s.IncidentOut.model_validate(services.incidents.analyze(body))


@router.get("/incidents", tags=["Incidents"])
def list_incidents(services: Services, limit: Limit = 50) -> list[s.IncidentSummary]:
    return [s.IncidentSummary.model_validate(row) for row in services.incidents.list(limit)]


@router.get("/incidents/{report_id}", tags=["Incidents"])
def get_incident(report_id: str, services: Services) -> s.IncidentOut:
    return s.IncidentOut.model_validate(services.incidents.get(report_id))


@router.delete("/incidents/{report_id}", tags=["Incidents"], status_code=204)
def delete_incident(report_id: str, services: Services) -> None:
    services.incidents.delete(report_id)


@router.get("/incidents/{report_id}/export", tags=["Incidents"], response_class=Response)
def export_incident(
    report_id: str, services: Services, format: Literal["markdown", "pdf"] = "markdown"
) -> Response:
    row = services.incidents.get(report_id)
    slug = re.sub(r"[^a-z0-9]+", "-", row.title.lower()).strip("-")[:60] or "incident"
    if format == "pdf":
        content, media, extension = report_export.to_pdf(row), "application/pdf", "pdf"
    else:
        content, media, extension = report_export.to_markdown(row), "text/markdown", "md"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="incident-{slug}.{extension}"'},
    )


# Evaluation -------------------------------------------------------------------------------


@router.get("/evaluations/dataset", tags=["Evaluation"])
def evaluation_dataset(services: Services) -> dict[str, Any]:
    return services.evaluation.dataset()


@router.post("/evaluations", tags=["Evaluation"], status_code=202)
def start_evaluation(body: s.EvaluationRequest, services: Services) -> s.EvaluationOut:
    run = services.evaluation.start(
        experiments=list(body.experiments),
        question_limit=body.question_limit,
        use_judge=body.use_judge,
    )
    return s.EvaluationOut.model_validate(run)


@router.get("/evaluations", tags=["Evaluation"])
def list_evaluations(services: Services, limit: Limit = 30) -> list[s.EvaluationOut]:
    return [s.EvaluationOut.model_validate(run) for run in services.evaluation.list(limit)]


@router.get("/evaluations/{run_id}", tags=["Evaluation"])
def get_evaluation(run_id: str, services: Services) -> s.EvaluationOut:
    return s.EvaluationOut.model_validate(services.evaluation.get(run_id))


@router.get("/evaluations/{run_id}/download", tags=["Evaluation"], response_class=FileResponse)
def download_evaluation(
    run_id: str, services: Services, format: Literal["csv", "json"] = "csv"
) -> FileResponse:
    run = services.evaluation.get(run_id)
    path = services.evaluation.directory(run.id) / f"results.{format}"
    if not path.is_file():
        raise NotFoundError("This run has no result files on the server.")
    return FileResponse(path, filename=f"evaluation-{run.id[:8]}.{format}")
