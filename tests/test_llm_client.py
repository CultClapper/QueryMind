"""Unit tests for src.llm_client."""

import json
import urllib.error
from pathlib import Path

import pytest

from src.config import Settings, _load_settings
from src.llm_client import (
    FakeLLMClient,
    LLMError,
    OpenAICompatibleClient,
    create_client,
)


class FakeResponse:
    """Minimal stand-in for urllib's HTTPResponse."""

    def __init__(self, payload: dict):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return json.dumps(self._payload).encode("utf-8")


def _client(**overrides):
    params = dict(model="gpt-test", api_key="sk-test", base_url="https://example.com/v1")
    params.update(overrides)
    return OpenAICompatibleClient(**params)


def _settings(**overrides):
    params = dict(
        database_path=Path("database/sample.db"),
        max_sample_values=10,
        max_distinct_threshold=20,
        llm_provider="openai_compatible",
        llm_model="gpt-test",
        llm_api_key="sk-test",
        llm_base_url="https://example.com/v1",
        llm_timeout_seconds=60.0,
        max_result_rows=100,
        query_timeout_seconds=10.0,
        max_refinement_attempts=3,
        enable_explanation=True,
    )
    params.update(overrides)
    return Settings(**params)


def _patch_urlopen(monkeypatch, payload=None, side_effect=None):
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["request"] = request
        if side_effect is not None:
            raise side_effect
        return FakeResponse(payload)

    monkeypatch.setattr("src.llm_client._PROVIDER_HTTP.open", fake_urlopen)
    return captured


# --- Fake client ---------------------------------------------------------


def test_fake_returns_canned_responses_in_order():
    client = FakeLLMClient(responses=["SELECT 1", "SELECT 2"])
    assert client.complete("p1").text == "SELECT 1"
    assert client.complete("p2").text == "SELECT 2"
    assert client.calls == ["p1", "p2"]


def test_fake_responder_maps_prompt_to_response():
    client = FakeLLMClient(responder=lambda prompt: f"SQL for: {prompt[:5]}")
    assert client.complete("hello world").text == "SQL for: hello"


def test_fake_default_response():
    client = FakeLLMClient()
    assert client.complete("anything").text == "SELECT 1"


def test_fake_out_of_responses_raises():
    client = FakeLLMClient(responses=["SELECT 1"])
    client.complete("p1")
    with pytest.raises(LLMError, match="out of canned responses"):
        client.complete("p2")


def test_fake_records_usage():
    client = FakeLLMClient(responses=["SELECT 1"])
    completion = client.complete("How many students?")
    assert completion.usage.prompt_tokens == 3
    assert completion.usage.completion_tokens == 2


def test_fake_rejects_both_responses_and_responder():
    with pytest.raises(ValueError):
        FakeLLMClient(responses=["SELECT 1"], responder=lambda p: p)


# --- OpenAI-compatible client -------------------------------------------


def test_openai_client_sends_expected_request(monkeypatch):
    captured = _patch_urlopen(
        monkeypatch,
        payload={
            "choices": [{"message": {"content": "SELECT 1"}}],
            "usage": {"prompt_tokens": 42, "completion_tokens": 7},
        },
    )
    completion = _client().complete("hello")
    request = captured["request"]
    assert request.full_url == "https://example.com/v1/chat/completions"
    assert request.method == "POST"
    assert request.get_header("Authorization") == "Bearer sk-test"
    body = json.loads(request.data)
    assert body["model"] == "gpt-test"
    assert body["messages"] == [{"role": "user", "content": "hello"}]
    assert completion.text == "SELECT 1"
    assert completion.usage.prompt_tokens == 42
    assert completion.usage.completion_tokens == 7


def test_openai_client_without_api_key_raises(monkeypatch):
    def fail(request, timeout=None):
        raise AssertionError("urlopen should not be called")

    monkeypatch.setattr("src.llm_client._PROVIDER_HTTP.open", fail)
    with pytest.raises(LLMError, match="API key"):
        _client(api_key="").complete("hello")


def test_openai_client_without_model_raises(monkeypatch):
    def fail(request, timeout=None):
        raise AssertionError("urlopen should not be called")

    monkeypatch.setattr("src.llm_client._PROVIDER_HTTP.open", fail)
    with pytest.raises(LLMError, match="model"):
        _client(model="").complete("hello")


def test_openai_client_http_error(monkeypatch):
    error = urllib.error.HTTPError(
        "https://example.com/v1/chat/completions", 401, "Unauthorized", {}, None
    )
    _patch_urlopen(monkeypatch, side_effect=error)
    with pytest.raises(LLMError, match="401"):
        _client().complete("hello")


def test_openai_client_network_error(monkeypatch):
    error = urllib.error.URLError("connection refused")
    _patch_urlopen(monkeypatch, side_effect=error)
    with pytest.raises(LLMError, match="Could not reach the LLM provider"):
        _client().complete("hello")


def test_openai_client_unexpected_payload(monkeypatch):
    _patch_urlopen(monkeypatch, payload={"nope": True})
    with pytest.raises(LLMError, match="Unexpected LLM response"):
        _client().complete("hello")


# --- Factory and config --------------------------------------------------


def test_create_client_default_provider():
    client = create_client(_settings())
    assert isinstance(client, OpenAICompatibleClient)
    assert client.model == "gpt-test"
    assert client.api_key == "sk-test"


def test_create_client_fake_provider():
    client = create_client(_settings(llm_provider="fake"))
    assert isinstance(client, FakeLLMClient)


def test_create_client_unknown_provider():
    with pytest.raises(ValueError, match="Unknown LLM provider"):
        create_client(_settings(llm_provider="nope"))


def test_settings_load_from_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("MAX_RESULT_ROWS", "50")
    monkeypatch.setenv("QUERY_TIMEOUT_SECONDS", "2.5")
    monkeypatch.setenv("MAX_REFINEMENT_ATTEMPTS", "5")
    monkeypatch.setenv("ENABLE_EXPLANATION", "false")
    cfg = _load_settings()
    assert cfg.llm_provider == "fake"
    assert cfg.llm_model == "env-model"
    assert cfg.llm_timeout_seconds == 12.5
    assert cfg.max_result_rows == 50
    assert cfg.query_timeout_seconds == 2.5
    assert cfg.max_refinement_attempts == 5
    assert cfg.enable_explanation is False


def test_provider_http_error_discards_body_and_url(monkeypatch):
    import io

    marker = "private-test-marker"
    body = io.BytesIO(marker.encode())
    error = urllib.error.HTTPError("https://example.com/" + marker, 429, marker, {}, body)
    _patch_urlopen(monkeypatch, side_effect=error)

    with pytest.raises(LLMError, match=r"^LLM request failed \(HTTP 429\)$"):
        _client().complete("hello")
    assert body.closed


def test_provider_success_payload_cannot_echo_configured_key(monkeypatch):
    _patch_urlopen(monkeypatch, payload={"choices": [{"message": {"content": "echo sk-test"}}]})
    with pytest.raises(LLMError, match="^Unexpected LLM response$"):
        _client().complete("hello")


def test_runtime_fake_does_not_retain_prompts():
    client = create_client(_settings(llm_provider="fake"))
    client.complete("private question")
    assert client.calls == []
