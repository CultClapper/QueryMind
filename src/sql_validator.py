"""Lexical checks for one SQLite read query before engine authorization."""

from __future__ import annotations

import re
from collections.abc import Iterator

from pydantic import BaseModel

MAX_SQL_LENGTH = 64 * 1024
_TOKENS = re.compile(
    r"""--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:[^']|'')*'|"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\]|"""
    r"[A-Za-z_][A-Za-z_0-9]*|[^\t\n\r\f ]",
    re.DOTALL,
)
_WRITE_KEYWORDS = frozenset(
    "INSERT UPDATE DELETE DROP ALTER TRUNCATE CREATE REPLACE ATTACH DETACH PRAGMA".split()
)


class ValidationResult(BaseModel):
    """Outcome of the lexical safety check."""

    valid: bool
    reason: str | None = None


class UnsafeQueryError(ValueError):
    """Raised when a statement violates the read-only query policy."""


def sql_tokens(sql: str) -> Iterator[str]:
    """Yield SQLite-shaped tokens without whitespace or comments."""
    for match in _TOKENS.finditer(sql):
        token = match[0]
        if not token.startswith(("--", "/*")):
            yield token


def validate(sql: str) -> ValidationResult:
    """Check statement boundaries and the top-level verb.

    SQLite parses the original SQL and enforces authorization in the executor.
    """
    if not sql or not sql.strip():
        return ValidationResult(valid=False, reason="query is empty")
    if len(sql) > MAX_SQL_LENGTH or "\0" in sql:
        return ValidationResult(valid=False, reason="query exceeds SQL limits or contains invalid text")

    tokens = []
    ended = False
    for token in sql_tokens(sql):
        if ended:
            return ValidationResult(valid=False, reason="multiple statements are not allowed")
        if token in {"'", '"', "`", "["}:
            return ValidationResult(valid=False, reason="incomplete or malformed SQL statement")
        if token == ";":
            ended = True
        else:
            tokens.append(token.upper())

    if not tokens:
        return ValidationResult(valid=False, reason="query is empty")

    if tokens[0] == "EXPLAIN":
        tokens = tokens[3:] if tokens[1:3] == ["QUERY", "PLAN"] else tokens[1:]
    verb = tokens[0] if tokens else ""
    if verb == "WITH":
        depth = 0
        verb = ""
        previous = ""
        for token in tokens[1:]:
            if token == "(":
                depth += 1
            elif token == ")":
                depth -= 1
            elif depth == 0 and previous == ")" and (token == "SELECT" or token in _WRITE_KEYWORDS):
                verb = token
                break
            previous = token

    if verb in _WRITE_KEYWORDS:
        return ValidationResult(valid=False, reason=f"SQL keyword not allowed: {verb}")
    if verb != "SELECT":
        return ValidationResult(valid=False, reason="query must start with SELECT, WITH, or EXPLAIN for a read query")
    return ValidationResult(valid=True)


def require_safe(sql: str) -> str:
    """Reject SQL outside the supported read statement shape."""
    result = validate(sql)
    if not result.valid:
        raise UnsafeQueryError(result.reason or "unsafe SQL")
    return sql
