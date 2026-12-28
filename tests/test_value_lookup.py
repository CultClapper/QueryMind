"""Offline regression coverage for bounded database value evidence."""

import sqlite3
from contextlib import closing

import pytest

from src import value_lookup
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.prompts import build_generation_prompt, cloud_schema_context
from src.retrieval import SchemaRetriever
from src.schema import extract_schema


@pytest.fixture(scope="module")
def chinook():
    return extract_schema(CHINOOK_PATH)


@pytest.mark.parametrize(
    ("mention", "stored", "kind"),
    [
        ("Iron Maiden", "Iron Maiden", "exact"),
        ("Metallica", "Metallica", "exact"),
        ("AC/DC", "AC/DC", "exact"),
        ("mEtAlLiCa", "Metallica", "case-insensitive"),
        ("ac–dc", "AC/DC", "punctuation-normalized"),
        ("AC DC", "AC/DC", "punctuation-normalized"),
    ],
)
def test_chinook_values_omitted_from_representative_samples(chinook, mention, stored, kind):
    question = f"List tracks by {mention}."
    assert "Name" not in chinook.tables["Artist"].sample_values
    assert "Artist" not in SchemaRetriever(chinook).retrieve(question).context.tables
    result = SchemaRetriever(chinook, db_path=CHINOOK_PATH).retrieve(question)
    hits = result.context.tables["Artist"].value_matches["Name"]
    assert [(hit.value, hit.mention, hit.kind) for hit in hits] == [(stored, mention, kind)]
    assert "database value match" in result.selection_reasons["Artist"]
    assert any("Album" in path for path in result.fk_paths)
    assert not result.public_trace().context.tables["Artist"].value_matches
    if mention == "Iron Maiden":
        assert result.matched_values["Track"]["Name"] == ["Iron Maiden"]
        assert result.matched_values["Album"]["Title"] == ["Iron Maiden"]


def test_absence_produces_no_positive_or_negative_evidence(chinook):
    question = "List tracks by Prince."
    result = SchemaRetriever(chinook, db_path=CHINOOK_PATH).retrieve(question)
    assert all(not table.value_matches for table in result.context.tables.values())
    assert all("Prince" not in repr(values) for values in result.matched_values.values())
    assert "non-exhaustive" in build_generation_prompt(question, result.context)


@pytest.fixture
def inventory(tmp_path):
    path = tmp_path / "inventory with spaces.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute('CREATE TABLE "Depot" (id INTEGER PRIMARY KEY, label TEXT, code TEXT)')
        conn.executemany('INSERT INTO "Depot" (label, code) VALUES (?, ?)', [
            ("North-Hub", "N-1"), ("Other", "North-Hub"), ("Café", "A-2"),
            ("River Station", "R-1"), ("Total", "X-1"), ("O'Brien", "Y-1"),
            *[(f"Depot {i}", f"C-{i}") for i in range(100)],
        ])
    return path


def test_non_chinook_ambiguity_high_cardinality_and_cloud_boundary(inventory):
    question = "Find depot with north hub."
    schema = extract_schema(inventory)
    assert not schema.tables["Depot"].sample_values
    result = SchemaRetriever(schema, db_path=inventory).retrieve(question)
    matches = result.context.tables["Depot"].value_matches
    assert {name: [match.value for match in evidence] for name, evidence in matches.items()} == {
        "label": ["North-Hub"], "code": ["North-Hub"],
    }
    assert all(m.kind == "punctuation-normalized" for evidence in matches.values() for m in evidence)
    assert '"North-Hub"' in build_generation_prompt(question, result.context)
    cloud = build_generation_prompt(question, cloud_schema_context(result.context))
    assert "North-Hub" not in cloud
    assert 'question match "north hub" (punctuation-normalized): Depot.label, Depot.code' in cloud
    assert "North-Hub" not in result.public_trace().model_dump_json()


@pytest.mark.parametrize("question", [
    "What is the weather near River Station?",
    "List depot by Station River.",
    "Show depot with Cafe.",
    "What is the total number of depots?",
    "List depot with Rivers.",
])
def test_unrelated_ordered_accent_and_query_words_do_not_match(inventory, question):
    result = SchemaRetriever(extract_schema(inventory), db_path=inventory).retrieve(question)
    assert all(not table.value_matches for table in result.context.tables.values())


def test_quoted_value_and_same_database_used_by_pipeline(inventory):
    pipeline = QueryMindPipeline(
        client=FakeLLMClient(), executor=SQLExecutor(inventory), enable_explanation=False,
    )
    result = pipeline.retriever.retrieve('Find "O\'Brien".')
    assert result.matched_values["Depot"]["label"] == ["O'Brien"]


def test_read_only_connection_and_bound_lookup(inventory, monkeypatch):
    schema = extract_schema(inventory)
    connect = sqlite3.connect
    captured = []

    class ObservedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=(), /):
            if "qm_value_key" in sql:
                captured.append((sql, parameters))
                assert super().execute("PRAGMA query_only").fetchone() == (1,)
            return super().execute(sql, parameters)

    def observe(database, **kwargs):
        assert kwargs["uri"] and database.endswith("?mode=ro")
        connection = connect(database, factory=ObservedConnection, **kwargs)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("DELETE FROM Depot")
        return connection

    before = inventory.read_bytes()
    monkeypatch.setattr(value_lookup.sqlite3, "connect", observe)
    result = SchemaRetriever(schema, db_path=inventory).retrieve('List depot called "O\'Brien".')
    assert result.matched_values["Depot"]["label"] == ["O'Brien"]
    assert any("O'Brien" in parameters for _, parameters in captured)
    assert all("O'Brien" not in sql for sql, _ in captured)
    assert inventory.read_bytes() == before


def test_lookup_limits_prefer_exact_matches(inventory, monkeypatch):
    with closing(sqlite3.connect(inventory)) as conn, conn:
        conn.executemany("INSERT INTO Depot (label, code) VALUES (?, ?)", [
            ("North Hub", "North-Hub"), ("NORTH HUB", "North Hub"),
        ])
    schema = extract_schema(inventory)
    monkeypatch.setattr(value_lookup, "_MAX_COLUMNS", 1)
    monkeypatch.setattr(value_lookup, "_MAX_MATCHES", 1)
    evidence = value_lookup.lookup_values(
        inventory, schema, "Depot North Hub", {"Depot": 1}, schema_signal=True, excluded=set(),
    )
    assert [(m.value, m.kind) for m in evidence["Depot"]["code"]] == [("North Hub", "exact")]
    assert set(evidence["Depot"]) == {"code"}


def test_expensive_column_is_interrupted_and_later_evidence_survives(tmp_path, monkeypatch):
    path = tmp_path / "large.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE A (label TEXT)")
        conn.execute("CREATE TABLE B (label TEXT)")
        conn.executemany("INSERT INTO A VALUES (?)", ((f"Item {i}",) for i in range(25_000)))
        conn.execute("INSERT INTO B VALUES ('Waypoint')")
    schema = extract_schema(path)
    monkeypatch.setattr(value_lookup, "_MAX_COLUMN_STEPS", 2_000)
    monkeypatch.setattr(value_lookup, "_TIMEOUT_SECONDS", 1)
    evidence = value_lookup.lookup_values(
        path, schema, '"Waypoint"', {}, schema_signal=False, excluded=set(),
    )
    assert list(evidence) == ["B"]
    assert evidence["B"]["label"][0].value == "Waypoint"


def test_evidence_is_capped_per_column_and_across_the_question(tmp_path):
    path = tmp_path / "ambiguous.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE Labels (a TEXT, b TEXT, c TEXT, d TEXT, e TEXT)")
        for value in ("North Hub", "North-Hub", "North/Hub", "NORTH HUB"):
            conn.execute("INSERT INTO Labels VALUES (?, ?, ?, ?, ?)", (value,) * 5)
    evidence = value_lookup.lookup_values(
        path, extract_schema(path), '"North Hub"', {}, schema_signal=False, excluded=set(),
    )
    assert [len(matches) for matches in evidence["Labels"].values()] == [3, 3, 3, 3]
