"""Structured logging for QueryMind.

Every pipeline run emits one JSON log line carrying the full request
context: request id, question, retrieved schema, generated and refined
SQL, validation result, execution outcome, refinement reason, attempt
count, latency, model name and token usage.

Secrets are never logged: the LLM API key stays inside the client and
appears in no log record.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from .llm_client import LLMClient, LLMCompletion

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
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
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


class _CallRecord(BaseModel):
    """Usage of a single LLM completion call."""

    prompt_tokens: int
    completion_tokens: int
    duration_ms: float


class UsageTrackingClient(LLMClient):
    """Wraps any LLMClient and records usage of every completion call.

    The wrapper is transparent: provider/model are delegated and the
    completion is returned unchanged. ``usage_since(mark)`` aggregates
    the calls made after ``mark`` (a previously captured
    ``len(self.calls)``), so concurrent runs each report their own
    usage.
    """

    def __init__(self, inner: LLMClient) -> None:
        super().__init__(provider=inner.provider, model=inner.model)
        self.inner = inner
        self.calls: list[_CallRecord] = []

    def complete(self, prompt: str) -> LLMCompletion:
        start = time.perf_counter()
        completion = self.inner.complete(prompt)
        self.calls.append(
            _CallRecord(
                prompt_tokens=completion.usage.prompt_tokens or 0,
                completion_tokens=completion.usage.completion_tokens or 0,
                duration_ms=(time.perf_counter() - start) * 1000,
            )
        )
        return completion

    def usage_since(self, mark: int) -> TokenUsage:
        """Aggregate usage of the calls made after ``mark``."""
        recent = self.calls[mark:]
        return TokenUsage(
            llm_calls=len(recent),
            prompt_tokens=sum(call.prompt_tokens for call in recent),
            completion_tokens=sum(call.completion_tokens for call in recent),
            llm_time_ms=sum(call.duration_ms for call in recent),
        )


class RequestLogRecord(BaseModel):
    """One structured log record per pipeline run.

    Field mapping from the spec: ``attempts`` is the spec's
    attempt_count, ``success``/``error`` cover execution_success /
    execution_error, and ``model`` is the model name.
    """

    request_id: str
    question: str
    retrieved_tables: list[str] = Field(default_factory=list)
    retrieved_columns: dict[str, list[str]] = Field(default_factory=dict)
    generated_sql: str | None = None
    refined_sql: str | None = None
    validation_result: str | None = None
    success: bool = False
    error: str | None = None
    refinement_reason: str | None = None
    attempts: int = 0
    latency_ms: float = 0.0
    model: str | None = None
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)


def log_pipeline_run(record: RequestLogRecord) -> None:
    """Emit one structured log line for a pipeline run."""
    logging.getLogger(LOGGER_NAME).info(
        "pipeline_run", extra={"qm": record.model_dump()}
    )
