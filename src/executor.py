"""Authorize and execute bounded read-only queries on SQLite."""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .config import settings
from .sql_validator import MAX_SQL_LENGTH, UnsafeQueryError, require_safe


class ExecutionResult(BaseModel):
    """Structured outcome of executing a SQL statement."""

    success: bool
    columns: list[str] | None = None
    rows: list[list[Any]] | None = None
    error: str | None = None
    execution_time_ms: float | None = None
    truncated: bool = False


# Explicit read-only functions used for analytics and text/date filters.
_READ_FUNCTIONS = frozenset("""
    abs avg cast ceil ceiling char coalesce concat concat_ws count cume_dist
    date datetime dense_rank floor glob group_concat hex if ifnull iif
    instr julianday lag last_value lead length like likelihood likely lower
    ltrim max min nth_value ntile nullif octet_length percent_rank
    quote rank replace round row_number rtrim sign strftime string_agg substr
    substring sum time timediff total trim typeof unicode unixepoch unlikely
    unhex upper first_value
""".split())


def _install_authorizer(conn: sqlite3.Connection) -> Callable[[], bool]:
    objects = {
        name.casefold(): kind
        for database, name, kind, *_ in conn.execute("PRAGMA main.table_list")
        if database == "main"
    }

    denied = False

    def authorize(action, first, second, database, _source):
        nonlocal denied
        if action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE}:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            name = first.casefold()
            kind = objects.get(name)
            if not name.startswith(("sqlite_", "pragma_")):
                if kind == "table" and database in {"main", None}:
                    return sqlite3.SQLITE_OK
                # SQLite reports a database-less, column-less read for
                # COUNT(*) over query-local CTEs and derived tables.
                if kind is None and database is None and second == "":
                    return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and second.lower() in _READ_FUNCTIONS:
            return sqlite3.SQLITE_OK
        denied = True
        return sqlite3.SQLITE_DENY

    conn.set_authorizer(authorize)
    return lambda: denied


def _safe_database_error(exc: sqlite3.Error) -> str:
    code = getattr(exc, "sqlite_errorcode", None)
    message = str(exc)
    if code == sqlite3.SQLITE_INTERRUPT:
        return "query timed out"
    if code in {sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
        return "database unavailable"
    if code == sqlite3.SQLITE_TOOBIG:
        return "query or result exceeds SQLite size limits"
    if message.startswith(("no such table:", "no such column:", "no such function:", "ambiguous column name:")):
        return message.split(":", 1)[0]
    if "syntax error" in message or message == "incomplete input":
        return "SQL syntax error"
    return "database could not execute the query"


class SQLExecutor:
    """Executes single read-only SQL statements against a SQLite DB."""

    def __init__(
        self,
        db_path: Path | str = settings.database_path,
        max_rows: int | None = settings.max_result_rows,
        timeout_seconds: float | None = settings.query_timeout_seconds,
    ) -> None:
        if max_rows is not None and max_rows < 0:
            raise ValueError("The row limit must be nonnegative")
        if timeout_seconds is not None and (not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
            raise ValueError("The query timeout must be finite and positive")
        self.db_path = Path(db_path)
        self.max_rows = max_rows  # None disables the row cap
        self.timeout_seconds = timeout_seconds  # None disables the timeout

    def _install_timeout(self, conn: sqlite3.Connection, start: float) -> None:
        """Abort queries that run past the deadline via a progress handler."""
        if self.timeout_seconds is None:
            return
        deadline = start + self.timeout_seconds

        conn.set_progress_handler(lambda: int(time.perf_counter() >= deadline), 1000)

    def _failure(self, error: str, start: float) -> ExecutionResult:
        """Build a failure ExecutionResult with the elapsed time."""
        return ExecutionResult(
            success=False,
            error=error,
            execution_time_ms=(time.perf_counter() - start) * 1000,
        )

    def execute(self, sql: str) -> ExecutionResult:
        """Execute a read-only SQL statement and return a structured result.

        Args:
            sql: The SQL statement to execute.

        Returns:
            An ExecutionResult with columns/rows on success, or an error
            description on failure; never raises for query errors.

        Raises:
            UnsafeQueryError: If the SQL fails safety validation.
        """
        require_safe(sql)

        start = time.perf_counter()
        conn = None
        authorization_denied = None
        try:
            conn = sqlite3.connect(
                f"{self.db_path.resolve().as_uri()}?mode=ro",
                uri=True,
                timeout=min(5.0, self.timeout_seconds) if self.timeout_seconds is not None else 5.0,
            )
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_LENGTH)
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 256 * 1024)
            conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            authorization_denied = _install_authorizer(conn)
            self._install_timeout(conn, start)
            cursor = conn.execute(sql)
            columns = (
                [description[0] for description in cursor.description]
                if cursor.description
                else []
            )
            if self.max_rows is None:
                fetched = cursor.fetchall()
                truncated = False
            else:
                fetched = cursor.fetchmany(self.max_rows + 1)
                truncated = len(fetched) > self.max_rows
                if truncated:
                    fetched = fetched[: self.max_rows]
            return ExecutionResult(
                success=True,
                columns=columns,
                rows=[list(row) for row in fetched],
                execution_time_ms=(time.perf_counter() - start) * 1000,
                truncated=truncated,
            )
        except sqlite3.Error as exc:
            if authorization_denied is not None and authorization_denied():
                raise UnsafeQueryError("SQL access is not authorized") from None
            return self._failure(_safe_database_error(exc), start)
        finally:
            if conn is not None:
                conn.close()


def main() -> None:
    """Run a sample query and print the structured result."""
    executor = SQLExecutor()
    sql = (
        "SELECT Track.Name, Genre.Name AS Genre FROM Track "
        "JOIN Genre USING (GenreId) ORDER BY Track.TrackId LIMIT 5"
    )
    print(executor.execute(sql).model_dump())


if __name__ == "__main__":
    main()
