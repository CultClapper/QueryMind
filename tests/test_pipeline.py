"""Unit tests for src.pipeline.

Covers the PROJECT_CONTEXT.md section 21 pipeline cases: first-attempt
success, refinement recovery, retry limit, and unsafe SQL rejection.
"""

import pytest

from src.config import settings
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.schema import extract_schema

QUESTION = "Which students are in the database?"


def _pipeline(db_schema, db_path, client, **overrides):
    params = dict(client=client, schema=db_schema, executor=SQLExecutor(db_path))
    params.update(overrides)
    return QueryMindPipeline(**params)


def test_first_attempt_success(db_schema, db_path):
    client = FakeLLMClient(responses=["SELECT name FROM students ORDER BY student_id"])
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is True
    assert result.sql == "SELECT name FROM students ORDER BY student_id"
    assert result.columns == ["name"]
    assert result.rows == [["Alice"], ["Meera"], ["Bob"], ["Carlos"], ["Diana"]]
    assert result.attempts == 1
    assert result.error is None


def test_refinement_recovers_from_failure(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "SELECT name FROM nope",
            "the table name is wrong",
            "SELECT name FROM students",
        ]
    )
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is True
    assert result.sql == "SELECT name FROM students"
    assert result.attempts == 2
    assert result.rows == [["Alice"], ["Meera"], ["Bob"], ["Carlos"], ["Diana"]]


def test_retry_limit_reached(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "SELECT name FROM nope0",
            "r1", "SELECT name FROM nope1",
            "r2", "SELECT name FROM nope2",
            "r3", "SELECT name FROM nope3",
        ]
    )
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is False
    assert result.attempts == 4
    assert "no such table: nope3" in (result.error or "")


def test_unsafe_sql_rejected(db_schema, db_path):
    client = FakeLLMClient(responses=["DROP TABLE students"])
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is False
    assert "keyword not allowed" in (result.error or "")
    assert result.attempts == 0


def test_no_relevant_context(db_schema, db_path):
    client = FakeLLMClient(responses=["SELECT 1"])
    result = _pipeline(db_schema, db_path, client).run("What is the meaning of life?")
    assert result.success is False
    assert "no relevant schema context" in (result.error or "")
    assert client.calls == []  # the LLM was never called


def test_no_usable_sql(db_schema, db_path):
    client = FakeLLMClient(responses=[""])
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is False
    assert "no usable SQL" in (result.error or "")


def test_llm_error_returns_error_result(db_schema, db_path):
    client = FakeLLMClient(responses=[])
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is False
    assert "out of canned responses" in (result.error or "")


def test_explanation_included_on_success(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "SELECT name FROM students ORDER BY student_id",
            "This query lists all students in the database.",
        ]
    )
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is True
    assert result.explanation == "This query lists all students in the database."


def test_refined_success_includes_explanation(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "SELECT name FROM nope",
            "the table name is wrong",
            "SELECT name FROM students",
            "This lists all students.",
        ]
    )
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is True
    assert result.attempts == 2
    assert result.explanation == "This lists all students."


def test_explanation_disabled(db_schema, db_path):
    client = FakeLLMClient(responses=["SELECT name FROM students"])
    result = _pipeline(db_schema, db_path, client, enable_explanation=False).run(
        QUESTION
    )
    assert result.success is True
    assert result.explanation is None
    assert len(client.calls) == 1  # the LLM was called only for generation


def test_explanation_failure_keeps_result(db_schema, db_path):
    # No canned response left for the explanation call: the query result
    # must still succeed with explanation=None.
    client = FakeLLMClient(responses=["SELECT name FROM students"])
    result = _pipeline(db_schema, db_path, client).run(QUESTION)
    assert result.success is True
    assert result.explanation is None


def test_pipeline_real_sample_db():
    if not settings.database_path.exists():
        pytest.skip("database/sample.db has not been created; run python create_db.py")
    client = FakeLLMClient(
        responses=[
            "SELECT count(*) FROM students s "
            "JOIN student_pets sp ON s.student_id = sp.student_id "
            "JOIN pets p ON sp.pet_id = p.pet_id "
            "WHERE s.gender = 'F' AND p.pet_type = 'dog'"
        ]
    )
    result = QueryMindPipeline(client=client).run("How many female students own dogs?")
    assert result.success is True
    assert result.rows == [[3]]
    assert result.attempts == 1