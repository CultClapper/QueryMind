"""Batch 09G paired live regression against independent Chinook references."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from research.benchmark import FIXTURE_SHA, PacedClient, rows_match
from src.config import CHINOOK_PATH, PROJECT_ROOT
from src.embeddings import MiniLMEmbedder
from src.executor import SQLExecutor
from src.llm_client import create_client
from src.pipeline import QueryMindPipeline
from src.schema import extract_schema
from src.sql_validator import UnsafeQueryError, sql_tokens

TRACKS = (
    "SELECT t.Name FROM Track t WHERE EXISTS (SELECT 1 FROM Album a "
    "JOIN Artist ar ON ar.ArtistId=a.ArtistId WHERE a.AlbumId=t.AlbumId AND ar.Name=?)"
)
ARTIST_TRACKS = (
    " FROM Track t JOIN Album a ON t.AlbumId=a.AlbumId "
    "JOIN Artist ar ON a.ArtistId=ar.ArtistId WHERE ar.Name=?"
)
# q11 includes only names and the requested country in the in-memory reference.
CASES = (
    ("List me the songs of AC/DC.", TRACKS, ("AC/DC",), 18),
    ("List songs by Metallica.", TRACKS, ("Metallica",), 112),
    ("List songs by Iron Maiden.", TRACKS, ("Iron Maiden",), 213),
    ("List songs by Prince.", TRACKS, ("Prince",), 0),
    ("List songs by ACDC.", TRACKS, ("AC/DC",), 18),
    ("List songs titled Iron Maiden.", "SELECT Name FROM Track WHERE Name=?", ("Iron Maiden",), 5),
    ("List all albums by AC/DC.", "SELECT Title FROM Album WHERE ArtistId IN "
     "(SELECT ArtistId FROM Artist WHERE Name=?)", ("AC/DC",), 2),
    ("How many songs does Metallica have?", "SELECT count(*)" + ARTIST_TRACKS, ("Metallica",), 1),
    ("What is AC/DC's longest song?", "SELECT t.Name, t.Milliseconds" + ARTIST_TRACKS
     + " ORDER BY t.Milliseconds DESC LIMIT 2", ("AC/DC",), 1),
    ("Which AC/DC song generated the most revenue?", "SELECT t.Name, ROUND(totals.revenue, 2)" + ARTIST_TRACKS
     .replace(" WHERE ar.Name=?", " JOIN (SELECT TrackId, SUM(UnitPrice * Quantity) AS revenue "
              "FROM InvoiceLine GROUP BY TrackId) totals ON totals.TrackId=t.TrackId WHERE ar.Name=?")
     + " ORDER BY ROUND(totals.revenue, 2) DESC", ("AC/DC",), 1),
    ("List customers from Germany.", "SELECT FirstName, LastName, Country FROM Customer WHERE Country=?",
     ("Germany",), 4),
    ("Which three genres have the most tracks?", "SELECT g.Name, COUNT(t.TrackId) FROM Genre g "
     "LEFT JOIN Track t ON g.GenreId=t.GenreId GROUP BY g.GenreId ORDER BY COUNT(t.TrackId) DESC LIMIT 4", (), 3),
)
ROW_CAP = 500
PACE_SECONDS = 8
MAX_CORRECTIONS = 2
_STOP_ERRORS = {"provider_authentication", "provider_quota", "provider_configuration", "provider_request"}
_PUBLIC_LITERALS = " ".join(q.casefold() for q, *_ in CASES)
_SQL_TEXT = re.compile(r"""--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'|"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\]""", re.DOTALL)


def references(db):
    """Build row oracles and verify the pinned fixture before any HTTP call."""
    with db.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != FIXTURE_SHA:
            raise ValueError("Unexpected Chinook fixture digest")
    expected = []
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
        for index, (_, sql, params, count) in enumerate(CASES, 1):
            rows = conn.execute(sql, params).fetchall()
            if index == 10:
                assert rows and rows[0][1] > 0
                expected.append([row for row in rows if row[1] == rows[0][1]])
                continue
            if index in (9, 12):
                # No ties around the requested rank or cutoff on this fixture.
                assert len(rows) == count + 1 and all(a[1] > b[1] for a, b in zip(rows, rows[1:]))
                rows = rows[:count]
            assert len(rows) == count, (index, len(rows), count)
            expected.append(rows)
        assert expected[7] == [(112,)]
    return expected


def make_witness(directory):
    """Supply a local positive control for the otherwise empty Prince result."""
    path = directory / "witness.sqlite"
    shutil.copyfile(CHINOOK_PATH, path)
    with closing(sqlite3.connect(path)) as conn, conn:
        artist = conn.execute("INSERT INTO Artist (Name) VALUES (?)", ("Prince",)).lastrowid
        album = conn.execute("INSERT INTO Album (Title, ArtistId) VALUES (?, ?)", ("Regression album", artist)).lastrowid
        conn.execute("INSERT INTO Track (Name, AlbumId, MediaTypeId, Milliseconds, UnitPrice) "
                     "VALUES (?, ?, 1, 200000, 0.99)", ("Regression track", album))
        rows = conn.execute(TRACKS, ("Prince",)).fetchall()
        assert rows == [("Regression track",)]
    return SQLExecutor(path, max_rows=ROW_CAP, timeout_seconds=10), rows


def matches(index, actual, expected):
    if actual is None:
        return False
    if index == 11:
        # Verify identities, optionally accompanied by their requested country.
        candidates = [
            expected,
            [(first, last) for first, last, _ in expected],
            [(f"{first} {last}",) for first, last, _ in expected],
            [(f"{first} {last}", country) for first, last, country in expected],
        ]
    elif index in (9, 10, 12):
        candidates = [expected, [(name,) for name, _ in expected]]
        if index == 10:
            # This singular question can return one winner or all tied winners.
            if len(actual) == 1:
                candidates = [[row] for row in expected] + [[(name,)] for name, _ in expected]
            else:
                return any(
                    rows_match(sorted(actual, key=lambda row: str(row[0])), sorted(candidate), True, 0.005)
                    for candidate in candidates if all(row for row in actual)
                )
    else:
        candidates = [expected]
    return any(rows_match(actual, candidate, index in (9, 10, 12), 0.005 if index == 10 else 0)
               for candidate in candidates)


def safe_sql(sql, secrets, schema):
    """Keep SQL shape, suppress comments and non-question literals in the trace."""
    if sql is None:
        return None
    if next(sql_tokens(sql), "").upper() not in {"SELECT", "WITH", "EXPLAIN"}:
        return "[non-query response withheld]"
    identifiers = {identifier.casefold() for name, table in schema.tables.items()
                   for identifier in (name, *(column.name for column in table.columns))}
    def clean(match):
        text = match[0]
        if text.startswith(("--", "/*")):
            return " "
        value = text[1:-1].replace(text[0] * 2, text[0]).casefold()
        if text[0] != "'" and (
            value in identifiers or re.search(r"\bAS\s*$", sql[:match.start()], re.IGNORECASE)
            or sql[match.end():].lstrip().startswith(".")
        ):
            return text
        if not value or value in _PUBLIC_LITERALS or not any(c.isalnum() for c in value):
            return text
        return "'[redacted]'"
    for secret in secrets:
        sql = sql.replace(secret, "[redacted]")
    return _SQL_TEXT.sub(clean, sql)


class RecordingExecutor(SQLExecutor):
    def execute(self, sql):
        try:
            result = super().execute(sql)
        except UnsafeQueryError:
            self.statements.append((sql, None))
            raise
        self.statements.append((sql, result))
        return result


def grade(index, statement, expected, witness):
    if not statement:
        return None
    sql, execution = statement
    if execution is None or not execution.success or execution.truncated:
        return False
    if not matches(index, execution.rows, expected):
        return False
    if index != 4:
        return True
    executor, positive = witness
    result = executor.execute(sql)
    return result.success and not result.truncated and matches(index, result.rows, positive)


def evaluate(index, question, expected, witness, pipeline, executor, client, secrets, schema):
    executor.statements = []
    started, waited = perf_counter(), client.wait_seconds
    result = pipeline.run(question)
    total = perf_counter() - started
    pace = client.wait_seconds - waited
    first = executor.statements[0] if executor.statements else None
    final = executor.statements[-1] if result.success else None
    first_correct = grade(index, first, expected, witness)
    final_correct = grade(index, final, expected, witness) if final else False
    usage = result.model_usage
    provider_errors = [call.error_code for call in usage.provider_calls if call.error_code]
    failure = (
        "provider_" + provider_errors[-1] if provider_errors else
        "clarification" if result.clarification else
        "unresolved_semantic" if result.review and result.review.status == "unresolved" else
        "read_only_rejected" if executor.statements and executor.statements[-1][1] is None else
        "execution_failed" if executor.statements and not result.success else
        "no_usable_sql" if not result.success else
        "truncated" if result.truncated else
        "wrong_rows" if not final_correct else None
    )
    return dict(
        kind="outcome", id=f"Q{index:02}", question=question, provider=client.provider,
        initial_sql=safe_sql(first[0], secrets, schema) if first else None,
        final_sql=safe_sql(result.sql, secrets, schema),
        candidate_sql=[safe_sql(sql, secrets, schema) for sql, _ in executor.statements],
        expected_rows=len(expected), returned_rows=len(result.rows) if result.rows is not None else None,
        first_executed=bool(first and first[1] and first[1].success),
        first_correct=first_correct, final_executed=bool(result.success),
        final_correct=final_correct if not provider_errors else None, failure=failure,
        review=result.review.model_dump() if result.review else None,
        correction_attempts=len(result.review.corrections) if result.review else max(result.attempts - 1, 0),
        latency_ms=round(total * 1000, 2), unpaced_ms=round((total - pace) * 1000, 2),
        usage=usage.model_dump(),
    )


def run(output, selected, previous=(), *, plan=None):
    if plan is None:
        expected = references(CHINOOK_PATH)
        plan = [(index, question, rows)
                for index, ((question, *_), rows) in enumerate(zip(CASES, expected, strict=True), 1)]
    providers = [create_client(mode=name) for name in selected]
    if any(not provider.api_key for provider in providers):
        raise SystemExit("A selected free-tier provider has no configured credential.")
    models = {provider.provider: provider.model for provider in providers}
    if previous and (previous[0]["models"] != models or previous[0]["fixture_sha256"] != FIXTURE_SHA):
        raise SystemExit("Trace configuration does not match the current providers or fixture.")
    completed = {(record["provider"], record["id"]) for record in previous if record["kind"] == "outcome"}
    secrets = tuple(provider.api_key for provider in providers)
    schema = extract_schema(CHINOOK_PATH)
    embedder = MiniLMEmbedder(PROJECT_ROOT / ".cache/querymind-minilm")
    executor = RecordingExecutor(CHINOOK_PATH, max_rows=ROW_CAP, timeout_seconds=10)
    def write(record):
        output.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        output.flush()
    with TemporaryDirectory() as temporary:
        witness = make_witness(Path(temporary))
        if previous:
            write(dict(kind="resume", started=datetime.now(timezone.utc).isoformat(),
                       previous_reason=previous[-1].get("reason")))
            sleep(PACE_SECONDS)
        else:
            write(dict(kind="settings", started=datetime.now(timezone.utc).isoformat(),
                       models=models,
                       fixture_sha256=FIXTURE_SHA, row_cap=ROW_CAP, pacing_seconds=PACE_SECONDS,
                       max_corrections=MAX_CORRECTIONS, retrieval="hybrid", timeout_seconds=10,
                       provider_timeout_seconds=providers[0].timeout, provider_retries=0,
                       temperature=0, explanations=False))
        for provider in providers:
            provider.retries = 0
            client = PacedClient(provider, PACE_SECONDS)
            pipeline = QueryMindPipeline(
                client=client, schema=schema, executor=executor, embedder=embedder,
                max_refinement_attempts=MAX_CORRECTIONS, enable_explanation=False,
            )
            pipeline.retriever.retrieve("List all songs.")
            for index, question, rows in plan:
                if (provider.provider, f"Q{index:02}") in completed:
                    continue
                record = evaluate(index, question, rows, witness, pipeline, executor, client, secrets, schema)
                write(record)
                print(provider.provider, record["id"], record["failure"] or "correct", flush=True)
                if record["failure"] in _STOP_ERRORS:
                    write(dict(kind="stop", provider=provider.provider, id=record["id"], reason=record["failure"]))
                    return
        write(dict(kind="complete"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-free-tier", action="store_true", help="Use the already verified free-tier accounts")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true", help="Attempt only questions missing from an interrupted trace")
    args = parser.parse_args()
    if not args.live_free_tier:
        expected = references(CHINOOK_PATH)
        with TemporaryDirectory() as temporary:
            make_witness(Path(temporary))
        print("Verified reference row counts:", [len(rows) for rows in expected])
        return
    if args.output is None:
        parser.error("--output is required for a live run")
    previous = []
    if args.resume:
        previous = [json.loads(line) for line in args.output.read_text().splitlines()]
        if not previous or previous[0]["kind"] != "settings":
            parser.error("resume requires an existing Batch 09G trace")
        if previous[-1]["kind"] == "complete" or previous[-1].get("reason") in _STOP_ERRORS:
            parser.error("the existing trace is complete or has a blocking provider error")
    with args.output.open("a" if args.resume else "x", encoding="utf-8") as output:
        run(output, ("groq", "gemini"), previous)


if __name__ == "__main__":
    main()
