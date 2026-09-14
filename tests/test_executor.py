"""Unit tests for src.executor."""

from pathlib import Path

import pytest

from src.executor import SQLExecutor
from src.sql_validator import UnsafeQueryError


def test_successful_select(db_path):
    result = SQLExecutor(db_path).execute(
        "SELECT name FROM students ORDER BY student_id"
    )
    assert result.success is True
    assert result.columns == ["name"]
    assert result.rows == [["Alice"], ["Meera"], ["Bob"], ["Carlos"], ["Diana"]]
    assert result.error is None
    assert result.execution_time_ms is not None
    assert result.truncated is False


def test_invalid_table(db_path):
    result = SQLExecutor(db_path).execute("SELECT * FROM nope")
    assert result.success is False
    assert "no such table" in (result.error or "")


def test_invalid_column(db_path):
    result = SQLExecutor(db_path).execute("SELECT sex FROM students")
    assert result.success is False
    assert "no such column" in (result.error or "")


def test_syntax_error(db_path):
    # Passes validation (starts with SELECT) but is not valid SQL.
    result = SQLExecutor(db_path).execute("SELECT FROM")
    assert result.success is False
    assert "syntax error" in (result.error or "")


def test_row_limit(db_path):
    result = SQLExecutor(db_path, max_rows=2).execute(
        "SELECT name FROM students ORDER BY student_id"
    )
    assert result.success is True
    assert result.rows == [["Alice"], ["Meera"]]
    assert result.truncated is True


def test_no_row_limit(db_path):
    result = SQLExecutor(db_path, max_rows=None).execute(
        "SELECT name FROM students ORDER BY student_id"
    )
    assert result.success is True
    assert len(result.rows) == 5
    assert result.truncated is False


def test_empty_result(db_path):
    result = SQLExecutor(db_path).execute(
        "SELECT name FROM students WHERE gender = 'X'"
    )
    assert result.success is True
    assert result.rows == []
    assert result.columns == ["name"]


def test_explain_plan(db_path):
    result = SQLExecutor(db_path).execute("EXPLAIN QUERY PLAN SELECT * FROM students")
    assert result.success is True
    assert result.rows


def test_unsafe_sql_raises(db_path):
    with pytest.raises(UnsafeQueryError):
        SQLExecutor(db_path).execute("DROP TABLE students")


def test_missing_database():
    result = SQLExecutor(Path("does-not-exist.db")).execute("SELECT 1")
    assert result.success is False
    assert "open database file" in (result.error or "")


def test_query_timeout(db_path):
    slow_sql = (
        "WITH RECURSIVE cnt(x) AS ("
        "SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 100000000"
        ") SELECT count(*) FROM cnt"
    )
    result = SQLExecutor(db_path, timeout_seconds=0.01).execute(slow_sql)
    assert result.success is False
    assert "timed out" in (result.error or "")