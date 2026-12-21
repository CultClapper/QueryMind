"""Bounded storage for successful local workbench responses."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

MAX_ENTRIES = 50
MAX_ENTRY_BYTES = 2 * 1024 * 1024
MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
MAX_DATABASE_BYTES = 32 * 1024 * 1024


class QueryHistory:
    def __init__(self, path: Path, query_database: Path) -> None:
        self.path = path
        self.query_database = query_database

    @contextmanager
    def _connect(self):
        path = self.path.resolve()
        if path == self.query_database.resolve() or (
            path.exists() and path.samefile(self.query_database)
        ):
            raise ValueError("History requires a separate database")
        try:
            path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass

        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.row_factory = sqlite3.Row
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(f"PRAGMA max_page_count = {MAX_DATABASE_BYTES // page_size}")
            db.execute("PRAGMA secure_delete = ON")
            db.execute("""
                CREATE TABLE IF NOT EXISTS query_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    question TEXT NOT NULL,
                    choice TEXT,
                    payload BLOB NOT NULL
                )
            """)
            yield db

    def save(self, question: str, choice: str | None, payload: bytes) -> int | None:
        if len(payload) > MAX_ENTRY_BYTES:
            return None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "INSERT INTO query_history (created_at, question, choice, payload) VALUES (?, ?, ?, ?)",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"), question, choice, payload),
            )
            db.execute("""
                DELETE FROM query_history WHERE id IN (
                    SELECT id FROM (
                        SELECT id,
                            row_number() OVER newest AS position,
                            sum(length(payload)) OVER newest AS retained_bytes
                        FROM query_history
                        WINDOW newest AS (ORDER BY id DESC)
                    ) WHERE position > ? OR retained_bytes > ?
                )
            """, (MAX_ENTRIES, MAX_PAYLOAD_BYTES))
            return cursor.lastrowid

    def list(self) -> list[dict]:
        with self._connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT id, created_at, substr(question, 1, 73) AS question
                FROM query_history ORDER BY id DESC
            """)]

    def get(self, entry_id: int) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT choice, payload FROM query_history WHERE id = ?", (entry_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def delete(self, entry_id: int) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM query_history WHERE id = ?", (entry_id,))

    def clear(self) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM query_history")
