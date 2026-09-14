"""Unit tests for the FastAPI layer (app.py, PROJECT_CONTEXT.md section 22)."""

import pytest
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


def test_health(db_schema, db_path):
    response = _client(db_schema, db_path).get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "test.db" in body["database"]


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
    assert "keyword not allowed" in body["error"]