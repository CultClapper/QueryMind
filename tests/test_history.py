"""History reads and writes use temporary SQLite files and the fake provider."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app import create_app
from src import history
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline

SAVE = {"X-QueryMind-History": "save"}
QUESTION = {"question": "Which students are in the database?"}


def history_client(db_schema, db_path, history_path, base_url="http://localhost"):
    fake = FakeLLMClient(responses=["SELECT name FROM students"])
    pipeline = QueryMindPipeline(
        client=fake, schema=db_schema, executor=SQLExecutor(db_path), enable_explanation=False,
    )
    return TestClient(create_app(pipeline, history_path=history_path), base_url=base_url), fake


def test_history_restores_exact_response_after_restart(db_schema, db_path, tmp_path):
    history_path = tmp_path / "history.sqlite"
    client, fake = history_client(db_schema, db_path, history_path)
    with client:
        response = client.post("/query", json=QUESTION, headers=SAVE)
        assert response.json()["success"]
        entry_id = response.headers["X-QueryMind-History-Id"]
        assert len(fake.calls) == 1

    restarted, new_fake = history_client(db_schema, db_path, history_path)
    with restarted:
        summaries = restarted.get("/history")
        assert summaries.headers["Cache-Control"] == "no-store"
        assert [(str(row["id"]), row["question"]) for row in summaries.json()] == [
            (entry_id, QUESTION["question"]),
        ]
        restored = restarted.get(f"/history/{entry_id}")
        assert restored.content == response.content
        assert restored.headers["Cache-Control"] == "no-store"
        assert not new_fake.calls
        assert restarted.delete(f"/history/{entry_id}").status_code == 204
        assert restarted.get(f"/history/{entry_id}").status_code == 404
        assert restarted.get("/history").json() == []


def test_history_opt_in_clear_and_nonlocal_host(db_schema, db_path, tmp_path):
    history_path = tmp_path / "history.sqlite"
    client, _ = history_client(db_schema, db_path, history_path)
    with client:
        assert client.post("/query", json=QUESTION).json()["success"]
        assert not history_path.exists()

    for _ in range(2):
        client, _ = history_client(db_schema, db_path, history_path)
        with client:
            assert client.post("/query", json=QUESTION, headers=SAVE).json()["success"]
    nonlocal_client, _ = history_client(db_schema, db_path, history_path, "http://outside.example")
    with nonlocal_client:
        assert nonlocal_client.get("/history").status_code == 403
        assert nonlocal_client.delete("/history").status_code == 403
        query = nonlocal_client.post("/query", json=QUESTION, headers=SAVE)
        assert query.json()["success"]
        assert query.headers["X-QueryMind-History-Status"] == "not-saved"

    with client:
        rows = client.get("/history").json()
        assert [row["id"] for row in rows] == sorted((row["id"] for row in rows), reverse=True)
        assert len(rows) == 2
        assert client.delete("/history").status_code == 204
    with history_client(db_schema, db_path, history_path)[0] as restarted:
        assert restarted.get("/history").json() == []


@pytest.mark.parametrize("kind", ["same path", "hard link", "unavailable"])
def test_storage_failure_keeps_query_and_protects_database(db_schema, db_path, tmp_path, kind):
    fingerprint = db_path.read_bytes()
    target = db_path if kind == "same path" else tmp_path / "alias.sqlite"
    if kind == "hard link":
        target.hardlink_to(db_path)
    elif kind == "unavailable":
        target = tmp_path / "missing" / "history.sqlite"

    with history_client(db_schema, db_path, target)[0] as client:
        response = client.post("/query", json=QUESTION, headers=SAVE)
        assert response.json()["success"]
        assert response.headers["X-QueryMind-History-Status"] == "not-saved"
        failure = client.get("/history")
        assert failure.status_code == 503
        assert failure.json() == {"detail": "History is unavailable"}
    assert db_path.read_bytes() == fingerprint


def test_retention_limits_and_concurrent_writes(db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_ENTRIES", 3)
    monkeypatch.setattr(history, "MAX_ENTRY_BYTES", 10)
    monkeypatch.setattr(history, "MAX_PAYLOAD_BYTES", 20)
    store = history.QueryHistory(tmp_path / "history.sqlite", db_path)
    assert store.save("Oversized", None, b"x" * 11) is None
    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(lambda i: store.save(f"Question {i}", "units_sold", b"x" * 9), range(8)))
    assert len(set(ids)) == 8
    assert [row["id"] for row in store.list()] == sorted(ids, reverse=True)[:2]
    assert store.get(max(ids)) == {"choice": "units_sold", "payload": b"x" * 9}

    for _ in range(4):
        store.save("Small", None, b"x")
    assert len(store.list()) == 3
    store.clear()
    assert store.save("After clear", None, b"x") > max(ids)
