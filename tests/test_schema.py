"""Unit tests for src.schema.

The fixture database is defined in conftest.py and built in a temporary
directory so the tests run independently of create_db.py.
"""

import pytest

from src.config import settings
from src.schema import extract_schema, format_schema


def test_discovers_all_tables(db_path):
    schema = extract_schema(db_path)
    assert set(schema.tables) == {
        "students",
        "pets",
        "student_pets",
        "log_entries",
        "empty_table",
    }


def test_discovers_all_columns(db_path):
    schema = extract_schema(db_path)
    students = schema.tables["students"]
    assert [c.name for c in students.columns] == [
        "student_id",
        "name",
        "gender",
        "department",
    ]
    assert [c.type for c in students.columns] == ["INTEGER", "TEXT", "TEXT", "TEXT"]


def test_detects_primary_keys(db_path):
    schema = extract_schema(db_path)
    students = {c.name: c for c in schema.tables["students"].columns}
    assert students["student_id"].primary_key is True
    assert students["name"].primary_key is False
    # Composite primary key on the junction table.
    junction = {c.name: c for c in schema.tables["student_pets"].columns}
    assert junction["student_id"].primary_key is True
    assert junction["pet_id"].primary_key is True


def test_detects_foreign_keys(db_path):
    schema = extract_schema(db_path)
    junction = schema.tables["student_pets"]
    fks = {(fk.table, fk.column, fk.from_column) for fk in junction.foreign_keys}
    assert ("students", "student_id", "student_id") in fks
    assert ("pets", "pet_id", "pet_id") in fks
    assert schema.tables["students"].foreign_keys == []


def test_extracts_sample_values(db_path):
    schema = extract_schema(db_path)
    students = schema.tables["students"]
    # Ordered by frequency: F appears 3 times, M twice.
    assert students.sample_values["gender"] == ["F", "M"]
    assert students.sample_values["department"] == ["Computer Science", "Mechanical"]
    assert schema.tables["pets"].sample_values["pet_type"] == ["dog", "cat"]


def test_skips_high_cardinality_columns(db_path):
    schema = extract_schema(db_path)
    assert "message" not in schema.tables["log_entries"].sample_values


def test_caps_sample_values(db_path):
    schema = extract_schema(db_path, max_sample_values=1)
    assert schema.tables["students"].sample_values["gender"] == ["F"]


def test_empty_table_has_no_sample_values(db_path):
    schema = extract_schema(db_path)
    assert schema.tables["empty_table"].sample_values == {}


def test_format_schema(db_path):
    text = format_schema(extract_schema(db_path))
    assert "Table: students" in text
    assert "- student_id INTEGER PRIMARY KEY" in text
    assert "  values: F, M" in text
    assert "Relationships:" in text
    assert "student_pets.student_id -> students.student_id" in text
    assert "student_pets.pet_id -> pets.pet_id" in text


def test_missing_database_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_schema(tmp_path / "nope.db")


def test_extract_real_sample_db():
    if not settings.database_path.exists():
        pytest.skip("database/sample.db has not been created; run python create_db.py")
    schema = extract_schema(settings.database_path)
    assert set(schema.tables) == {"students", "pets", "student_pets"}