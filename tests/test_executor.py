"""Unit tests for src.executor."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from src.executor import SQLExecutor, _install_authorizer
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
    assert result.error == "database unavailable"


def test_query_timeout(db_path):
    slow_sql = (
        "WITH RECURSIVE cnt(x) AS ("
        "SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 100000000"
        ") SELECT count(*) FROM cnt"
    )
    result = SQLExecutor(db_path, timeout_seconds=0.01).execute(slow_sql)
    assert result.success is False
    assert "timed out" in (result.error or "")


def test_select_join_cte_subquery_and_quoted_literals(db_path):
    sql = """
        WITH owners AS (
            SELECT s.name, p.pet_type
            FROM students AS s
            JOIN student_pets AS sp ON sp.student_id = s.student_id
            JOIN pets AS p ON p.pet_id = sp.pet_id
        )
        SELECT name, replace('DELETE; -- test', 'test', 'ok') AS "update"
        FROM owners
        WHERE pet_type IN (SELECT pet_type FROM pets WHERE pet_name = 'Rex')
        ORDER BY name
    """
    result = SQLExecutor(db_path).execute(sql)
    assert result.success
    assert result.columns == ["name", "update"]
    assert result.rows and result.rows[0] == ["Alice", "DELETE; -- ok"]


@pytest.mark.parametrize("sql", [
    "SELECT name FROM sqlite_schema",
    "SELECT COUNT(*) FROM sqlite_schema",
    "SELECT name FROM pragma_table_info('students')",
    "SELECT sqlite_version()",
])
def test_engine_denies_reads_and_functions_outside_policy(db_path, sql):
    with pytest.raises(UnsafeQueryError, match="not authorized"):
        SQLExecutor(db_path).execute(sql)


def test_application_database_path_is_encoded_as_a_uri(regression_db_path):
    target = regression_db_path.with_name("fixture ?#.db")
    regression_db_path.rename(target)
    result = SQLExecutor(target).execute("SELECT COUNT(*) FROM students")
    assert result.rows == [[8]]


def test_database_error_omits_sql_identifier(db_path):
    result = SQLExecutor(db_path).execute('SELECT * FROM "private-identifier"')
    assert result.error == "no such table"

def test_engine_authorization_alone_denies_write_on_regression_fixture(db_path):
    with closing(sqlite3.connect(db_path)) as connection:
        denied = _install_authorizer(connection)
        with pytest.raises(sqlite3.DatabaseError):
            connection.execute("DELETE FROM students")
        assert denied()
        assert connection.execute("SELECT COUNT(*) FROM students").fetchone() == (5,)


def test_engine_policy_denies_views_including_count(db_path):
    with closing(sqlite3.connect(db_path)) as connection:
        connection.execute("CREATE VIEW public_view AS SELECT 1 AS value")
    executor = SQLExecutor(db_path)
    with pytest.raises(UnsafeQueryError, match="not authorized"):
        executor.execute("SELECT COUNT(*) FROM public_view")


def test_count_derived_table_and_recursive_cte(db_path):
    result = SQLExecutor(db_path).execute(
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 5) "
        "SELECT COUNT(*) FROM (SELECT x FROM n WHERE x >= 2)"
    )
    assert result.rows == [[4]]


@pytest.mark.parametrize("limits", [
    {"max_rows": -1},
    {"timeout_seconds": 0},
    {"timeout_seconds": float("nan")},
])
def test_invalid_limits_cannot_disable_execution_bounds(db_path, limits):
    with pytest.raises(ValueError):
        SQLExecutor(db_path, **limits)
