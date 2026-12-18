"""Semantic and execution revisions share a bounded, read-only flow."""

from fastapi.testclient import TestClient

from app import create_app
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.schema import extract_schema
from src.semantic import semantic_issues

QUESTION = "How many tracks are there?"
COUNT_SQL = "SELECT COUNT(*) FROM Track"


def pipeline(responses):
    client = FakeLLMClient(responses=responses)
    return QueryMindPipeline(
        client=client, executor=SQLExecutor(CHINOOK_PATH), enable_explanation=False,
        max_refinement_attempts=99,
    ), client


def test_executable_wrong_answer_triggers_one_semantic_review():
    app_pipeline, client = pipeline(["SELECT Name FROM Track", COUNT_SQL])
    result = app_pipeline.run(QUESTION)
    assert result.success and result.rows == [[3503]]
    assert result.review.status == "corrected"
    assert result.review.issues == ["expected_count"]
    assert result.review.corrections == ["semantic"]
    assert result.review.checks == 2 and result.attempts == 2
    assert len(client.calls) == 2 and "Semantic check:" in client.calls[-1]


def test_valid_count_avoids_unnecessary_review():
    app_pipeline, client = pipeline([COUNT_SQL])
    result = app_pipeline.run(QUESTION)
    assert result.success and result.review.status == "passed"
    assert result.review.corrections == [] and len(client.calls) == 1


def test_execution_then_semantic_use_shared_budget():
    app_pipeline, client = pipeline([
        "SELECT COUNT(*) FROM absent", "wrong table", "SELECT Name FROM Track",
        "SELECT Name FROM Track", COUNT_SQL,
    ])
    result = app_pipeline.run(QUESTION)
    assert not result.success and result.sql is None and result.rows is None
    assert result.review.status == "unresolved"
    assert result.review.corrections == ["execution", "semantic"]
    assert result.attempts == 3 and len(client.calls) == 4


def test_semantic_revision_is_authorized_and_uses_same_budget():
    app_pipeline, client = pipeline([
        "SELECT Name FROM Track", "SELECT name FROM sqlite_schema",
        "Use an authorized source", COUNT_SQL,
    ])
    result = app_pipeline.run(QUESTION)
    assert result.success and result.rows == [[3503]]
    assert result.review.corrections == ["semantic", "execution"]
    assert result.attempts == 3
    assert "sqlite_schema" not in client.calls[-1]


def test_grouping_ranking_and_revenue_flags_are_specific():
    schema = extract_schema(CHINOOK_PATH)
    assert semantic_issues(
        "Average track duration per genre", "SELECT AVG(Milliseconds) FROM Track", 1, False, schema,
    ) == ["expected_grouping"]
    assert semantic_issues(
        "Show the top two tracks", "SELECT Name FROM Track", 4, False, schema,
    ) == ["missing_rank_order", "too_many_ranked_rows"]
    assert semantic_issues(
        "Revenue per track", "SELECT Invoice.Total FROM Invoice JOIN InvoiceLine", 1, False, schema,
    ) == ["wrong_revenue_grain"]
    assert not semantic_issues(
        "How many tracks?", 'SELECT COUNT(*) AS "number" FROM Track', 1, False, schema,
    )
    assert semantic_issues(
        "How many tracks?", "SELECT 'COUNT(*)' FROM Track -- COUNT(*)", 1, False, schema,
    ) == ["expected_count"]


def test_clarification_choice_is_stateless_and_validated_before_sql():
    app_pipeline, fake = pipeline(["SELECT Name FROM Track ORDER BY TrackId LIMIT 3"])
    question = "Which are the top three tracks?"
    with TestClient(create_app(pipeline=app_pipeline)) as client:
        initial = client.post("/query", json={"question": question}).json()
        assert not initial["success"] and initial["sql"] is None and initial["rows"] is None
        assert initial["attempts"] == 0 and initial["model_usage"]["llm_calls"] == 0
        assert {option["id"] for option in initial["clarification"]["options"]} == {"units_sold", "item_revenue"}
        invalid = client.post("/query", json={"question": question, "clarification_choice": "unknown"}).json()
        assert invalid["clarification"] == initial["clarification"] and not fake.calls
        no_match = client.post("/query", json={"question": QUESTION, "clarification_choice": "units_sold"}).json()
        assert no_match["error"] and not fake.calls
        completed = client.post("/query", json={"question": question, "clarification_choice": "units_sold"}).json()
        assert completed["success"] and completed["question"] == question
        assert completed["clarification"] is None and len(fake.calls) == 1
        assert "InvoiceLine.Quantity" in fake.calls[0]
