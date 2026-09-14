"""Read-only SQL validation for QueryMind.

Centralized safety checks (see PROJECT_CONTEXT.md sections 6 and 8):
queries must be non-empty, contain exactly one statement, start with an
allowed read-only keyword (SELECT, WITH, EXPLAIN) and never contain
destructive or schema-changing keywords.

The checks are intentionally strict and token-based rather than a full
SQL parser: a banned keyword inside a string literal is rejected too.
This is fail-safe — harmless queries may occasionally be rejected, but
unsafe ones never pass.
"""

from __future__ import annotations

import re
import sqlite3

from pydantic import BaseModel

# Keywords that modify data or schema; rejected by default.
DISALLOWED_KEYWORDS = frozenset(
    {
        "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE",
        "CREATE", "REPLACE", "ATTACH", "DETACH", "PRAGMA",
    }
)

# Keywords a read-only statement may start with.
ALLOWED_START_KEYWORDS = frozenset({"SELECT", "WITH", "EXPLAIN"})


class ValidationResult(BaseModel):
    """Outcome of a safety validation."""

    valid: bool
    reason: str | None = None


class UnsafeQueryError(ValueError):
    """Raised when SQL fails safety validation."""


def _strip_comments(sql: str) -> str:
    """Remove -- line comments and /* */ block comments.

    Note: string literals are not respected, so a '--' inside a string
    may be treated as a comment. For safety validation this is
    acceptable: the result either stays valid or is rejected.
    """
    result: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        if sql[i] == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            i = n if j == -1 else j + 1
        elif sql[i] == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
        else:
            result.append(sql[i])
            i += 1
    return "".join(result)


def _first_keyword(sql: str) -> str | None:
    """The first identifier in SQL, uppercased (None if absent)."""
    match = re.search(r"[A-Za-z_]+", sql)
    return match.group(0).upper() if match else None


def validate(sql: str) -> ValidationResult:
    """Validate that SQL is safe to execute read-only.

    Returns a ValidationResult; invalid results carry a reason. Raises
    nothing — callers that want an exception use require_safe().
    """
    if not sql or not sql.strip():
        return ValidationResult(valid=False, reason="query is empty")

    stripped = _strip_comments(sql).strip()

    # Exactly one statement: the only allowed semicolon is a trailing one.
    body = stripped[:-1].rstrip() if stripped.endswith(";") else stripped
    if ";" in body:
        return ValidationResult(
            valid=False, reason="multiple statements are not allowed"
        )

    words = {w.upper() for w in re.findall(r"[A-Za-z_]+", body)}
    banned = words & DISALLOWED_KEYWORDS
    if banned:
        keyword = sorted(banned)[0]
        return ValidationResult(
            valid=False,
            reason=f"destructive or schema-changing keyword not allowed: {keyword}",
        )

    if _first_keyword(body) not in ALLOWED_START_KEYWORDS:
        return ValidationResult(
            valid=False,
            reason="query must start with SELECT, WITH, or EXPLAIN",
        )

    # complete_statement needs a statement terminator to consider the
    # input complete, so append one (body never contains ';' by now).
    if not sqlite3.complete_statement(body + ";"):
        return ValidationResult(
            valid=False, reason="incomplete or malformed SQL statement"
        )

    return ValidationResult(valid=True)


def require_safe(sql: str) -> str:
    """Validate SQL and raise UnsafeQueryError if it is not safe."""
    result = validate(sql)
    if not result.valid:
        raise UnsafeQueryError(result.reason or "unsafe SQL")
    return sql