"""Scoped row filters and FK relationships are reviewed without extra model calls."""

import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.schema import extract_schema
from src.semantic import semantic_issues

JOINED = (
    "SELECT t.Name FROM Track AS t JOIN Album AS l ON t.AlbumId = l.AlbumId "
    "JOIN Artist AS a ON a.ArtistId = l.ArtistId"
)
REFERENCE = (
    "SELECT t.Name FROM Track t WHERE t.AlbumId IN (SELECT l.AlbumId FROM Album l "
    "WHERE l.ArtistId IN (SELECT a.ArtistId FROM Artist a WHERE a.Name = ?))"
)


@pytest.fixture(scope="module")
def chinook_schema():
    return extract_schema(CHINOOK_PATH)


def run_script(schema, question, *responses):
    client = FakeLLMClient(responses)
    result = QueryMindPipeline(
        client=client, executor=SQLExecutor(CHINOOK_PATH), schema=schema,
        enable_explanation=False, max_refinement_attempts=99,
    ).run(question)
    return result, client


@pytest.mark.parametrize(("artist", "initial", "issue"), [
    ("Metallica", "SELECT Name FROM Track", "missing_requested_filter"),
    ("Iron Maiden", "SELECT Name FROM Track WHERE Name = 'Iron Maiden'", "wrong_filter_column"),
    ("AC/DC", "SELECT Name FROM Track WHERE 1=0", "constant_false_filter"),
    ("Prince", "SELECT Name FROM Track WHERE 0", "constant_false_filter"),
])
def test_original_failures_repair_to_reference_rows(chinook_schema, artist, initial, issue):
    question = f"List songs by {artist}."
    corrected = JOINED + f" WHERE a.Name = '{artist}'"
    client = FakeLLMClient([initial, corrected])
    result = QueryMindPipeline(
        client=client, executor=SQLExecutor(CHINOOK_PATH, max_rows=1000), schema=chinook_schema,
        enable_explanation=False,
    ).run(question)
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as connection:
        expected = connection.execute(REFERENCE, (artist,)).fetchall()
    assert result.success and result.review.status == "corrected"
    assert Counter(map(tuple, result.rows)) == Counter(expected)
    assert result.review.issues == [issue] and result.review.corrections == ["semantic"]
    assert result.attempts == result.model_usage.llm_calls == len(client.calls) == 2
    assert "Semantic check:" in client.calls[1]
    assert artist not in repr(result.review)


@pytest.mark.parametrize("where", ["0", "FALSE", "1 = 0", "(1 == 0)", "(0) AND TrackId > 1"])
def test_constant_false_forms(chinook_schema, where):
    assert semantic_issues(
        "List songs.", f"SELECT Name FROM Track WHERE {where}", 0, False, chinook_schema,
    ) == ["constant_false_filter"]


@pytest.mark.parametrize("sql", [
    "SELECT Name FROM Track WHERE 0 OR TrackId > 1",
    "SELECT Name FROM Track WHERE TrackId BETWEEN 1 AND 0",
    "SELECT Name FROM Track WHERE 0 UNION ALL SELECT Name FROM Track",
    'SELECT 1 AS "false" FROM Track WHERE FALSE',
    "SELECT Name FROM Track WHERE Name = 'Nonexistent'",
])
def test_no_false_alarm_from_empty_rows_or_conditional_false(chinook_schema, sql):
    assert not semantic_issues("List songs.", sql, 0, False, chinook_schema)


@pytest.mark.parametrize("sql", [
    JOINED + " WHERE a.Name = 'AC/DC'",
    "SELECT t.Name FROM Track t JOIN Album l USING (AlbumId) JOIN Artist a USING (ArtistId) WHERE a.Name = 'AC/DC'",
    "SELECT t.Name FROM Track t, Album l, Artist a WHERE l.AlbumId=t.AlbumId AND a.ArtistId=l.ArtistId AND a.Name='AC/DC'",
    REFERENCE.replace("?", "'AC/DC'"),
    "WITH relevant AS (SELECT ArtistId FROM Artist WHERE Name='AC/DC') "
    "SELECT t.Name FROM Track t JOIN Album l USING (AlbumId) JOIN relevant r USING (ArtistId)",
    "SELECT t.Name FROM Track t WHERE EXISTS (SELECT 1 FROM Album l JOIN Artist a USING (ArtistId) "
    "WHERE l.AlbumId=t.AlbumId AND a.Name='AC/DC')",
    JOINED + " WHERE lower(a.Name) = 'ac/dc'",
])
def test_equivalent_queries_use_one_model_call(chinook_schema, sql):
    result, client = run_script(chinook_schema, "List songs by AC/DC.", sql)
    assert result.success and len(result.rows) == 18
    assert result.review.status == "passed" and len(client.calls) == 1


@pytest.mark.parametrize("sql", [
    "SELECT t.Name FROM Track t, Artist a WHERE a.Name = 'AC/DC'",
    "SELECT t.Name FROM Track t JOIN Artist a ON 1=1 WHERE a.Name = 'AC/DC'",
    "SELECT t.Name FROM Track t JOIN Artist a ON t.TrackId=a.ArtistId WHERE a.Name = 'AC/DC'",
    "SELECT a.Name FROM Artist a WHERE a.Name = 'AC/DC'",
])
def test_missing_foreign_key_path_is_corrected(chinook_schema, sql):
    result, client = run_script(
        chinook_schema, "List songs by AC/DC.", sql, JOINED + " WHERE a.Name = 'AC/DC'",
    )
    assert result.success and len(result.rows) == 18
    assert result.review.issues == ["missing_entity_relationship"] and len(client.calls) == 2


def test_genuine_empty_unfiltered_and_ambiguous_cases_use_one_call(chinook_schema):
    for question, sql, count in [
        ("List songs by Prince.", JOINED + " WHERE a.Name = 'Prince'", 0),
        ("List all songs.", "SELECT Name FROM Track", 100),
        ("List songs by AC/DC.", "SELECT t.Name FROM Track AS t WHERE t.Composer = 'AC/DC'", 8),
        ("List songs titled Iron Maiden.", "SELECT t.Name FROM Track AS t WHERE t.Name = 'Iron Maiden'", 5),
    ]:
        result, client = run_script(chinook_schema, question, sql)
        assert result.success and result.review.status == "passed" and len(client.calls) == 1
        assert len(result.rows) == count


def test_wrong_local_column_is_detected(chinook_schema):
    result, client = run_script(
        chinook_schema, "List songs titled Iron Maiden.",
        "SELECT t.Name FROM Track AS t WHERE t.Composer = 'Iron Maiden'",
        "SELECT t.Name FROM Track AS t WHERE t.Name = 'Iron Maiden'",
    )
    assert result.success and len(result.rows) == 5
    assert result.review.issues == ["wrong_filter_column"] and len(client.calls) == 2


def test_repeated_errors_exhaust_two_attempts_and_hide_rejected_results(chinook_schema):
    result, client = run_script(
        chinook_schema, "List songs by Prince.",
        "SELECT Name FROM Track WHERE 0", "SELECT Name FROM Track WHERE FALSE", "SELECT Name FROM Track WHERE 1=0",
    )
    assert not result.success and result.sql is None and result.rows is None
    assert result.review.status == "unresolved" and result.review.checks == 3
    assert result.review.corrections == ["semantic", "semantic"]
    assert result.attempts == len(client.calls) == 3


def test_non_chinook_relationship_and_read_only_repair(tmp_path):
    path = tmp_path / "parts.sqlite"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript("""
            CREATE TABLE Supplier (id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE Shipment (id INTEGER PRIMARY KEY, supplier_id INTEGER REFERENCES Supplier(id));
            CREATE TABLE Part (id INTEGER PRIMARY KEY, title TEXT, shipment_id INTEGER REFERENCES Shipment(id));
            INSERT INTO Supplier VALUES (1, 'North-Hub'), (2, 'South-Hub');
            INSERT INTO Shipment VALUES (1, 1), (2, 2);
            INSERT INTO Part VALUES (1, 'Widget', 1), (2, 'North-Hub', 2);
        """)
    before = path.read_bytes()
    client = FakeLLMClient([
        "SELECT p.title FROM Part p WHERE p.title = 'North-Hub'",
        "DELETE FROM Part",
        "Use a read-only SELECT.",
        "SELECT p.title FROM Part p JOIN Shipment h ON p.shipment_id=h.id "
        "JOIN Supplier s ON h.supplier_id=s.id WHERE s.label='North-Hub'",
    ])
    result = QueryMindPipeline(
        client=client, executor=SQLExecutor(path), enable_explanation=False,
    ).run("List parts by North-Hub.")
    assert result.success and result.rows == [["Widget"]]
    assert result.review.issues == ["wrong_filter_column"]
    assert result.review.corrections == ["semantic", "execution"] and len(client.calls) == 4
    assert path.read_bytes() == before


def test_schema_only_request_can_intentionally_return_no_rows(chinook_schema):
    assert not semantic_issues(
        "Show the schema only, with zero rows.",
        "SELECT Name FROM Track WHERE FALSE", 0, False, chinook_schema,
    )


def test_alternate_related_candidate_abstains_when_ambiguous(chinook_schema):
    result, client = run_script(
        chinook_schema, "List songs by Iron Maiden.",
        "SELECT t.Name FROM Track t JOIN Album l USING (AlbumId) WHERE l.Title = 'Iron Maiden'",
    )
    assert result.success and result.review.status == "passed" and len(client.calls) == 1
