"""The HTTP API from request to database."""

import json

import pytest

from app.agents.state import ClaimVerdict, EvidenceAssessment
from app.core.errors import LLMUnavailableError, StoppedError
from app.services.incident_service import DraftCause, DraftStep, IncidentDraft
from conftest import CACHE, POOL

API = "/api/v1"
GOOD = "Run `SHOW POOLS;` in PgBouncer [1]."


def upload(client, *files):
    return client.post(f"{API}/documents", files=[("files", f) for f in files])


def test_health_and_docs(client):
    body = client.get(f"{API}/health").json()
    assert body["status"] == "ok"
    assert client.get("/openapi.json").status_code == 200
    assert (
        "stateDiagram" in client.get(f"{API}/workflow").json()["mermaid"]
        or "graph" in (client.get(f"{API}/workflow").json()["mermaid"])
    )


def test_document_lifecycle(client):
    response = upload(client, ("db.md", POOL), ("db-copy.md", POOL), ("tool.exe", b"MZ"))
    assert response.status_code == 202
    first, copy, tool = response.json()["items"]
    assert first["accepted"]
    assert copy["error"]["code"] == "duplicate_document"
    assert tool["error"]["code"] == "unsupported_file"
    document_id = first["document"]["id"]
    assert client.get(f"{API}/ingestion/jobs/{first['job']['id']}").json()["status"] == "completed"
    page = client.get(f"{API}/documents", params={"search": "db"}).json()
    assert page["total"] == 1
    assert len(client.get(f"{API}/documents/{document_id}/chunks").json()) == 2
    assert client.post(f"{API}/documents/{document_id}/reindex").status_code == 202
    assert client.delete(f"{API}/documents/{document_id}").status_code == 204
    missing = client.get(f"{API}/documents/{document_id}")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_found")


def test_oversized_file_is_rejected(client):
    item = upload(client, ("big.txt", b"a" * (1024 * 1024 + 1))).json()["items"][0]
    assert item["error"]["code"] == "file_too_large"


def test_question_is_answered_and_stored(client, llm):
    upload(client, ("db.md", POOL), ("cache.md", CACHE))
    llm.answers = [GOOD]
    body = {"question": "How do I check connection pool exhaustion?"}
    answer = client.post(f"{API}/query", json=body).json()
    assert answer["status"] == "answered"
    assert answer["citations"][0]["document_name"] == "db.md"
    assert "SHOW POOLS" in answer["citations"][0]["excerpt"]
    assert answer["details"]["trace"][-1]["node"] == "finalize"

    follow_up = {**body, "conversation_id": answer["conversation_id"], "mode": "baseline"}
    assert client.post(f"{API}/query", json=follow_up).json()["mode"] == "baseline"
    detail = client.get(f"{API}/conversations/{answer['conversation_id']}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"] * 2
    assert client.get(f"{API}/conversations").json()[0]["message_count"] == 4

    rating = {"message_id": answer["id"], "rating": "up"}
    assert client.post(f"{API}/feedback", json=rating).json()["rating"] == "up"
    client.post(f"{API}/feedback", json={**rating, "rating": "down", "comment": "wrong"})
    stats = client.get(f"{API}/dashboard").json()
    assert stats["totals"]["queries"] == 2
    assert (stats["totals"]["feedback_up"], stats["totals"]["feedback_down"]) == (0, 1)
    assert stats["latency"]["agentic"]["average_ms"] > 0
    assert stats["daily"][-1] == {"date": stats["daily"][-1]["date"], "baseline": 1, "agentic": 1}

    assert client.delete(f"{API}/conversations/{answer['conversation_id']}").status_code == 204
    assert client.get(f"{API}/conversations/{answer['conversation_id']}").status_code == 404


def test_conversations_survive_a_restart(make_container, llm):
    first = make_container()
    first.ingestion.upload("db.md", POOL)
    llm.answers = [GOOD]
    message = first.chat.ask("How do I check connection pool exhaustion?")
    first.close()
    stored = make_container().chat.conversation(message.conversation_id)
    assert stored.messages[1].content == message.content
    assert stored.messages[1].citations[0].section == "Database Runbook > Pool exhaustion"


def test_stream_ends_with_the_verified_message(client, llm):
    upload(client, ("db.md", POOL))
    llm.answers = [GOOD]
    response = client.post(f"{API}/query/stream", json={"question": "connection pool exhaustion?"})
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(x[6:]) for x in response.text.split("\n\n") if x.startswith("data: ")]
    assert events[0]["type"] == "node_started"
    assert events[-1]["type"] == "final"
    assert events[-1]["message"]["content"] == GOOD


def test_a_stopped_answer_ends_the_work_and_is_not_counted_as_a_failure(client, llm):
    upload(client, ("db.md", POOL))
    llm.answers = [GOOD]
    chat = client.app.state.container.chat

    def emit(event):
        if event["type"] == "draft_token":
            raise StoppedError("You stopped this answer.")

    with pytest.raises(StoppedError):
        chat.ask("connection pool exhaustion?", emit=emit)
    conversation = client.get(f"{API}/conversations").json()[0]["id"]
    messages = client.get(f"{API}/conversations/{conversation}").json()["messages"]
    assert [m["content"] for m in messages][1:] == ["You stopped this answer."]
    assert client.get(f"{API}/dashboard").json()["totals"]["queries"] == 0


def test_unavailable_model_is_an_error_and_never_an_answer(client, llm):
    upload(client, ("db.md", POOL))
    llm.answers = [LLMUnavailableError("Cannot reach the ollama server.")]
    body = {"question": "connection pool exhaustion?"}
    response = client.post(f"{API}/query", json=body)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_unavailable"
    conversation = client.get(f"{API}/conversations").json()[0]["id"]
    messages = client.get(f"{API}/conversations/{conversation}").json()["messages"]
    assert messages[1]["status"] == "error"
    streamed = client.post(f"{API}/query/stream", json=body).text
    assert '"type": "error"' in streamed


def test_unanswerable_question_returns_the_insufficient_state(client, llm):
    upload(client, ("db.md", POOL))
    llm.outputs["EvidenceAssessment"] = [
        EvidenceAssessment(supporting_quote="", coverage="none", missing="")
    ]
    answer = client.post(f"{API}/query", json={"question": "pool colour?"}).json()
    assert (answer["status"], answer["citations"]) == ("insufficient_evidence", [])


def test_invalid_requests_get_one_error_shape(client):
    blank = client.post(f"{API}/query", json={"question": "   "})
    assert (blank.status_code, blank.json()["error"]["code"]) == (422, "validation_failed")
    unknown = client.post(f"{API}/query", json={"question": "x", "document_ids": ["nope"]})
    assert unknown.status_code == 422
    lost = client.post(f"{API}/query", json={"question": "x", "conversation_id": "nope"})
    assert lost.status_code == 404
    assert client.get(f"{API}/nothing").json()["error"]["code"] == "http_error"
    assert client.get(f"{API}/health", headers={"host": "evil.example"}).status_code == 400


def test_settings_are_validated_persisted_and_free_of_secrets(client, make_container):
    upload(client, ("db.md", POOL))
    updated = client.put(f"{API}/settings", json={"top_k": 7, "chunk_size": 500}).json()
    assert updated["values"]["top_k"] == 7
    assert updated["documents_to_reindex"] == 1
    bad = client.put(f"{API}/settings", json={"chunk_overlap": 600})
    assert (bad.status_code, "Chunk overlap" in bad.json()["error"]["message"]) == (422, True)
    assert client.put(f"{API}/settings", json={"openai_api_key": "x"}).status_code == 422
    assert make_container().runtime().top_k == 7
    text = (client.get(f"{API}/settings").text + client.get(f"{API}/providers").text).lower()
    assert "api_key" not in text


def incident_draft() -> IncidentDraft:
    return IncidentDraft(
        summary="Billing is down.",
        impact="Invoices are late.",
        possible_causes=[
            DraftCause(cause="Connection pool exhaustion", basis="documented", source_ids=[1]),
            DraftCause(cause="A cosmic ray", basis="documented", source_ids=[99]),
        ],
        troubleshooting_steps=[
            DraftStep(step="Run `SHOW POOLS;` in PgBouncer", source_ids=[1]),
            DraftStep(step="Run `rm -rf /` on 77 hosts", source_ids=[1]),
            DraftStep(step="Talk to the team", source_ids=[]),
        ],
        recovery_and_verification=[],
        preventive_measures=[],
        missing_information=["Exact start time"],
    )


def test_incident_report_separates_facts_from_inference(client, llm):
    upload(client, ("db.md", POOL))
    llm.outputs["IncidentDraft"] = [incident_draft()]
    log = "\n".join(
        f"2025-05-22 14:0{i}:00 ERROR DB-1001 slots used by pid 4{i} password=topsecret"
        for i in range(3)
    )
    response = client.post(
        f"{API}/incidents",
        json={"title": "Billing down", "description": "Invoices fail to save.", "logs": log},
    )
    assert response.status_code == 201
    body = response.json()
    report = body["report"]
    assert [c["basis"] for c in report["possible_causes"]] == ["documented", "inferred"]
    assert [s["documented"] for s in report["troubleshooting_steps"]] == [True, False]
    assert "rm -rf" in " ".join(report["validation_notes"])
    assert report["log_signals"]["top_errors"][0][1] == 3
    assert report["log_signals"]["error_codes"] == ["DB-1001"]
    assert "topsecret" not in response.text
    assert "topsecret" not in llm.calls["IncidentDraft"][0][-1][1]
    assert body["citations"][0]["document_name"] == "db.md"

    export = f"{API}/incidents/{body['id']}/export"
    markdown = client.get(export, params={"format": "markdown"})
    assert "# Incident report: Billing down" in markdown.text
    assert "Inferred: A cosmic ray" in markdown.text
    pdf = client.get(export, params={"format": "pdf"})
    assert pdf.content.startswith(b"%PDF-")
    assert "incident-billing-down.pdf" in pdf.headers["content-disposition"]
    assert client.get(f"{API}/incidents").json()[0]["id"] == body["id"]
    assert client.delete(f"{API}/incidents/{body['id']}").status_code == 204


def test_incident_report_follows_the_newest_procedure(client, llm):
    old = b"# Recovery\n\nTo recover, clear the cache with `redis-cli FLUSHALL`."
    new = b"# Recovery\n\nTo recover, expire price keys. Do not run `FLUSHALL` on Redis."
    upload(client, ("cache-recovery-2023.md", old), ("cache-recovery-2025.md", new))
    draft = incident_draft()
    draft.possible_causes = []
    draft.troubleshooting_steps = [
        DraftStep(step="Clear the cache with `FLUSHALL`", source_ids=[1]),
        DraftStep(step="Expire price keys", source_ids=[7]),  # wrong number, clear match
        DraftStep(step="Schedule quarterly training for depot managers", source_ids=[1]),
    ]
    llm.outputs["IncidentDraft"] = [draft]
    llm.outputs["ClaimVerdict"] = [ClaimVerdict(verdict="not_mentioned")]
    body = {"title": "Cache recovery", "description": "How to recover the cache and clear keys?"}
    report = client.post(f"{API}/incidents", json=body).json()["report"]
    assert [(s["step"], s["documented"]) for s in report["troubleshooting_steps"]] == [
        ("Expire price keys", True),
        ("Schedule quarterly training for depot managers", False),
    ]
    assert [d["document_name"] for d in report["relevant_documents"]] == ["cache-recovery-2025.md"]
    notes = " ".join(report["validation_notes"])
    assert "not to run: FLUSHALL" in notes
    assert "cache-recovery-2023.md was left out" in notes


def test_incident_report_does_not_retell_a_past_incident(client, llm):
    past = b"# INC-2041\n\nThe API returned 503 from 09:12 to 10:47. 6200 orders were delayed."
    past += b" No order was lost. Traffic was limited by the gateway."
    upload(client, ("inc-2041.md", past))
    retelling = incident_draft()
    retelling.summary = "The order API returns 503. The outage lasted from 09:12 to 10:47."
    retelling.impact = "6200 orders were delayed. No order was lost."
    retelling.troubleshooting_steps = []
    complete = retelling.model_copy(
        update={
            "troubleshooting_steps": [DraftStep(step="1. Limit the traffic", source_ids=[])],
            "preventive_measures": [
                DraftStep(step="Limit the traffic.", source_ids=[]),
                DraftStep(step="Traffic was limited by the gateway.", source_ids=[1]),
                DraftStep(step="Service: order-api | Tier: 1 | Owner: Order team", source_ids=[1]),
            ],
        }
    )
    llm.outputs["IncidentDraft"] = [retelling, complete]
    body = {"title": "Order API down", "description": "The order API returns 503 errors."}
    report = client.post(f"{API}/incidents", json=body).json()["report"]
    assert len(llm.calls["IncidentDraft"]) == 2  # asked again, because there were no steps
    assert report["summary"] == "The order API returns 503."
    assert report["impact"] == "Your input does not clearly state an impact."
    assert [s["step"] for s in report["troubleshooting_steps"]] == ["Limit the traffic"]
    assert report["preventive_measures"] == []  # a repeat, history and a table row
    assert "removed from the summary" in " ".join(report["validation_notes"])


def test_incident_without_evidence_says_so(client):
    body = client.post(
        f"{API}/incidents", json={"title": "Coffee machine", "description": "It does not brew."}
    ).json()
    assert body["status"] == "no_evidence"
    assert "No runbook" in body["report"]["validation_notes"][0]
