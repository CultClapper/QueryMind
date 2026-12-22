"""Unit tests for the FastAPI layer (app.py)."""

from fastapi.testclient import TestClient

from app import create_app
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline

QUESTION = "Which students are in the database?"


def _client(db_schema, db_path, responses=None):
    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responses=responses or ["SELECT name FROM students"]),
        schema=db_schema,
        executor=SQLExecutor(db_path),
    )
    return TestClient(create_app(pipeline=pipeline, schema=db_schema))


def test_workbench_serves_local_assets(db_schema, db_path):
    client = _client(db_schema, db_path)
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert f"<strong>{db_path.name}</strong>" in page.text
    assert 'id="examples" hidden' in page.text
    for name in (
        "workbench.css", "workbench.js", "analytics.js", "inspector.js",
        "history.js", "csv.js", "vendor/chart.umd.js",
    ):
        url = f"/assets/{name}"
        assert url in page.text
        assert client.get(url).status_code == 200
    for name in ("plex-sans.woff2", "plex-sans-semibold.woff2", "plex-mono.woff2"):
        assert client.get(f"/assets/{name}").content.startswith(b"wOF2")


def test_health(db_schema, db_path):
    response = _client(db_schema, db_path).get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body == {"status": "ok"}


def test_schema(db_schema, db_path):
    response = _client(db_schema, db_path).get("/schema")
    assert response.status_code == 200
    tables = response.json()["tables"]
    assert "students" in tables
    assert "pets" in tables
    assert "student_pets" in tables


def test_query_success(db_schema, db_path):
    response = _client(db_schema, db_path).post("/query", json={"question": QUESTION})
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["sql"] == "SELECT name FROM students"
    assert body["rows"] == [["Alice"], ["Meera"], ["Bob"], ["Carlos"], ["Diana"]]
    assert body["columns"] == ["name"]
    assert body["attempts"] == 1


def test_query_missing_question(db_schema, db_path):
    response = _client(db_schema, db_path).post("/query", json={})
    assert response.status_code == 422


def test_query_empty_question(db_schema, db_path):
    response = _client(db_schema, db_path).post("/query", json={"question": ""})
    assert response.status_code == 422


def test_query_unsafe_sql_reported(db_schema, db_path):
    response = _client(db_schema, db_path, responses=["DROP TABLE students"]).post(
        "/query", json={"question": QUESTION}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["error"] == "SQL rejected by read-only policy"
    assert body["sql"] is None and body["question"] is None


def test_schema_omits_sample_values(db_schema, db_path):
    body = _client(db_schema, db_path).get("/schema").json()
    assert "sample_values" not in body["tables"]["students"]
    assert db_schema.tables["students"].sample_values


def test_truncation_after_authorized_correction(db_schema, db_path):
    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responses=[
            "SELECT name FROM missing_table",
            "first correction",
            "SELECT name FROM sqlite_schema",
            "second correction",
            "SELECT name FROM students ORDER BY student_id",
        ]),
        schema=db_schema,
        executor=SQLExecutor(db_path, max_rows=2),
        max_refinement_attempts=99,
        enable_explanation=False,
    )
    response = TestClient(create_app(pipeline=pipeline)).post(
        "/query", json={"question": QUESTION},
    )
    result = response.json()
    assert response.status_code == 200
    assert result["success"] and result["truncated"]
    assert result["rows"] == [["Alice"], ["Meera"]]
    assert result["attempts"] == 3


def test_validation_error_does_not_echo_user_input(db_schema, db_path):
    response = _client(db_schema, db_path).post(
        "/query", json={"question": ["private-test-marker"]},
    )
    assert response.status_code == 422
    assert "private-test-marker" not in response.text


def test_unexpected_failure_exposes_only_generic_error(db_schema, db_path):
    class FailingClient(FakeLLMClient):
        def complete(self, prompt):
            raise RuntimeError("/private/path private-test-marker")

    pipeline = QueryMindPipeline(
        client=FailingClient(), schema=db_schema, executor=SQLExecutor(db_path),
    )
    response = TestClient(create_app(pipeline=pipeline)).post(
        "/query", json={"question": QUESTION},
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal query error"}
