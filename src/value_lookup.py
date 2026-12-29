"""Find bounded, question-specific text values in ordinary SQLite tables."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from heapq import nsmallest
from itertools import islice
from pathlib import Path
from time import monotonic

from .schema import DatabaseSchema, ValueMatch, _quote_identifier, _table_names

_MAX_WORDS = 48
_MAX_SPAN_WORDS = 6
_MAX_VALUE_LENGTH = 96
_MAX_COLUMNS = 32
_MAX_PER_COLUMN = 3
_MAX_MATCHES = 12
_PROGRESS_INTERVAL = 1000
_MAX_STEPS = 250_000
_MAX_COLUMN_STEPS = 80_000
_TIMEOUT_SECONDS = 0.05
_WORD = re.compile(r"[^\W_]+")
_QUOTED = re.compile(r'''"([^"\n]+)"|“([^”\n]+)”|(?<!\w)'([^'\n]+)'(?!\w)''')
_WHITESPACE = re.compile(r"\s")
_SEPARATORS = re.compile(r"[\s./_'’‐‑‒–—-]+")
_SPAN_BOUNDARY = re.compile(r'[,;!?“”"\n]|\.\s')
_QUERY_WORDS = frozenset(
    "average count total sum minimum maximum number calculate compare sort order group distinct".split()
)
_LABEL_SUFFIXES = re.compile(r"(?:name|title|label|code)$", re.IGNORECASE)


def _key(value: str) -> str:
    """Fold case and common separators, preserving word order and accents."""
    return _SEPARATORS.sub(" ", value.casefold()).strip() if len(value) <= _MAX_VALUE_LENGTH else ""


def _short_compound(key: str) -> str:
    """Compact short code-like groups without joining ordinary long words."""
    if len(key) <= 11 and " " in key:
        parts = key.split(" ")
        if all(len(part) <= 3 and part.isalnum() for part in parts):
            compact = "".join(parts)
            if 4 <= len(compact) <= 8:
                return compact
    return ""


def _stored_key(value: str) -> str:
    key = _key(value)
    if len(key) <= 11 and " " in key and not _WHITESPACE.search(value):
        return _short_compound(key) or key
    return key


def normalization_values(schema: DatabaseSchema) -> dict[str, set[str]]:
    """Group observed spellings for mentions with a normalized match."""
    values: dict[str, set[str]] = defaultdict(set)
    normalized = set()
    for table in schema.tables.values():
        for matches in table.value_matches.values():
            for match in matches:
                key = match.mention.casefold()
                if match.kind == "punctuation-normalized":
                    normalized.add(key)
                if match.value is not None:
                    values[key].add(match.value)
    return {key: values[key] for key in normalized if values[key]}


def normalization_key(text: str) -> str:
    """Compare question and SQL spellings using the same short-code rule."""
    key = _key(text)
    return _short_compound(key) or key


def _mentions(
    question: str, *, schema_signal: bool, excluded: set[str] | frozenset[str]
) -> dict[str, list[str]]:
    mentions: dict[str, list[str]] = defaultdict(list)

    def add(text: str) -> None:
        if len(text) <= _MAX_VALUE_LENGTH and (key := _key(text)):
            if text not in mentions[key]:
                mentions[key].append(text)
            if (compact := _short_compound(key)) and text not in mentions[compact]:
                mentions[compact].append(text)

    for quote in islice(_QUOTED.finditer(question), _MAX_WORDS):
        add(next(text.strip() for text in quote.groups() if text is not None))
    if schema_signal:
        words = list(islice(_WORD.finditer(question), _MAX_WORDS))
        for i, start in enumerate(words):
            meaningful = False
            for j in range(i, min(i + _MAX_SPAN_WORDS, len(words))):
                end = words[j]
                token = end.group().casefold()
                meaningful |= not (token.isdigit() or token in excluded or token in _QUERY_WORDS)
                if i != j and _SPAN_BOUNDARY.search(question[words[j - 1].end():end.start()]):
                    break
                if meaningful and (i != j or len(token) >= 3):
                    add(question[start.start():end.end()])
    return mentions


def lookup_values(
    db_path: Path,
    schema: DatabaseSchema,
    question: str,
    keyword_scores: dict[str, float],
    *,
    schema_signal: bool,
    excluded: set[str] | frozenset[str],
    related: dict[str, int] | None = None,
) -> dict[str, dict[str, list[ValueMatch]]]:
    """Return partial evidence under fixed work and output budgets."""
    mentions = _mentions(question, schema_signal=schema_signal, excluded=excluded)
    if not mentions:
        return {}

    related = related or {}

    def priority(item: tuple[str, str]) -> tuple:
        table, column = item
        label = bool(_LABEL_SUFFIXES.search(column))
        return (-related.get(table, 0) if label else 0,
                table not in keyword_scores, not label, -keyword_scores.get(table, 0), item)

    columns = nsmallest(
        _MAX_COLUMNS,
        (
            (name, column.name)
            for name, table in schema.tables.items()
            for column in table.columns
            if any(term in column.type.upper() for term in ("CHAR", "CLOB", "TEXT"))
        ),
        key=priority,
    )
    if not columns:
        return {}

    exact = tuple(dict.fromkeys(text for choices in mentions.values() for text in choices))
    folded = tuple(dict.fromkeys(text.casefold() for text in exact))
    keys = tuple(mentions)
    key_parameters, exact_parameters, folded_parameters = (
        ", ".join("?" for _ in group) for group in (keys, exact, folded)
    )
    deadline = monotonic() + _TIMEOUT_SECONDS
    steps = column_steps = 0

    def over_budget() -> bool:
        return steps >= _MAX_STEPS or monotonic() >= deadline

    def progress() -> int:
        nonlocal steps, column_steps
        steps += _PROGRESS_INTERVAL
        column_steps += _PROGRESS_INTERVAL
        return int(over_budget() or column_steps >= _MAX_COLUMN_STEPS)

    matches: dict[str, dict[str, list[ValueMatch]]] = {}
    count = 0
    try:
        with closing(sqlite3.connect(
            f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=0,
        )) as conn:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            conn.create_function("qm_value_key", 1, _stored_key, deterministic=True)
            conn.create_function("qm_casefold", 1, str.casefold, deterministic=True)
            conn.set_progress_handler(progress, _PROGRESS_INTERVAL)
            ordinary_tables = set(_table_names(conn))
            for table, column in columns:
                if over_budget() or count >= _MAX_MATCHES:
                    break
                if table not in ordinary_tables:
                    continue
                column_steps = 0
                identifier = f"source.{_quote_identifier(column)}"
                try:
                    rows = conn.execute(
                        f"SELECT DISTINCT {identifier} COLLATE BINARY AS value"
                        f" FROM main.{_quote_identifier(table)} AS source"
                        f" WHERE typeof({identifier}) = 'text' AND length(CAST({identifier} AS BLOB)) <= ?"
                        f" AND qm_value_key({identifier}) IN ({key_parameters})"
                        f" ORDER BY CASE WHEN {identifier} COLLATE BINARY IN ({exact_parameters}) THEN 0"
                        f" WHEN qm_casefold({identifier}) IN ({folded_parameters}) THEN 1 ELSE 2 END, value"
                        " LIMIT ?",
                        (
                            4 * _MAX_VALUE_LENGTH, *keys, *exact, *folded,
                            min(_MAX_PER_COLUMN, _MAX_MATCHES - count),
                        ),
                    ).fetchall()
                except sqlite3.OperationalError:
                    # An interrupted or changed column supplies no evidence.
                    continue
                for (value,) in rows:
                    candidates = mentions[_stored_key(value)]
                    kind = "punctuation-normalized"
                    mention = candidates[0]
                    for candidate in candidates:
                        if value == candidate:
                            kind, mention = "exact", candidate
                            break
                        if value.casefold() == candidate.casefold():
                            kind, mention = "case-insensitive", candidate
                    matches.setdefault(table, {}).setdefault(column, []).append(
                        ValueMatch(value=value, mention=mention, kind=kind)
                    )
                    count += 1
    except sqlite3.Error:
        # Optional evidence must not block schema retrieval or disclose a storage error.
        pass
    return matches
