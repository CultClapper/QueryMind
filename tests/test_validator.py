"""Unit tests for src.sql_validator."""

import pytest

from src.sql_validator import UnsafeQueryError, require_safe, validate


def assert_valid(sql: str) -> None:
    result = validate(sql)
    assert result.valid is True, result.reason


def assert_invalid(sql: str, reason_part: str | None = None) -> None:
    result = validate(sql)
    assert result.valid is False
    if reason_part is not None:
        assert reason_part in (result.reason or "")


# --- allowed queries -----------------------------------------------------


def test_allows_plain_select():
    assert_valid("SELECT * FROM students;")


def test_allows_select_without_semicolon():
    assert_valid("SELECT * FROM students")


def test_allows_with_clause():
    assert_valid("WITH recent AS (SELECT 1) SELECT * FROM recent;")


def test_allows_explain():
    assert_valid("EXPLAIN QUERY PLAN SELECT * FROM students;")


def test_allows_lowercase():
    assert_valid("select name from students where gender = 'F';")


def test_allows_multiline():
    assert_valid(
        "SELECT s.name\nFROM students s\nJOIN student_pets sp ON 1 = 1;"
    )


def test_allows_comment_containing_keyword():
    # Keywords inside comments must not trigger rejection.
    assert_valid("-- DROP TABLE students\nSELECT 1;")


def test_allows_trailing_comment():
    assert_valid("SELECT 1; -- all good")


# --- empty queries -------------------------------------------------------


def test_rejects_empty():
    assert_invalid("", "empty")


def test_rejects_whitespace_only():
    assert_invalid("   \n\t ", "empty")


# --- multiple statements -------------------------------------------------


def test_rejects_multi_statement():
    assert_invalid(
        "SELECT * FROM students; DROP TABLE students;", "multiple statements"
    )


def test_rejects_two_selects():
    assert_invalid("SELECT 1; SELECT 2", "multiple statements")


# --- destructive keywords -------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE students;",
        "DELETE FROM students;",
        "INSERT INTO students VALUES (1, 'x', 'F', 'CS');",
        "UPDATE students SET name = 'x';",
        "CREATE TABLE hacked (id INTEGER);",
        "ALTER TABLE students ADD COLUMN hack TEXT;",
        "TRUNCATE students;",
        "REPLACE INTO students VALUES (1, 'x', 'F', 'CS');",
        "ATTACH DATABASE 'x' AS y;",
        "DETACH DATABASE y;",
        "PRAGMA table_info(students);",
    ],
)
def test_rejects_destructive_keywords(sql):
    result = validate(sql)
    assert result.valid is False
    assert "keyword not allowed" in (result.reason or "")


def test_rejects_keyword_inside_string_literal():
    # Strict, token-based: the word is present even inside quotes.
    assert_invalid("SELECT 'DROP TABLE'", "keyword not allowed")


# --- start keyword -------------------------------------------------------


def test_rejects_wrong_start_keyword():
    assert_invalid("VALUES (1);", "must start with")


# --- malformed statements -------------------------------------------------


def test_rejects_unterminated_string():
    # sqlite3.complete_statement catches unterminated strings; it is
    # lenient about unbalanced parentheses, which the executor will
    # catch as a syntax error instead.
    assert_invalid("SELECT 'oops", "malformed")


# --- require_safe --------------------------------------------------------


def test_require_safe_returns_sql():
    assert require_safe("SELECT 1;") == "SELECT 1;"


def test_require_safe_raises_unsafe_query_error():
    with pytest.raises(UnsafeQueryError, match="keyword not allowed"):
        require_safe("DROP TABLE students;")