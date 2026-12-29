"""Replays captured SQL rather than making new provider calls."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import pytest

from research.regression_09g import CASES
from src import value_lookup
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.retrieval import SchemaRetriever
from src.schema import extract_schema

_TRACKS = " FROM Track t JOIN Album l USING (AlbumId) JOIN Artist a USING (ArtistId)"
_NORMAL_FILTER = " WHERE replace(lower(a.Name), '/', '') = 'acdc'"


@pytest.fixture(autouse=True)
def evidence_deadline(monkeypatch):
    # Assertions require evidence rather than a particular OS scheduling window.
    monkeypatch.setattr(value_lookup, "_TIMEOUT_SECONDS", 1)


@pytest.fixture(scope="module")
def chinook():
    return extract_schema(CHINOOK_PATH)


def _run(path, question, sql, schema=None, provider="fake"):
    client = FakeLLMClient(sql)
    client.provider = provider
    pipeline = QueryMindPipeline(
        client=client, schema=schema, executor=SQLExecutor(path),
        enable_explanation=False, max_refinement_attempts=2,
    )
    return pipeline.run(question), client


@pytest.mark.parametrize(("provider", "case", "issue"), [
    ("groq", "Q05", "incomplete_value_normalization"),
    ("gemini", "Q05", "incomplete_value_normalization"),
    ("groq", "Q08", "missing_requested_filter"),
])
def test_replay_live_sql_against_independent_rows(chinook, provider, case, issue):
    trace = Path(__file__).resolve().parents[1] / "research" / "chinook_09g_results.jsonl"
    record = next(r for line in trace.read_text().splitlines()
                  if (r := json.loads(line)).get("kind") == "outcome" and
                  (r["provider"], r["id"]) == (provider, case))
    question, reference, params, _ = CASES[int(case[1:]) - 1]
    fixed = (
        "SELECT count(*)" + _TRACKS + " WHERE a.Name = 'Metallica'" if case == "Q08"
        else "SELECT t.Name" + _TRACKS + _NORMAL_FILTER
    )
    result, client = _run(CHINOOK_PATH, question, [record["initial_sql"], fixed], chinook, provider)
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as conn:
        assert Counter(map(tuple, result.rows)) == Counter(conn.execute(reference, params).fetchall())
    assert result.success and result.review.issues == [issue]
    assert result.review.corrections == ["semantic"] and len(client.calls) == 2
    assert "Semantic check:" in client.calls[1]
    if case == "Q05":
        assert all("slash" in prompt and "AC/DC" not in prompt for prompt in client.calls)


@pytest.mark.parametrize("spelling", ["AC/DC", "ACDC", "AC DC"])
def test_separator_variants_resolve_without_extra_calls(chinook, spelling):
    question = f"List songs by {spelling}."
    result, client = _run(
        CHINOOK_PATH, question, ["SELECT t.Name" + _TRACKS + _NORMAL_FILTER], chinook,
    )
    assert result.success and len(result.rows) == 18 and len(client.calls) == 1


@pytest.mark.parametrize(("sql", "count"), [
    ("SELECT t.Name" + _TRACKS + _NORMAL_FILTER + " AND t.TrackId < 0", 0),
    ("SELECT t.Name" + _TRACKS + " WHERE lower(a.Name) = 'acdc' OR a.Name = 'AC/DC'", 18),
    ("WITH eligible AS (SELECT ArtistId FROM Artist WHERE replace(lower(Name), '/', '')='acdc') "
     "SELECT t.Name FROM Track t JOIN Album l USING (AlbumId) JOIN eligible e USING (ArtistId)", 18),
    ("SELECT t.Name FROM Track t WHERE EXISTS (SELECT 1 FROM Album l JOIN Artist a USING (ArtistId) "
     "WHERE l.AlbumId=t.AlbumId AND replace(lower(a.Name), '/', '')='acdc')", 18),
    ("SELECT t.Name FROM Track t, Album l, Artist a WHERE t.AlbumId=l.AlbumId AND l.ArtistId=a.ArtistId"
     " AND replace(lower(a.Name), '/', '')='acdc'", 18),
])
def test_valid_alternatives_and_genuine_empty_result(chinook, sql, count):
    result, client = _run(CHINOOK_PATH, "List songs by ACDC.", [sql], chinook)
    assert result.success and len(result.rows) == count and len(client.calls) == 1


def test_explicit_replacement_also_needs_compatible_case(chinook):
    result, client = _run(CHINOOK_PATH, "List songs by ACDC.", [
        "SELECT t.Name" + _TRACKS + " WHERE replace(a.Name, '/', '') = 'acdc'",
        "SELECT t.Name" + _TRACKS + " WHERE replace(a.Name, '/', '') = 'ACDC'",
    ], chinook)
    assert result.success and len(result.rows) == 18
    assert result.review.issues == ["incomplete_value_normalization"] and len(client.calls) == 2


def test_album_aggregate_uses_artist_filter(chinook):
    question = "How many albums has Iron Maiden released?"
    result, client = _run(CHINOOK_PATH, question, [
        "SELECT count(*) FROM Album",
        "SELECT count(*) FROM Album l WHERE l.ArtistId IN (SELECT a.ArtistId FROM Artist a WHERE a.Name='Iron Maiden')",
    ], chinook)
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as conn:
        expected = conn.execute("SELECT count(*) FROM Album JOIN Artist USING(ArtistId) WHERE Artist.Name=?",
                                ("Iron Maiden",)).fetchone()[0]
    assert result.success and result.rows == [[expected]]
    assert result.review.issues == ["missing_requested_filter"] and len(client.calls) == 2


@pytest.fixture
def inventory(tmp_path):
    path = tmp_path / "inventory.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("""
            CREATE TABLE Supplier (id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE Product (id INTEGER PRIMARY KEY, title TEXT, supplier_id INTEGER REFERENCES Supplier(id));
            CREATE TABLE Customer (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE Purchase (id INTEGER PRIMARY KEY, total DECIMAL, customer_id INTEGER REFERENCES Customer(id));
            INSERT INTO Supplier VALUES (1, 'AB/CD'), (2, 'AB-CD'), (3, 'North Hub');
            INSERT INTO Product VALUES (1, 'Bolts', 1), (2, 'Nuts', 2), (3, 'Washer', 3);
            INSERT INTO Customer VALUES (1, 'Jane Doe'), (2, 'John Doe');
            INSERT INTO Purchase VALUES (1, 5, 1), (2, 7, 1), (3, 20, 2);
        """)
    return path


def test_ambiguous_normalized_labels_are_not_merged(inventory):
    question = "List products by ABCD."
    schema = extract_schema(inventory)
    evidence = SchemaRetriever(schema, db_path=inventory).retrieve(question).context.tables["Supplier"].value_matches
    assert {m.value for m in evidence["label"]} == {"AB/CD", "AB-CD"}
    result, client = _run(inventory, question, [
        "SELECT p.title FROM Product p JOIN Supplier s ON p.supplier_id=s.id WHERE lower(s.label)='abcd'",
    ], schema, provider="groq")
    # Review abstains: there is no single verified spelling that it can require.
    assert result.success and result.rows == [] and len(client.calls) == 1
    assert "Ambiguous normalized matches" in client.calls[0]
    assert "AB/CD" not in client.calls[0] and "AB-CD" not in client.calls[0]


@pytest.mark.parametrize(("question", "before", "correct", "value"), [
    ("How many products does North Hub provide?", "SELECT count(*) FROM Product",
     "SELECT count(*) FROM Product p JOIN Supplier s ON p.supplier_id=s.id WHERE s.label='North Hub'", 1),
    ("What is the total spending of customer Jane Doe?", "SELECT SUM(total) FROM Purchase",
     "SELECT SUM(p.total) FROM Purchase p JOIN Customer c ON p.customer_id=c.id WHERE c.name='Jane Doe'", 12),
])
def test_named_aggregates_generalize(inventory, question, before, correct, value):
    result, client = _run(inventory, question, [before, correct])
    assert result.success and result.rows == [[value]]
    assert result.review.issues == ["missing_requested_filter"] and len(client.calls) == 2


def test_unfiltered_aggregate_keeps_one_call(inventory):
    result, client = _run(inventory, "How many products are there?", ["SELECT count(*) FROM Product"])
    assert result.success and result.rows == [[3]] and len(client.calls) == 1
