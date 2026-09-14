"""Unit tests for src.explainer."""

from src.executor import ExecutionResult
from src.explainer import SQLExplainer
from src.llm_client import FakeLLMClient

QUESTION = "How many female students own dogs?"


def _result(columns=None):
    # No coercion: an explicit empty list must stay empty.
    return ExecutionResult(success=True, columns=columns)


def test_explain_returns_text():
    client = FakeLLMClient(
        responses=["The query joins three tables and counts female dog owners."]
    )
    explanation = SQLExplainer(client).explain(
        QUESTION, "SELECT count(*) FROM students", _result()
    )
    assert explanation == "The query joins three tables and counts female dog owners."


def test_explain_prompt_contains_context():
    client = FakeLLMClient(responses=["ok"])
    SQLExplainer(client).explain(
        QUESTION, "SELECT count(*) FROM students", _result(["count(*)"])
    )
    prompt = client.calls[0]
    assert QUESTION in prompt
    assert "SELECT count(*) FROM students" in prompt
    assert "count(*)" in prompt


def test_explain_no_columns():
    client = FakeLLMClient(responses=["ok"])
    SQLExplainer(client).explain(QUESTION, "SELECT 1", _result([]))
    assert "(none)" in client.calls[0]