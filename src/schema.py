"""SQLite schema extraction.

Converts SQLite database metadata into a semantic-enhanced schema:
tables, columns, data types, primary keys, foreign keys and
representative sample values.

The database is always opened in read-only mode, so extraction can
never modify it.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .config import CHINOOK_PATH, PROJECT_ROOT, settings


class ColumnInfo(BaseModel):
    """A single column of a table."""

    name: str
    type: str
    primary_key: bool = False
    synonyms: list[str] = []


class ForeignKey(BaseModel):
    """A foreign key from this table to another table."""

    table: str  # referenced table
    column: str  # referenced column
    from_column: str  # column in this table


class ValueMatch(BaseModel):
    """Internal evidence tying a question span to a stored text value."""

    mention: str
    kind: Literal["exact", "case-insensitive", "punctuation-normalized"]
    value: str | None
    ambiguous: bool = False


class TableSchema(BaseModel):
    """Semantic-enhanced description of one table."""

    columns: list[ColumnInfo]
    description: str = ""
    synonyms: list[str] = []
    foreign_keys: list[ForeignKey] = []
    sample_values: dict[str, list] = {}
    value_matches: dict[str, list[ValueMatch]] = Field(default_factory=dict, exclude=True)


class DatabaseSchema(BaseModel):
    """Semantic-enhanced description of a whole database."""

    tables: dict[str, TableSchema]


def _quote_identifier(name: str) -> str:
    """Quote an SQL identifier for safe interpolation in PRAGMA queries."""
    return '"' + name.replace('"', '""') + '"'


def _table_names(conn: sqlite3.Connection) -> list[str]:
    """Return user table names, excluding SQLite internal tables."""
    rows = conn.execute("PRAGMA table_list").fetchall()
    return [
        row[1] for row in rows if row[2] == "table" and not row[1].startswith("sqlite_")
    ]


def _columns(conn: sqlite3.Connection, table: str) -> list[ColumnInfo]:
    """Return the columns of a table with type and primary-key info."""
    rows = conn.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
    return [
        ColumnInfo(name=row[1], type=row[2], primary_key=row[5] > 0) for row in rows
    ]


def _primary_key_column(conn: sqlite3.Connection, table: str) -> str | None:
    """Return the single-column primary key of a table, if it has one."""
    pks = [
        row[1]
        for row in conn.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
        if row[5] > 0
    ]
    return pks[0] if len(pks) == 1 else None


def _foreign_keys(conn: sqlite3.Connection, table: str) -> list[ForeignKey]:
    """Return the foreign keys declared on a table."""
    foreign_keys: list[ForeignKey] = []
    rows = conn.execute(f"PRAGMA foreign_key_list({_quote_identifier(table)})").fetchall()
    for row in rows:
        # row: (id, seq, table, from, to, on_update, on_delete, match)
        referenced_table = row[2]
        from_column = row[3]
        to_column = row[4]
        if to_column is None:
            # SQLite infers the referenced table's primary key.
            to_column = _primary_key_column(conn, referenced_table)
        if to_column is None:
            continue
        foreign_keys.append(
            ForeignKey(table=referenced_table, column=to_column, from_column=from_column)
        )
    return foreign_keys


def _sample_values(
    conn: sqlite3.Connection,
    table: str,
    columns: list[str],
    max_values: int,
    distinct_threshold: int,
) -> dict[str, list]:
    """Extract representative distinct values per column.

    Values are ordered by frequency (most common first), capped at
    ``max_values`` per column. Columns with more than
    ``distinct_threshold`` distinct values are skipped entirely so the
    schema context stays small.
    """
    sample_values: dict[str, list] = {}
    quoted_table = _quote_identifier(table)
    for column in columns:
        quoted = _quote_identifier(column)
        distinct_count = conn.execute(
            f"SELECT COUNT(DISTINCT {quoted}) FROM {quoted_table}"
            f" WHERE {quoted} IS NOT NULL"
        ).fetchone()[0]
        if distinct_count > distinct_threshold:
            continue
        rows = conn.execute(
            f"SELECT {quoted} AS value, COUNT(*) AS frequency FROM {quoted_table}"
            f" WHERE {quoted} IS NOT NULL GROUP BY {quoted}"
            f" ORDER BY frequency DESC, value ASC LIMIT ?",
            (max_values,),
        ).fetchall()
        if rows:
            sample_values[column] = [row[0] for row in rows]
    return sample_values


def extract_schema(
    db_path: str | Path,
    max_sample_values: int | None = None,
    max_distinct_threshold: int | None = None,
) -> DatabaseSchema:
    """Extract a semantic-enhanced schema from a SQLite database.

    Args:
        db_path: Path to the SQLite database file.
        max_sample_values: Cap on distinct values kept per column
            (defaults to the configured setting).
        max_distinct_threshold: Columns with more distinct values than
            this are skipped (defaults to the configured setting).

    Raises:
        FileNotFoundError: If the database file does not exist.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError("Configured database was not found")

    if max_sample_values is None:
        max_sample_values = settings.max_sample_values
    if max_distinct_threshold is None:
        max_distinct_threshold = settings.max_distinct_threshold

    # mode=ro guarantees the extraction can never modify the database.
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        metadata = (
            json.loads((PROJECT_ROOT / "data" / "chinook_schema.json").read_text(encoding="utf-8"))
            if db_path.resolve() == CHINOOK_PATH else {}
        )
        tables: dict[str, TableSchema] = {}
        for name in _table_names(conn):
            notes = metadata.get(name, {})
            column_notes = notes.get("columns", {})
            columns = [
                column.model_copy(update=column_notes.get(column.name, {}))
                for column in _columns(conn, name)
            ]
            tables[name] = TableSchema(
                columns=columns,
                description=notes.get("description", ""),
                synonyms=notes.get("synonyms", []),
                foreign_keys=_foreign_keys(conn, name),
                sample_values=_sample_values(
                    conn,
                    name,
                    [column.name for column in columns],
                    max_sample_values,
                    max_distinct_threshold,
                ),
            )
        return DatabaseSchema(tables=tables)
    finally:
        conn.close()


def format_schema(schema: DatabaseSchema) -> str:
    """Render a human-readable, LLM-friendly semantic schema.

    Example::

        Table: Track
        - TrackId INTEGER PRIMARY KEY
        - Name TEXT
        - GenreId INTEGER

        Relationships:
        Track.GenreId -> Genre.GenreId
    """
    lines: list[str] = []
    for table_name, table in schema.tables.items():
        lines.append(f"Table: {table_name}")
        if table.description:
            lines.append(table.description)
        for column in table.columns:
            line = f"- {column.name} {column.type}"
            if column.primary_key:
                line += " PRIMARY KEY"
            lines.append(line)
            values = table.sample_values.get(column.name)
            if values:
                lines.append(f"  values: {', '.join(str(v) for v in values)}")
            for match in table.value_matches.get(column.name, []):
                mention = json.dumps(match.mention, ensure_ascii=False)
                stored = (
                    f": {json.dumps(match.value, ensure_ascii=False)}"
                    if match.value is not None and match.value != match.mention else ""
                )
                lines.append(f"  question match {mention} ({match.kind}){stored}")
        lines.append("")

    lines.append("Relationships:")
    for table_name, table in schema.tables.items():
        for fk in table.foreign_keys:
            lines.append(f"{table_name}.{fk.from_column} -> {fk.table}.{fk.column}")
    return "\n".join(lines).strip() + "\n"


def main() -> None:
    """Print the semantic schema of the configured database."""
    schema = extract_schema(settings.database_path)
    print(format_schema(schema))


if __name__ == "__main__":
    main()
