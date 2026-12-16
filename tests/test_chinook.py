"""Integration checks for the pinned Chinook fixture and local API."""

import hashlib
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import create_app
from create_db import create_database
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.retrieval import retrieve
from src.schema import extract_schema
from src.sql_validator import UnsafeQueryError

CHINOOK_SHA256 = "bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a"
TRACK_COUNT_SQL = "SELECT COUNT(*) AS track_count FROM Track"


def test_chinook_fixture_integrity():
    assert hashlib.sha256(CHINOOK_PATH.read_bytes()).hexdigest() == CHINOOK_SHA256
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_chinook_schema_and_retrieval():
    schema = extract_schema(CHINOOK_PATH)
    assert set(schema.tables) == {
        "Album", "Artist", "Customer", "Employee", "Genre", "Invoice",
        "InvoiceLine", "MediaType", "Playlist", "PlaylistTrack", "Track",
    }
    result = retrieve("How many tracks are there?", schema)
    assert result.table_scores["Track"] > 0
    assert list(result.context.tables) == ["Track"]
    result = retrieve("Show tracks by genre", schema)
    assert "Genre" in result.context.tables
    assert any(fk.table == "Genre" for fk in result.context.tables["Track"].foreign_keys)


def test_chinook_read_only_executor():
    executor = SQLExecutor(CHINOOK_PATH)
    with pytest.raises(UnsafeQueryError):
        executor.execute("DELETE FROM Track")
    result = executor.execute(TRACK_COUNT_SQL)
    assert result.success
    assert result.rows == [[3503]]


def test_chinook_api_returns_pipeline_schema_and_results():
    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responses=[TRACK_COUNT_SQL, "Counts the catalog tracks."]),
        executor=SQLExecutor(CHINOOK_PATH),
        enable_explanation=True,
    )
    app = create_app(pipeline=pipeline)
    assert app.state.schema is pipeline.schema

    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        assert "Track" in client.get("/schema").json()["tables"]
        response = client.post("/query", json={"question": "How many tracks are there?"})
    assert response.status_code == 200
    result = response.json()
    assert result["success"]
    assert result["columns"] == ["track_count"]
    assert result["rows"] == [[3503]]
    assert result["explanation"] == "Counts the catalog tracks."


def test_legacy_database_creation_preserves_existing_file(tmp_path):
    path = tmp_path / "sample.db"
    create_database(path)
    original = path.read_bytes()

    with pytest.raises(FileExistsError):
        create_database(path)
    assert path.read_bytes() == original
