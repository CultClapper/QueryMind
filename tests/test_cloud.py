"""Offline coverage for cloud routing, privacy, and request metrics."""

import io
import json
import urllib.error
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import app
from src import llm_client
from src.config import _load_settings
from src.llm_client import LLMError, create_client
from src.prompts import cloud_schema_context
from src.schema import ColumnInfo, DatabaseSchema, TableSchema


@pytest.fixture
def cloud_config():
    return replace(
        _load_settings(), llm_provider="auto", groq_api_key="test-groq-key",
        gemini_api_key="test-gemini-key",
        groq_model="openai/gpt-oss-20b", gemini_model="gemini-3.5-flash-lite",
    )


def _reply(text="SELECT COUNT(*) FROM Track", model="provider-reported-model"):
    return {"model": model, "choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 31, "completion_tokens": 8}}


def _transport(monkeypatch, outcomes):
    observed = []
    pending = iter(outcomes)

    def send(request, timeout):
        recorded = json.loads(request.data)
        observed.append((request.host, recorded, timeout))
        assert request.get_header("User-agent") == (
            "QueryMind/0.1.0" if request.host == "api.groq.com" else None
        )
        assert request.get_header("Authorization") == (
            "Bearer test-groq-key" if request.host == "api.groq.com" else "Bearer test-gemini-key"
        )
        outcome = next(pending)
        if isinstance(outcome, int):
            raise urllib.error.HTTPError(
                request.full_url, outcome, "secret diagnostics", {}, io.BytesIO(b"secret body"),
            )
        if isinstance(outcome, Exception):
            raise outcome
        return io.BytesIO(json.dumps(outcome).encode())

    monkeypatch.setattr(llm_client._PROVIDER_HTTP, "open", send)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _: None)
    return observed


def test_groq_first_and_actual_metrics(monkeypatch, cloud_config):
    observed = _transport(monkeypatch, [_reply()])
    completion = create_client(cloud_config).complete("question")
    assert observed[0][0] == "api.groq.com"
    assert observed[0][1]["model"] == cloud_config.groq_model
    assert completion.model == "provider-reported-model"
    assert not completion.fallback_used
    call, = completion.provider_calls
    assert call.provider == "groq"
    assert call.http_attempts == 1 and call.latency_ms >= 0
    assert call.usage.prompt_tokens == 31 and call.usage.completion_tokens == 8


@pytest.mark.parametrize("primary,attempts,code", [
    ([429], 1, "quota"),
    ([TimeoutError(), TimeoutError()], 2, "timeout"),
    ([503, 503], 2, "unavailable"),
    ([urllib.error.URLError("unreachable")] * 2, 2, "network"),
])
def test_auto_fallback_is_bounded_and_request_local(monkeypatch, cloud_config, primary, attempts, code):
    observed = _transport(monkeypatch, [*primary, _reply(), _reply(), _reply()])
    client = create_client(cloud_config)
    request = client.for_request()
    completion = request.complete("question")
    assert completion.fallback_used
    assert [call.provider for call in completion.provider_calls] == ["groq", "gemini"]
    assert completion.provider_calls[0].error_code == code
    assert completion.provider_calls[0].http_attempts == attempts
    assert request.complete("explain").fallback_used
    assert not client.for_request().complete("new question").fallback_used
    assert [entry[0] for entry in observed] == (
        ["api.groq.com"] * attempts
        + ["generativelanguage.googleapis.com"] * 2
        + ["api.groq.com"]
    )


@pytest.mark.parametrize("mode,status,code", [
    ("groq", 429, "quota"),
    ("gemini", 429, "quota"),
    ("auto", 401, "authentication"),
    ("auto", 403, "authentication"),
    ("auto", {}, "response"),
])
def test_explicit_modes_and_noneligible_failures_never_switch(monkeypatch, cloud_config, mode, status, code):
    observed = _transport(monkeypatch, [status])
    with pytest.raises(LLMError) as failure:
        create_client(cloud_config, mode=mode).complete("question")
    assert failure.value.code == code
    assert not failure.value.fallback_used
    assert "secret" not in str(failure.value)
    assert len(observed) == 1
    if mode == "gemini":
        assert observed[0][0] == "generativelanguage.googleapis.com"
        assert observed[0][1]["model"] == cloud_config.gemini_model


@pytest.mark.parametrize("mode,missing", [
    ("auto", "groq_api_key"), ("groq", "groq_api_key"), ("gemini", "gemini_api_key"),
])
def test_missing_credentials_do_not_issue_http(monkeypatch, cloud_config, mode, missing):
    observed = _transport(monkeypatch, [])
    with pytest.raises(LLMError) as failure:
        create_client(replace(cloud_config, **{missing: ""}), mode=mode).complete("question")
    assert failure.value.code == "configuration"
    assert failure.value.provider_calls[0].http_attempts == 0
    assert observed == []


def test_fallback_failure_reports_both_providers(monkeypatch, cloud_config):
    _transport(monkeypatch, [429, 401])
    with pytest.raises(LLMError) as failure:
        create_client(cloud_config).complete("question")
    assert failure.value.fallback_used
    assert [call.error_code for call in failure.value.provider_calls] == ["quota", "authentication"]


def test_transient_retry_succeeds_without_switching(monkeypatch, cloud_config):
    observed = _transport(monkeypatch, [503, _reply()])
    completion = create_client(cloud_config, mode="auto").complete("question")
    assert not completion.fallback_used
    assert completion.provider_calls[0].http_attempts == len(observed) == 2


def test_cloud_samples_require_exact_table_column_and_label():
    column = ColumnInfo(name="Name", type="TEXT")
    schema = DatabaseSchema(tables={
        "Genre": TableSchema(columns=[column], sample_values={"Name": ["Rock", "private label"]}),
        "Customer": TableSchema(columns=[column], sample_values={"Name": ["Rock"]}),
    })
    filtered = cloud_schema_context(schema)
    assert filtered.tables["Genre"].sample_values == {"Name": ["Rock"]}
    assert filtered.tables["Customer"].sample_values == {}
    assert filtered.tables["Customer"].columns == [column]
    assert schema.tables["Genre"].sample_values == {"Name": ["Rock", "private label"]}


def test_offline_mode_and_explicit_api_selection(monkeypatch, cloud_config):
    monkeypatch.setattr(llm_client, "settings", cloud_config)
    observed = _transport(monkeypatch, [_reply(), _reply("Counts tracks.")])
    with TestClient(app) as client:
        offline = client.post("/query", json={"question": "How many tracks?", "provider": "fake"})
        assert offline.json()["model_usage"]["provider_calls"][0]["provider"] == "fake"
        assert observed == []
        result = client.post("/query", json={"question": "How many tracks?", "provider": "gemini"}).json()
        invalid = client.post("/query", json={"question": "How many tracks?", "provider": "unknown"})
    assert invalid.status_code == 422
    assert result["success"] and result["rows"] == [[3503]] and result["attempts"] == 1
    metrics = result["model_usage"]
    assert not metrics["fallback_used"]
    assert metrics["prompt_tokens"] == 62 and metrics["completion_tokens"] == 16
    assert {call["provider"] for call in metrics["provider_calls"]} == {"gemini"}
    assert {call["model"] for call in metrics["provider_calls"]} == {"provider-reported-model"}
    assert "test-gemini-key" not in json.dumps(result)


def test_cloud_pipeline_limits_samples_and_keeps_retries_separate(
    monkeypatch, cloud_config, db_path, db_schema,
):
    from src.executor import SQLExecutor
    from src.pipeline import QueryMindPipeline

    observed = _transport(monkeypatch, [
        503, _reply("SELECT name FROM missing_table"),
        _reply("The query needs the students table."),
        _reply("SELECT name FROM students ORDER BY student_id"),
    ])
    pipeline = QueryMindPipeline(
        client=create_client(cloud_config, mode="groq"), schema=db_schema,
        executor=SQLExecutor(db_path), enable_explanation=False,
    )
    result = pipeline.run("Show students")
    assert result.success and result.rows[0] == ["Alice"]
    assert result.attempts == 2
    assert result.model_usage.llm_calls == 3
    assert [call.http_attempts for call in result.model_usage.provider_calls] == [2, 1, 1]
    assert len(observed) == 4
    for _, payload, _ in observed:
        prompt = payload["messages"][0]["content"]
        assert "Alice" not in prompt
        assert "Computer Science" not in prompt
        assert "values:" not in prompt
