"""Unit tests for src.refiner.

Uses the real SQLExecutor against the fixture database and a
deterministic FakeLLMClient (see PROJECT_CONTEXT.md section 21).
"""

from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.refiner import SQLRefiner

QUESTION = "Which female students own dogs?"


def test_refine_success_after_single_correction(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "The table 'student' does not exist; it is 'students'.",
            "SELECT gender FROM students",
        ]
    )
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=3)
    result = refiner.refine(
        QUESTION, "SELECT sex FROM student", "no such table: student"
    )
    assert result.success is True
    assert result.sql == "SELECT gender FROM students"
    assert result.attempts == 1
    assert result.reason == "The table 'student' does not exist; it is 'students'."


def test_refine_retries_until_success(db_schema, db_path):
    # First correction still fails (bad table), second one works.
    client = FakeLLMClient(
        responses=[
            "reason one",
            "SELECT name FROM nope",
            "reason two",
            "SELECT name FROM students",
        ]
    )
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=3)
    result = refiner.refine(QUESTION, "SELECT name FROM nope0", "no such table: nope0")
    assert result.success is True
    assert result.sql == "SELECT name FROM students"
    assert result.attempts == 2
    assert result.reason == "reason two"


def test_refine_reaches_retry_limit(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "r1", "SELECT name FROM nope1",
            "r2", "SELECT name FROM nope2",
            "r3", "SELECT name FROM nope3",
        ]
    )
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=3)
    result = refiner.refine(QUESTION, "SELECT name FROM nope0", "no such table: nope0")
    assert result.success is False
    assert result.attempts == 3
    assert result.sql == "SELECT name FROM nope3"
    assert "no such table: nope3" in (result.error or "")


def test_refine_treats_unsafe_sql_as_retryable(db_schema, db_path):
    client = FakeLLMClient(
        responses=[
            "r1",
            "DROP TABLE students",
            "r2",
            "SELECT name FROM students",
        ]
    )
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=3)
    result = refiner.refine(QUESTION, "SELECT name FROM nope", "no such table: nope")
    assert result.success is True
    assert result.sql == "SELECT name FROM students"
    assert result.attempts == 2


def test_refine_no_usable_sql(db_schema, db_path):
    client = FakeLLMClient(responses=["reason", "```\n\n```"])
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=3)
    result = refiner.refine(QUESTION, "SELECT name FROM nope", "no such table: nope")
    assert result.success is False
    assert result.sql is None
    assert result.attempts == 1


def test_refine_zero_attempts(db_schema, db_path):
    client = FakeLLMClient(responses=["x", "y"])
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=0)
    result = refiner.refine(QUESTION, "SELECT 1", "boom")
    assert result.success is False
    assert result.attempts == 0


def test_refine_prompts_carry_error_and_sql(db_schema, db_path):
    client = FakeLLMClient(responses=["reason", "SELECT name FROM students"])
    refiner = SQLRefiner(client, db_schema, executor=SQLExecutor(db_path), max_attempts=3)
    refiner.refine(QUESTION, "SELECT name FROM nope", "no such table: nope")
    reflection_prompt, correction_prompt = client.calls
    assert "no such table: nope" in reflection_prompt
    assert "SELECT name FROM nope" in reflection_prompt
    assert "Do not generate SQL yet" in reflection_prompt
    assert "reason" in correction_prompt
    assert "no such table: nope" in correction_prompt
    assert "Return one corrected SELECT query only" in correction_prompt