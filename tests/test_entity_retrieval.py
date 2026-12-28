"""Role-aware schema selection and relationship evidence from a local database."""

import sqlite3
from contextlib import closing

import pytest

from src import value_lookup
from src.config import CHINOOK_PATH
from src.retrieval import SchemaRetriever
from src.schema import extract_schema, format_schema


@pytest.fixture(scope="module")
def chinook():
    return SchemaRetriever(extract_schema(CHINOOK_PATH), db_path=CHINOOK_PATH)


@pytest.mark.parametrize(("mention", "stored", "kind", "local_column"), [
    ("Metallica", "Metallica", "exact", "Composer"),
    ("Iron Maiden", "Iron Maiden", "exact", "Name"),
    ("AC/DC", "AC/DC", "exact", "Composer"),
    ("ACDC", "AC/DC", "punctuation-normalized", "Composer"),
])
def test_related_value_keeps_output_filter_and_join_columns(chinook, mention, stored, kind, local_column, monkeypatch):
    # These assertions measure selection, not scheduling under the soft lookup deadline.
    monkeypatch.setattr(value_lookup, "_TIMEOUT_SECONDS", 1)
    result = chinook.retrieve(f"List songs by {mention}")
    tables = result.context.tables
    assert set(tables) == {"Track", "Album", "Artist"}
    assert next(iter(tables)) == "Track"
    assert "requested output entity" in result.selection_reasons["Track"]
    assert ["Artist", "Album", "Track"] in result.fk_paths
    assert [(match.value, match.kind) for match in tables["Artist"].value_matches["Name"]] == [(stored, kind)]
    assert tables["Track"].value_matches[local_column][0].value == stored
    assert {"TrackId", "AlbumId", "Name", local_column} <= {col.name for col in tables["Track"].columns}
    assert {"AlbumId", "ArtistId"} <= {col.name for col in tables["Album"].columns}
    assert {"ArtistId", "Name"} <= {col.name for col in tables["Artist"].columns}
    assert "value_matches" not in result.public_trace().model_dump()["context"]["tables"]["Artist"]
    assert stored not in repr(result.public_trace().selection_reasons)
    if mention == "Iron Maiden":
        assert tables["Album"].value_matches["Title"][0].value == stored


def test_unverified_related_filter_is_context_not_value_evidence(chinook):
    result = chinook.retrieve("List songs by Prince")
    assert set(result.context.tables) == {"Track", "Album", "Artist"}
    assert result.expanded_tables == ["Album"]
    assert result.fk_paths == [["Artist", "Album", "Track"]]
    assert "possible related filter (value unverified)" in result.selection_reasons["Artist"]
    assert all(not table.value_matches for table in result.context.tables.values())
    assert "Prince" not in format_schema(result.context)


@pytest.mark.parametrize(("question", "table", "match"), [
    ("List songs titled Iron Maiden", "Track", "Name"),
    ("List all songs", "Track", None),
    ("List customers from Germany", "Customer", "Country"),
])
def test_direct_scope_does_not_add_unneeded_relationships(chinook, question, table, match):
    result = chinook.retrieve(question)
    assert set(result.context.tables) == {table}
    assert result.fk_paths == []
    assert set(result.context.tables[table].value_matches) == ({match} if match else set())


@pytest.fixture
def parts(tmp_path):
    path = tmp_path / "parts.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("""
            CREATE TABLE Supplier (id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE Shipment (id INTEGER PRIMARY KEY, supplier_id REFERENCES Supplier(id));
            CREATE TABLE Part (id INTEGER PRIMARY KEY, title TEXT, shipment_id REFERENCES Shipment(id));
            CREATE TABLE Archive (id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE Register (id INTEGER PRIMARY KEY);
            CREATE TABLE Ledger (id INTEGER PRIMARY KEY);
            CREATE TABLE IndexCard (id INTEGER PRIMARY KEY);
            INSERT INTO Supplier VALUES (1, 'North-Hub');
            INSERT INTO Shipment VALUES (1, 1);
            INSERT INTO Part VALUES (1, 'North-Hub', 1);
            INSERT INTO Archive VALUES (1, 'North-Hub');
        """)
    return SchemaRetriever(extract_schema(path), db_path=path)


def test_non_chinook_selects_related_alternatives_and_excludes_disconnected_evidence(parts):
    result = parts.retrieve("List parts by North-Hub")
    assert set(result.context.tables) == {"Part", "Shipment", "Supplier"}
    assert result.fk_paths == [["Supplier", "Shipment", "Part"]]
    assert result.context.tables["Supplier"].value_matches["label"][0].value == "North-Hub"
    assert result.context.tables["Part"].value_matches["title"][0].value == "North-Hub"
    assert "Shipment.supplier_id -> Supplier.id" in format_schema(result.context)
    assert "Part.shipment_id -> Shipment.id" in format_schema(result.context)


def test_value_candidate_keeps_seed_under_keyword_pressure(parts):
    result = parts.retrieve("List parts by North-Hub with register, ledger, index card and archive")
    assert "Supplier" in result.context.tables
    assert ["Supplier", "Shipment", "Part"] in result.fk_paths
    assert len(result.context.tables) <= 8
    assert "Supplier" not in result.keyword_scores or result.keyword_scores["Supplier"] < max(result.keyword_scores.values())


def test_title_scope_keeps_only_local_label(parts):
    result = parts.retrieve("List parts titled North-Hub")
    assert set(result.context.tables) == {"Part"}
    assert result.context.tables["Part"].value_matches["title"][0].value == "North-Hub"
