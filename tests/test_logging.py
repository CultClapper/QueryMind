"""Tests for structured pipeline logging (src/logging_utils.py)."""

import dataclasses
import json
import logging

import pytest

from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient, LLMError
from src.logging_utils import (
    JsonFormatter,
    RequestLogRecord,
    TokenUsage,
    UsageTrackingClient,
    configure_logging,
    new_request_id,
)
from src.pipeline import QueryMindPipeline

BROKEN_SQL = "SELECT no_such_column FROM pets"

CANONICAL_SQL = (
    "SELECT s.name FROM students s "
    "JOIN student_pets sp ON s.student_id = sp.student_id "
    "JOIN pets p ON sp.pet_id = p.pet_id "
    "WHERE p.pet_type = 'dog' ORDER BY s.name"
)


class _CaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def capture():
    """Capture everything the ``querymind`` logger emits."""
    logger = logging.getLogger("querymind")
    handler = _CaptureHandler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield handler.records
    logger.removeHandler(handler)
    logger.setLevel(old_level)


def _question_in_prompt(prompt: str) -> str:
    marker = "Question:\n"
    start = prompt.find(marker)
    assert start != -1
    start += len(marker)
    end = prompt.find("\n\n", start)
    return (prompt[start:] if end == -1 else prompt[start:end]).strip()


def _responder(generate_sql=None, correct_with=None):
    def respond(prompt: str) -> str:
        if prompt.startswith("Return one corrected SELECT query only"):
            return (correct_with or (lambda q: CANONICAL_SQL))(
                _question_in_prompt(prompt)
            )
        if prompt.startswith("Return the SQL query only"):
            return (generate_sql or (lambda q: CANONICAL_SQL))(
                _question_in_prompt(prompt)
            )
        if prompt.startswith("Identify the likely"):
            return "A referenced column does not exist."
        return "It reads the matching rows."

    return respond


def _pipeline(db_path, db_schema, responder, **kwargs):
    return QueryMindPipeline(
        client=FakeLLMClient(responder=responder),
        schema=db_schema,
        executor=SQLExecutor(db_path),
        enable_explanation=False,
        **kwargs,
    )


def _single_log(capture) -> dict:
    assert len(capture) == 1, f"expected one log record, got {len(capture)}"
    return capture[0].qm


# ---------------------------------------------------------------------------
# UsageTrackingClient
# ---------------------------------------------------------------------------


def test_new_request_id_is_unique():
    assert new_request_id() != new_request_id()
    assert len(new_request_id()) == 32


def test_usage_tracking_client_delegates_and_accumulates():
    fake = FakeLLMClient(responses=["a b", "c d e"])
    tracker = UsageTrackingClient(fake)
    assert tracker.provider == fake.provider
    assert tracker.model == fake.model

    with tracker.track() as usage:
        tracker.complete("one two three")
        tracker.complete("four five")
    assert usage.llm_calls == 2
    assert usage.prompt_tokens == 5
    assert usage.completion_tokens == 5
    assert usage.llm_time_ms >= 0
    with tracker.track() as next_usage:
        assert next_usage.llm_calls == 0


# ---------------------------------------------------------------------------
# Pipeline run logging
# ---------------------------------------------------------------------------


def test_pipeline_logs_successful_run(capture, db_path, db_schema):
    pipeline = _pipeline(db_path, db_schema, _responder())
    result = pipeline.run("Which students own dogs?")
    assert result.success

    log = _single_log(capture)
    assert log["request_id"]
    assert log["success"] is True
    assert log["error"] is None
    assert log["attempts"] == 1
    assert log["latency_ms"] >= 0
    assert log["token_usage"]["llm_calls"] == 1
    assert log["token_usage"]["prompt_tokens"] > 0
    for stage in ("retrieval_ms", "generation_ms", "execution_ms"):
        assert stage in log["stage_timings_ms"]

    # The emitted line is valid JSON and leaks no secrets.
    line = JsonFormatter().format(capture[0])
    payload = json.loads(line)
    assert payload["event"] == "pipeline_run"
    assert "Which students own dogs?" not in json.dumps(payload)
    assert "generated_sql" not in payload
    assert "retrieved_columns" not in payload


def test_pipeline_logs_refined_run(capture, db_path, db_schema):
    def generate(question: str) -> str:
        return BROKEN_SQL  # fails execution -> refinement path

    pipeline = _pipeline(db_path, db_schema, _responder(generate_sql=generate))
    result = pipeline.run("Which students own dogs?")
    assert result.success and result.attempts == 2

    log = _single_log(capture)
    assert log["success"] is True
    assert log["attempts"] == 2
    assert log["token_usage"]["llm_calls"] == 3  # generate + reflect + correct
    assert "refinement_ms" in log["stage_timings_ms"]


def test_pipeline_logs_unsafe_sql(capture, db_path, db_schema):
    pipeline = _pipeline(
        db_path, db_schema, _responder(generate_sql=lambda q: "DELETE FROM students")
    )
    result = pipeline.run("Which students own dogs?")
    assert not result.success

    log = _single_log(capture)
    assert log["success"] is False
    assert log["attempts"] == 0
    assert log["error"]


def test_pipeline_logs_llm_error(capture, db_path, db_schema):
    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responses=[]),
        schema=db_schema,
        executor=SQLExecutor(db_path),
        enable_explanation=False,
    )
    result = pipeline.run("Which students own dogs?")
    assert not result.success and result.error == "Model request failed"

    log = _single_log(capture)
    assert log["success"] is False
    assert log["attempts"] == 0
    assert log["error"] == "Model request failed"
    assert log["token_usage"]["llm_calls"] == 1


def test_pipeline_logs_unexpected_exception_and_reraises(capture, db_path, db_schema):
    class ExplodingExecutor:
        def execute(self, sql):
            raise RuntimeError("boom")

    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responder=_responder()),
        schema=db_schema,
        executor=ExplodingExecutor(),
        enable_explanation=False,
    )
    with pytest.raises(RuntimeError):
        pipeline.run("Which students own dogs?")

    log = _single_log(capture)
    assert log["success"] is False
    assert log["error"] == "Internal query error"
    assert "boom" not in json.dumps(log)


# ---------------------------------------------------------------------------
# Formatter and configuration
# ---------------------------------------------------------------------------


def test_json_formatter_merges_extra_fields():
    record = logging.LogRecord(
        "querymind", logging.INFO, __file__, 1, "pipeline_run", None, None
    )
    record.qm = {"request_id": "abc123", "attempts": 2}
    payload = json.loads(JsonFormatter().format(record))
    assert payload["event"] == "pipeline_run"
    assert payload["request_id"] == "abc123"
    assert payload["attempts"] == 2
    assert payload["level"] == "INFO"
    assert "timestamp" in payload


def test_configure_logging_is_idempotent():
    logger = logging.getLogger("querymind")
    snapshot = list(logger.handlers)
    try:
        configure_logging(force=True)  # deterministic baseline: one JSON handler
        assert len(logger.handlers) == 1
        assert isinstance(logger.handlers[0].formatter, JsonFormatter)

        configure_logging()  # repeated calls never add duplicate handlers
        configure_logging()
        assert len(logger.handlers) == 1
        assert isinstance(logger.handlers[0].formatter, JsonFormatter)
    finally:
        logger.handlers.clear()
        logger.handlers.extend(snapshot)


def test_configure_logging_supports_text_format(monkeypatch):
    from src import config as config_module

    text_settings = dataclasses.replace(config_module.settings, log_format="text")
    monkeypatch.setattr(config_module, "settings", text_settings)

    logger = logging.getLogger("querymind")
    snapshot = list(logger.handlers)
    try:
        configure_logging(force=True, level="INFO")
        assert len(logger.handlers) == 1
        assert not isinstance(logger.handlers[0].formatter, JsonFormatter)
    finally:
        logger.handlers.clear()
        logger.handlers.extend(snapshot)


def test_request_log_record_serializes():
    record = RequestLogRecord(
        request_id="r1",
        token_usage=TokenUsage(llm_calls=1, prompt_tokens=10, completion_tokens=4),
    )
    payload = json.loads(record.model_dump_json())
    assert payload["token_usage"]["llm_calls"] == 1
    assert payload["success"] is False


def test_parallel_queries_use_isolated_metrics_and_sanitized_errors(capture, db_path, db_schema):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from fastapi.testclient import TestClient

    from app import create_app

    barrier = Barrier(2)

    def responder(prompt):
        if "Write a concise explanation" in prompt:
            return "Counts students."
        barrier.wait(timeout=5)
        if "private-test-marker" in prompt:
            raise LLMError("provider diagnostics /private/path private-test-marker")
        return "SELECT COUNT(*) FROM students"

    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responder=responder, record_calls=False),
        schema=db_schema, executor=SQLExecutor(db_path), enable_explanation=True,
    )
    with TestClient(create_app(pipeline=pipeline)) as client, ThreadPoolExecutor(2) as pool:
        futures = [
            pool.submit(client.post, "/query", json={"question": question})
            for question in ("How many students?", "How many students private-test-marker?")
        ]
        success, failure = [future.result(timeout=10) for future in futures]

    assert success.json()["rows"] == [[5]]
    assert failure.json()["error"] == "Model request failed"
    assert "private-test-marker" not in failure.text
    records = [record.qm for record in capture if record.getMessage() == "pipeline_run"]
    assert len(records) == 2
    assert len({record["request_id"] for record in records}) == 2
    by_outcome = {record["success"]: record for record in records}
    assert by_outcome[True]["token_usage"]["llm_calls"] == 2
    assert by_outcome[False]["token_usage"]["llm_calls"] == 1
    assert by_outcome[False]["token_usage"]["prompt_tokens"] == 0
    assert "private-test-marker" not in json.dumps(records)
