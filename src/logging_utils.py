"""Structured logging and request-scoped model usage for QueryMind."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from .llm_client import LLMClient, LLMCompletion, LLMError, ProviderCall

LOGGER_NAME = "querymind"


def new_request_id() -> str:
    """A fresh request id (uuid4 hex)."""
    return uuid.uuid4().hex


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects.

    Anything passed via ``extra={"qm": {...}}`` is merged into the JSON
    object; timestamp, level, logger name and event are always present.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created)
            .astimezone()
            .isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        qm = getattr(record, "qm", None)
        if isinstance(qm, dict):
            payload.update(qm)
        return json.dumps(payload, default=str)


def configure_logging(level: str | None = None, force: bool = False) -> None:
    """Attach a JSON stream handler to the ``querymind`` logger.

    Idempotent: repeated calls never add duplicate handlers unless
    ``force`` is True. Level and format default to the ``LOG_LEVEL`` /
    ``LOG_FORMAT`` settings; only the ``json`` format is structured,
    anything else falls back to plain text.
    """
    from .config import settings

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel((level or settings.log_level).upper())
    if logger.handlers and not force:
        return
    handler = logging.StreamHandler(sys.stderr)
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.propagate = False


class TokenUsage(BaseModel):
    """Aggregated token usage for one pipeline run."""

    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_time_ms: float = 0.0
    fallback_used: bool = False
    provider_calls: list[ProviderCall] = Field(default_factory=list)


class UsageTrackingClient(LLMClient):
    """Accumulate completion metrics only within the active request."""

    def __init__(self, inner: LLMClient) -> None:
        super().__init__(provider=inner.provider, model=inner.model)
        self.inner = inner
        self._request: ContextVar[tuple[TokenUsage, LLMClient] | None] = ContextVar(
            "querymind_llm_request", default=None,
        )

    @contextmanager
    def track(self) -> Iterator[TokenUsage]:
        usage = TokenUsage()
        token = self._request.set((usage, self.inner.for_request()))
        try:
            yield usage
        finally:
            self._request.reset(token)

    def complete(self, prompt: str) -> LLMCompletion:
        request = self._request.get()
        if request is None:
            return self.inner.complete(prompt)
        usage, client = request
        start = time.perf_counter()
        try:
            completion = client.complete(prompt)
            usage.prompt_tokens += completion.usage.prompt_tokens or 0
            usage.completion_tokens += completion.usage.completion_tokens or 0
            usage.fallback_used |= completion.fallback_used
            usage.provider_calls.extend(completion.provider_calls or (
                ProviderCall(
                    provider=client.provider, model=completion.model, usage=completion.usage,
                    latency_ms=(time.perf_counter() - start) * 1000,
                ),
            ))
            return completion
        except LLMError as exc:
            usage.fallback_used |= exc.fallback_used
            usage.provider_calls.extend(exc.provider_calls)
            raise
        finally:
            usage.llm_calls += 1
            usage.llm_time_ms += (time.perf_counter() - start) * 1000


class RequestLogRecord(BaseModel):
    """Operational metadata with no request or provider text."""

    request_id: str
    success: bool = False
    error: str | None = None
    attempts: int = 0
    truncated: bool = False
    latency_ms: float = 0.0
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)


def log_pipeline_run(record: RequestLogRecord) -> None:
    """Emit one structured log line for a pipeline run."""
    logging.getLogger(LOGGER_NAME).info(
        "pipeline_run", extra={"qm": record.model_dump()}
    )
