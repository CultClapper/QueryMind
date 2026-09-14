"""SQL execution for QueryMind.

Executes validated, read-only SQL against a SQLite database and returns
a structured result (see PROJECT_CONTEXT.md section 9). The connection
is opened read-only (mode=ro) and with query_only=ON as defense in
depth, so even a statement that slipped past validation cannot modify
the database.

Safety validation always runs first: sql_validator.require_safe raises
UnsafeQueryError for destructive or malformed SQL. Query errors are
never silently suppressed — they are captured in ExecutionResult.error.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .config import settings
from .sql_validator import require_safe


class ExecutionResult(BaseModel):
    """Structured outcome of executing a SQL statement."""

    success: bool
    columns: list[str] | None = None
    rows: list[list[Any]] | None = None
    error: str | None = None
    execution_time_ms: float | None = None
    truncated: bool = False


class QueryTimeoutError(TimeoutError):
    """Raised internally when a query exceeds the execution timeout."""


class SQLExecutor:
    """Executes single read-only SQL statements against a SQLite DB."""

    def __init__(
        self,
        db_path: Path | str = settings.database_path,
        max_rows: int | None = settings.max_result_rows,
        timeout_seconds: float | None = settings.query_timeout_seconds,
    ) -> None:
        self.db_path = Path(db_path)
        self.max_rows = max_rows  # None disables the row cap
        self.timeout_seconds = timeout_seconds  # None disables the timeout

    def _install_timeout(self, conn: sqlite3.Connection, start: float) -> None:
        """Abort queries that run past the deadline via a progress handler."""
        if self.timeout_seconds is None:
            return
        deadline = start + self.timeout_seconds

        def _progress() -> None:
            if time.perf_counter() > deadline:
                raise QueryTimeoutError(
                    f"query timed out after {self.timeout_seconds:.3f}s"
                )

        conn.set_progress_handler(_progress, 1000)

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
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            conn.execute("PRAGMA query_only = ON")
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
        except QueryTimeoutError as exc:
            return self._failure(str(exc), start)
        except sqlite3.OperationalError as exc:
            # CPython wraps the progress handler's exception into
            # OperationalError("interrupted"); the only interruption
            # source here is the timeout handler.
            if str(exc) == "interrupted" and self.timeout_seconds is not None:
                return self._failure(
                    f"query timed out after {self.timeout_seconds:.3f}s", start
                )
            return self._failure(str(exc), start)
        except sqlite3.Error as exc:
            return self._failure(str(exc), start)
        finally:
            if conn is not None:
                conn.close()


def main() -> None:
    """Run a sample query and print the structured result."""
    executor = SQLExecutor()
    sql = (
        "SELECT s.name, p.pet_name, p.pet_type FROM students s "
        "JOIN student_pets sp ON s.student_id = sp.student_id "
        "JOIN pets p ON sp.pet_id = p.pet_id ORDER BY s.name"
    )
    print(executor.execute(sql).model_dump())


if __name__ == "__main__":
    main()