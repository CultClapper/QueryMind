"""Unit tests for src.retrieval."""

import pytest

from src.config import settings
from src.retrieval import retrieve
from src.schema import extract_schema, format_schema

CANONICAL = "How many female students own dogs?"


def test_retrieves_relevant_tables(db_schema):
    result = retrieve(CANONICAL, db_schema)
    assert set(result.context.tables) == {"students", "pets", "student_pets"}


def test_relevant_columns_retained(db_schema):
    result = retrieve(CANONICAL, db_schema)
    tables = result.context.tables
    assert {c.name for c in tables["students"].columns} == {
        "student_id",
        "gender",
        "name",
    }
    assert {c.name for c in tables["pets"].columns} == {
        "pet_id",
        "pet_type",
        "pet_name",
    }
    assert {c.name for c in tables["student_pets"].columns} == {
        "student_id",
        "pet_id",
    }


def test_matched_values_recorded(db_schema):
    result = retrieve(CANONICAL, db_schema)
    assert result.matched_values["students"]["gender"] == ["F"]
    assert result.matched_values["pets"]["pet_type"] == ["dog"]


def test_table_scores_ranked(db_schema):
    result = retrieve(CANONICAL, db_schema)
    scores = result.table_scores
    assert scores["students"] > scores["pets"] > scores["student_pets"]


def test_fk_expansion_adds_join_tables(db_schema):
    result = retrieve("List all students", db_schema)
    assert set(result.context.tables) == {"students", "student_pets", "pets"}
    assert "pets" in result.expanded_tables
    assert {"pet_id"} <= {c.name for c in result.context.tables["pets"].columns}


def test_no_match_returns_empty_schema(db_schema):
    result = retrieve("What is the meaning of life?", db_schema)
    assert result.context.tables == {}
    assert result.table_scores == {}


def test_empty_question_returns_empty_schema(db_schema):
    result = retrieve("", db_schema)
    assert result.context.tables == {}


def test_case_and_punctuation_insensitive(db_schema):
    result = retrieve("how many FEMALE students own dogs?", db_schema)
    assert set(result.context.tables) == {"students", "pets", "student_pets"}
    assert result.matched_values["students"]["gender"] == ["F"]


def test_column_name_overlap(db_schema):
    result = retrieve("Show student names", db_schema)
    assert {c.name for c in result.context.tables["students"].columns} == {
        "student_id",
        "name",
    }


def test_name_like_column_heuristic(db_schema):
    # "name" never appears in the question, yet the answer needs it.
    result = retrieve("Which students own dogs?", db_schema)
    assert "name" in {c.name for c in result.context.tables["students"].columns}


def test_multi_word_value_match(db_schema):
    result = retrieve("Show pets owned by Computer Science students", db_schema)
    students = result.context.tables["students"]
    assert "department" in {c.name for c in students.columns}
    assert result.matched_values["students"]["department"] == ["Computer Science"]


def test_relationships_filtered_to_retained_tables(db_schema):
    result = retrieve("Which students own dogs?", db_schema)
    for table in result.context.tables.values():
        assert all(fk.table in result.context.tables for fk in table.foreign_keys)


def test_retrieved_schema_formats(db_schema):
    text = format_schema(retrieve(CANONICAL, db_schema).context)
    assert "Table: students" in text
    assert "  values: F, M" in text
    assert "student_pets.student_id -> students.student_id" in text


def test_retrieve_real_sample_db():
    if not settings.database_path.exists():
        pytest.skip("database/sample.db has not been created; run python create_db.py")
    schema = extract_schema(settings.database_path)
    result = retrieve(CANONICAL, schema)
    assert set(result.context.tables) == {"students", "pets", "student_pets"}
    assert result.matched_values["pets"]["pet_type"] == ["dog"]