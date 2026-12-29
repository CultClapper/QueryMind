"""Offline prompt verification through generation and the real repair path."""

import sqlite3
from contextlib import closing

import pytest

from src import value_lookup
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.intent import IntentPrediction
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.query_guidance import query_guidance
from src.schema import DatabaseSchema

_ARTIST_JOIN = (
    "SELECT Track.Name FROM Track JOIN Album USING (AlbumId) "
    "JOIN Artist USING (ArtistId) WHERE "
)


@pytest.mark.parametrize(("question", "fixed_sql", "expected", "excluded"), [
    (
        "List songs by Metallica.", _ARTIST_JOIN + "Artist.Name = 'Metallica'",
        ('Track [output]', 'Track.AlbumId -> Album.AlbumId', 'Album.ArtistId -> Artist.ArtistId',
         'question match "Metallica" (exact): Track.Composer, Artist.Name'), (),
    ),
    (
        "List songs by Iron Maiden.", _ARTIST_JOIN + "Artist.Name = 'Iron Maiden'",
        ('Track [output]', 'Track.Name, Album.Title, Artist.Name', 'Album.ArtistId -> Artist.ArtistId'), (),
    ),
    (
        "List songs titled Iron Maiden.", "SELECT Name FROM Track WHERE Name = 'Iron Maiden'",
        ('Track [output]', 'question match "Iron Maiden" (exact): Track.Name'), ('Table: Album', 'Table: Artist'),
    ),
    (
        "List songs by AC/DC.", _ARTIST_JOIN + "Artist.Name = 'AC/DC'",
        ('Track [output]', 'question match "AC/DC" (exact): Track.Composer, Artist.Name'), (),
    ),
    (
        "List songs by ACDC.", _ARTIST_JOIN + "replace(lower(Artist.Name), '/', '') = 'acdc'",
        ('Track [output]', 'question match "ACDC" (punctuation-normalized)',
         'normalize case and separators on both sides'), ('AC/DC',),
    ),
    (
        "List songs by Prince.", _ARTIST_JOIN + "Artist.Name = 'Prince'",
        ('Artist [possible filter, unverified]', 'Album.ArtistId -> Artist.ArtistId'), ('question match "Prince"',),
    ),
    (
        "List all songs.", "SELECT Name FROM Track",
        ('Table: Track',), ('Table: Album', 'Table: Artist', 'question match'),
    ),
    (
        "List customers from Germany.", "SELECT FirstName, LastName FROM Customer WHERE Country = 'Germany'",
        ('Customer [output]', 'question match "Germany" (exact): Customer.Country'), ('Table: Invoice',),
    ),
])
def test_scripted_chinook_prompt_contract(question, fixed_sql, expected, excluded, monkeypatch):
    # This test asserts prompt evidence rather than the soft lookup deadline.
    monkeypatch.setattr(value_lookup, "_TIMEOUT_SECONDS", 1)
    # The client is still scripted. Its provider label exercises cloud-context redaction.
    client = FakeLLMClient(["SELECT MissingColumn FROM Track", "MissingColumn is unavailable.", fixed_sql])
    client.provider = "groq"
    result = QueryMindPipeline(
        client=client, executor=SQLExecutor(CHINOOK_PATH),
        enable_explanation=False, max_refinement_attempts=1,
    ).run(question)
    assert result.success and result.attempts == 2 and result.sql == fixed_sql
    if "Prince" in question:
        assert not result.rows
    generation, reflection, correction = client.calls
    for prompt in (generation, correction):
        assert question in prompt
        assert all(text in prompt for text in expected)
        assert all(text not in prompt for text in excluded)
        assert "Samples and matches are non-exhaustive" in prompt
        assert "Query requested values even without a match" in prompt
        assert "Never substitute WHERE 0 or WHERE 1=0" in prompt
        assert "Preserve all conditions and comparisons" in prompt
        assert "avoiding SELECT *" in prompt
        assert "Filter the intended entity" in prompt and "read-only" in prompt
    assert "MissingColumn" in reflection and "MissingColumn" in correction
    assert "question match" not in reflection


def test_non_chinook_join_and_local_stored_spelling(tmp_path):
    path = tmp_path / "parts.sqlite"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript("""
            CREATE TABLE Supplier (id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE Shipment (id INTEGER PRIMARY KEY, supplier_id REFERENCES Supplier(id));
            CREATE TABLE Part (id INTEGER PRIMARY KEY, title TEXT, shipment_id REFERENCES Shipment(id));
            INSERT INTO Supplier VALUES (1, 'North-Hub');
            INSERT INTO Shipment VALUES (2, 1);
            INSERT INTO Part VALUES (3, 'Widget', 2);
        """)
    question = "List parts by north hub."
    sql = (
        "SELECT Part.title FROM Part JOIN Shipment ON Part.shipment_id = Shipment.id "
        "JOIN Supplier ON Shipment.supplier_id = Supplier.id WHERE Supplier.label = 'North-Hub'"
    )
    offline = FakeLLMClient([sql])
    pipeline = QueryMindPipeline(client=offline, executor=SQLExecutor(path), enable_explanation=False)
    assert pipeline.run(question).rows == [["Widget"]]
    prompt = offline.calls[0]
    assert 'Part [output]' in prompt
    assert 'Shipment [bridge]' in prompt
    assert 'Shipment.supplier_id -> Supplier.id' in prompt
    assert 'stored "North-Hub": Supplier.label' in prompt


def test_related_value_filter_is_not_grouping_without_a_dimension():
    prediction = IntentPrediction(label="grouped_analysis", confidence=0.95, advisory=False)
    schema = DatabaseSchema(tables={})
    reasons = {
        "Track": ["requested output entity"],
        "Artist": ["database value match"],
    }
    plain = query_guidance("How many songs by Metallica?", prediction, schema, selection_reasons=reasons)
    assert not any("GROUP BY" in hint for hint in plain)
    grouped = query_guidance(
        "How many songs per album by Metallica?", prediction, schema, selection_reasons=reasons,
    )
    assert any("GROUP BY" in hint for hint in grouped)


def test_semantic_repair_reuses_the_same_entity_and_intent_guidance():
    question = "How many songs by Metallica?"
    corrected = _ARTIST_JOIN.replace("Track.Name", "COUNT(*)") + "Artist.Name = 'Metallica'"
    client = FakeLLMClient(["SELECT Name FROM Track", corrected])
    result = QueryMindPipeline(
        client=client, executor=SQLExecutor(CHINOOK_PATH), enable_explanation=False,
    ).run(question)
    assert result.success and result.review.corrections == ["semantic"]
    generation, correction = client.calls
    for prompt in (generation, correction):
        assert "Track [output]" in prompt
        assert "Artist.Name" in prompt
        assert "Aggregate at the requested grain" in prompt
        assert "GROUP BY any requested dimensions" not in prompt
        assert "Never substitute WHERE 0 or WHERE 1=0" in prompt
    assert "Semantic check:" in correction
