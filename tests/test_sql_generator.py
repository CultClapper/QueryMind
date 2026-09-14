"""Unit tests for src.sql_generator."""

import pytest

from src.llm_client import FakeLLMClient, LLMError
from src.sql_generator import SQLGenerator, normalize_sql

CANONICAL = "How many female students own dogs?"


# --- normalize_sql -------------------------------------------------------


def test_normalize_plain_sql():
    assert normalize_sql("  SELECT 1  ") == "SELECT 1"


def test_normalize_trailing_semicolon():
    assert normalize_sql("SELECT 1;") == "SELECT 1"
    assert normalize_sql("SELECT 1;\n") == "SELECT 1"


def test_normalize_markdown_fence_with_language():
    assert normalize_sql("```sql\nSELECT 1;\n```") == "SELECT 1"


def test_normalize_markdown_fence_plain():
    assert normalize_sql("```\nSELECT 1\n```") == "SELECT 1"


def test_normalize_fence_with_trailing_newline():
    assert normalize_sql("```sql\nSELECT 1;\n```\n") == "SELECT 1"


def test_normalize_empty():
    assert normalize_sql("") == ""
    assert normalize_sql("   \n  ") == ""


def test_normalize_semicolon_only():
    assert normalize_sql(";") == ""


# --- SQLGenerator --------------------------------------------------------


def test_generate_returns_sql_and_raw(db_schema):
    client = FakeLLMClient(responses=["SELECT 1"])
    result = SQLGenerator(client).generate(CANONICAL, db_schema)
    assert result.sql == "SELECT 1"
    assert result.raw_response == "SELECT 1"


def test_generate_normalizes_markdown(db_schema):
    client = FakeLLMClient(responses=["```sql\nSELECT 1;\n```"])
    result = SQLGenerator(client).generate(CANONICAL, db_schema)
    assert result.sql == "SELECT 1"


def test_generate_empty_response_yields_none(db_schema):
    client = FakeLLMClient(responses=[""])
    result = SQLGenerator(client).generate(CANONICAL, db_schema)
    assert result.sql is None


def test_generate_builds_prompt_with_question_and_schema(db_schema):
    client = FakeLLMClient(responses=["SELECT 1"])
    SQLGenerator(client).generate(CANONICAL, db_schema)
    prompt = client.calls[0]
    assert "SQLite" in prompt
    assert "Table: students" in prompt
    assert prompt.index("Schema:") < prompt.index(f"Question:\n{CANONICAL}")


def test_generate_propagates_usage_and_model(db_schema):
    client = FakeLLMClient(responses=["SELECT 1"], model="fake-model")
    result = SQLGenerator(client).generate(CANONICAL, db_schema)
    assert result.model == "fake-model"
    assert result.usage is not None
    assert result.usage.completion_tokens == 2


def test_generate_custom_dialect(db_schema):
    client = FakeLLMClient(responses=["SELECT 1"])
    SQLGenerator(client, dialect="PostgreSQL").generate(CANONICAL, db_schema)
    assert "PostgreSQL" in client.calls[0]


def test_generate_with_retrieved_context(db_schema):
    from src.retrieval import retrieve

    client = FakeLLMClient(responses=["SELECT 1"])
    context = retrieve(CANONICAL, db_schema).context
    result = SQLGenerator(client).generate(CANONICAL, context)
    assert result.sql == "SELECT 1"
    assert "values: F, M" in client.calls[0]


def test_generate_propagates_client_errors(db_schema):
    client = FakeLLMClient(responses=["SELECT 1"])
    client.complete("consume the only response")
    with pytest.raises(LLMError):
        SQLGenerator(client).generate(CANONICAL, db_schema)