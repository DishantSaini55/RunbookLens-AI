"""Provider errors are typed, retries are limited, and nothing is faked."""

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.agents.state import AnswerQuality
from app.core.errors import LLMResponseError, LLMTimeoutError, LLMUnavailableError
from app.llm import provider as p

MESSAGES = [("human", "hello")]


class FakeChat:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def _next(self, _=None):
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        if isinstance(reply, Exception):
            raise reply
        return reply

    def invoke(self, messages):
        return self._next()

    def stream(self, messages):
        yield self._next()

    def with_structured_output(self, schema, **_):
        return RunnableLambda(self._next)


@pytest.fixture
def client(settings, monkeypatch):
    monkeypatch.setattr(p.time, "sleep", lambda _: None)

    def make(*replies, provider="ollama"):
        llm = p.LangChainLLM(settings, provider, "some-model")
        llm._chat = FakeChat(*replies)
        return llm

    return make


def test_connection_error_is_retried_then_reported(client):
    llm = client(ConnectionError("refused"))
    with pytest.raises(LLMUnavailableError, match="Is Ollama running"):
        llm.complete(MESSAGES)
    assert llm._chat.calls == 3


def test_temporary_error_recovers(client):
    assert client(ConnectionError(), AIMessage("hi")).complete(MESSAGES) == "hi"


def test_timeout_is_not_retried(client):
    llm = client(httpx.ReadTimeout("slow"))
    with pytest.raises(LLMTimeoutError):
        llm.complete(MESSAGES)
    assert llm._chat.calls == 1


@pytest.mark.parametrize(("status", "calls"), [(401, 1), (404, 1), (429, 3), (500, 3)])
def test_http_errors_are_translated_without_provider_text(client, status, calls):
    error = RuntimeError("secret sk-12345")
    error.status_code = status
    llm = client(error, provider="openai")
    with pytest.raises(LLMUnavailableError) as caught:
        llm.complete(MESSAGES)
    assert "sk-12345" not in caught.value.message
    assert llm._chat.calls == calls


def test_empty_answers_are_errors(client):
    with pytest.raises(LLMResponseError):
        client(AIMessage("  ")).complete(MESSAGES)


def test_structured_output_is_retried_until_it_is_valid(client):
    good = AnswerQuality(reason="ok", response="direct")
    llm = client({"parsed": None, "parsing_error": ValueError()}, {"parsed": good})
    assert llm.structured(MESSAGES, AnswerQuality) == good
    with pytest.raises(LLMResponseError):
        client({"parsed": None}).structured(MESSAGES, AnswerQuality)


def test_missing_configuration_is_reported(settings):
    with pytest.raises(LLMUnavailableError, match="LLM_MODEL"):
        p.LangChainLLM(settings, "ollama", "").complete(MESSAGES)
    with pytest.raises(LLMUnavailableError, match="OPENAI_API_KEY"):
        p.LangChainLLM(settings, "openai", "m").complete(MESSAGES)


def test_health_reports_a_missing_model(settings, monkeypatch):
    reply = httpx.Response(
        200, json={"models": [{"name": "a:latest"}]}, request=httpx.Request("GET", "http://x")
    )
    monkeypatch.setattr(p.httpx, "get", lambda *_, **__: reply)
    assert p.LangChainLLM(settings, "ollama", "a").health().available
    missing = p.LangChainLLM(settings, "ollama", "b").health()
    assert not missing.available
    assert "ollama pull b" in missing.detail


def test_health_reports_an_unreachable_server(settings, monkeypatch):
    def refuse(*_, **__):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(p.httpx, "get", refuse)
    assert not p.LangChainLLM(settings, "ollama", "a").health().available
