"""LLM access through LangChain chat models: Ollama or any OpenAI-compatible API.

Failures are raised as typed errors with a message a person can act on. No code path returns
a placeholder answer when the model is down.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from typing import Any, Protocol, TypeVar

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, ValidationError

from app.core.config import LLMProviderName, Settings
from app.core.errors import (
    AppError,
    LLMResponseError,
    LLMTimeoutError,
    LLMUnavailableError,
    ValidationFailedError,
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
Messages = list[tuple[str, str]]


class ProviderHealth(BaseModel):
    provider: str
    model: str
    available: bool
    detail: str
    installed_models: list[str] = []


class LLMClient(Protocol):
    provider: str
    model: str

    def complete(self, messages: Messages) -> str: ...

    def stream(self, messages: Messages) -> Iterator[str]: ...

    def structured(self, messages: Messages, schema: type[T]) -> T: ...

    def health(self) -> ProviderHealth: ...


class LangChainLLM:
    def __init__(self, settings: Settings, provider: LLMProviderName, model: str) -> None:
        self.provider = provider
        self.model = model
        self._settings = settings
        self._chat: BaseChatModel | None = None

    def chat_model(self) -> BaseChatModel:
        if self._chat is None:
            self._chat = self._build()
        return self._chat

    def _build(self) -> BaseChatModel:
        s = self._settings
        if not self.model:
            raise LLMUnavailableError(
                "No LLM model is configured. Set LLM_MODEL in .env or choose one in Settings."
            )
        if self.provider == "ollama":
            from langchain_ollama import ChatOllama

            return ChatOllama(
                model=self.model,
                base_url=s.ollama_base_url,
                temperature=0,
                seed=7,
                num_ctx=s.ollama_num_ctx,
                num_predict=s.llm_max_output_tokens,
                client_kwargs={"timeout": s.llm_timeout_seconds},
            )
        from langchain_openai import ChatOpenAI

        if not s.openai_api_key.get_secret_value():
            raise LLMUnavailableError("OPENAI_API_KEY is not set on the server.")
        return ChatOpenAI(
            model=self.model,
            base_url=s.openai_base_url,
            api_key=s.openai_api_key,
            temperature=0,
            max_tokens=s.llm_max_output_tokens,
            timeout=s.llm_timeout_seconds,
            max_retries=0,  # retried in one place, below
        )

    def complete(self, messages: Messages) -> str:
        def call() -> str:
            text = self.chat_model().invoke(messages).text
            if not text.strip():
                raise LLMResponseError("The model returned an empty response.")
            return text.strip()

        return self._with_retries(call)

    def stream(self, messages: Messages) -> Iterator[str]:
        """Yield text pieces. Only the start is retried, to never repeat visible text."""

        def start() -> tuple[Iterator[Any], str]:
            iterator = iter(self.chat_model().stream(messages))
            return iterator, next(iterator).text

        try:
            iterator, first = self._with_retries(start)
        except StopIteration:
            raise LLMResponseError("The model returned an empty response.") from None
        if first:
            yield first
        try:
            for piece in iterator:
                if piece.text:
                    yield piece.text
        except Exception as error:
            raise _translate(error, self) from error

    def structured(self, messages: Messages, schema: type[T]) -> T:
        method = (
            "json_schema" if self.provider == "ollama" else self._settings.llm_structured_method
        )

        def call() -> T:
            runnable = self.chat_model().with_structured_output(
                schema, method=method, include_raw=True
            )
            result = runnable.invoke(messages)
            parsed = result.get("parsed")
            if isinstance(parsed, schema):
                return parsed
            raise LLMResponseError(
                f"The model did not return valid {schema.__name__} data.",
                reason=type(result.get("parsing_error")).__name__,
            )

        return self._with_retries(call)

    def health(self) -> ProviderHealth:
        try:
            available, detail, models = (
                self._ollama_health() if self.provider == "ollama" else self._openai_health()
            )
        except httpx.HTTPError as error:
            available, models = False, []
            detail = f"Cannot reach the {self.provider} server ({type(error).__name__})."
        return ProviderHealth(
            provider=self.provider,
            model=self.model,
            available=available,
            detail=detail,
            installed_models=models,
        )

    def _ollama_health(self) -> tuple[bool, str, list[str]]:
        response = httpx.get(f"{self._settings.ollama_base_url.rstrip('/')}/api/tags", timeout=4)
        response.raise_for_status()
        models = sorted(item["name"] for item in response.json().get("models", []))
        if not self.model:
            return False, "No model is selected.", models
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        if wanted in models:
            return True, "Ready.", models
        return False, f"Run 'ollama pull {self.model}' to install this model.", models

    def _openai_health(self) -> tuple[bool, str, list[str]]:
        key = self._settings.openai_api_key.get_secret_value()
        if not key:
            return False, "OPENAI_API_KEY is not set on the server.", []
        if not self.model:
            return False, "No model is selected.", []
        response = httpx.get(
            f"{self._settings.openai_base_url.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=8,
        )
        if response.status_code == 401:
            return False, "The API key was rejected.", []
        if response.status_code == 404:
            return True, "Server reached. It does not offer a model list.", []
        response.raise_for_status()
        models = sorted(item["id"] for item in response.json().get("data", []))
        if models and self.model not in models:
            return False, f"The server does not offer the model '{self.model}'.", models
        return True, "Ready.", models

    def _with_retries(self, call: Callable[[], Any]) -> Any:
        attempts = self._settings.llm_max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                return call()
            except StopIteration:
                raise
            except Exception as error:
                translated = _translate(error, self)
                if attempt == attempts or not _is_retryable(translated):
                    raise translated from error
                logger.warning(
                    "llm call failed, retrying",
                    extra={"attempt": attempt, "error_code": translated.code},
                )
                time.sleep(min(0.5 * 2 ** (attempt - 1), 4))
        raise AssertionError("unreachable")


def _is_retryable(error: AppError) -> bool:
    return bool(error.details.get("retryable")) or isinstance(error, LLMResponseError)


def _translate(error: Exception, llm: LangChainLLM) -> AppError:
    """Map provider exceptions to our own. Raw provider text may echo secrets, so drop it."""
    if isinstance(error, AppError):
        return error
    if isinstance(error, ValidationError):
        return LLMResponseError("The model returned data in an unexpected format.")
    names = {cls.__name__ for cls in type(error).__mro__}
    status = getattr(error, "status_code", None)
    if isinstance(error, httpx.TimeoutException | TimeoutError) or "APITimeoutError" in names:
        return LLMTimeoutError(
            f"The model '{llm.model}' did not answer within the configured time limit."
        )
    if status in (401, 403):
        return LLMUnavailableError("The LLM provider rejected the server's credentials.")
    if status == 404:
        hint = f" Run 'ollama pull {llm.model}'." if llm.provider == "ollama" else ""
        return LLMUnavailableError(f"The model '{llm.model}' is not available.{hint}")
    if status == 429:
        return LLMUnavailableError("The LLM provider's rate limit was reached.", retryable=True)
    if isinstance(status, int) and status >= 500:
        return LLMUnavailableError("The LLM provider had an internal error.", retryable=True)
    if isinstance(error, ConnectionError | httpx.TransportError) or "APIConnectionError" in names:
        hint = " Is Ollama running?" if llm.provider == "ollama" else ""
        return LLMUnavailableError(f"Cannot reach the {llm.provider} server.{hint}", retryable=True)
    logger.error("unexpected llm error", exc_info=error)
    return LLMResponseError("The model call failed unexpectedly.")


def create_llm(settings: Settings, provider: LLMProviderName, model: str) -> LangChainLLM:
    if provider not in ("ollama", "openai"):
        raise ValidationFailedError(f"Unknown LLM provider '{provider}'.")
    return LangChainLLM(settings, provider, model)
