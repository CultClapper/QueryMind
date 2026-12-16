"""Unit tests for src.prompts."""

from src.prompts import (
    GENERATION_TEMPLATE,
    PROMPTS_DIR,
    build_correction_prompt,
    build_explanation_prompt,
    build_generation_prompt,
    build_reflection_prompt,
)
from src.schema import DatabaseSchema

CANONICAL = "How many female students own dogs?"


def test_prompt_contains_question(db_schema):
    prompt = build_generation_prompt(CANONICAL, db_schema)
    assert CANONICAL in prompt


def test_prompt_contains_schema_context(db_schema):
    prompt = build_generation_prompt(CANONICAL, db_schema)
    assert "Table: students" in prompt
    assert "values: F, M" in prompt
    assert "student_pets.student_id -> students.student_id" in prompt


def test_prompt_contains_dialect(db_schema):
    assert "SQLite" in build_generation_prompt(CANONICAL, db_schema)
    assert "PostgreSQL" in build_generation_prompt(
        CANONICAL, db_schema, dialect="PostgreSQL"
    )


def test_prompt_contains_strict_rules(db_schema):
    prompt = build_generation_prompt(CANONICAL, db_schema)
    assert "Use only the supplied schema" in prompt
    assert "Use the listed foreign-key relationships" in prompt
    assert "Do not modify the database" in prompt
    assert "Return the SQL query only" in prompt


def test_schema_appears_before_question(db_schema):
    prompt = build_generation_prompt(CANONICAL, db_schema)
    assert prompt.index("Schema:") < prompt.index(f"Question:\n{CANONICAL}")


def test_empty_schema_context_renders():
    prompt = build_generation_prompt(CANONICAL, DatabaseSchema(tables={}))
    assert "Schema:" in prompt
    assert CANONICAL in prompt


def test_question_with_braces_renders(db_schema):
    question = "Show me {all} pets"
    prompt = build_generation_prompt(question, db_schema)
    assert question in prompt


def test_custom_template(tmp_path, db_schema):
    template = tmp_path / "custom.txt"
    template.write_text(
        "Dialect: {dialect}\nSchema:\n{schema}\nQ: {question}\n",
        encoding="utf-8",
    )
    prompt = build_generation_prompt(CANONICAL, db_schema, template_path=template)
    assert prompt.startswith("Dialect: SQLite")
    assert "Table: students" in prompt
    assert prompt.endswith(f"Q: {CANONICAL}\n")


def test_real_template_has_all_placeholders():
    text = (PROMPTS_DIR / GENERATION_TEMPLATE).read_text(encoding="utf-8")
    for placeholder in ("{dialect}", "{schema}", "{question}"):
        assert placeholder in text


def test_reflection_prompt_contains_context(db_schema):
    prompt = build_reflection_prompt(
        CANONICAL, db_schema, "SELECT 1", "no such table: x"
    )
    assert "no such table: x" in prompt
    assert "SELECT 1" in prompt
    assert "Table: students" in prompt
    assert "Do not generate SQL yet" in prompt


def test_correction_prompt_contains_context(db_schema):
    prompt = build_correction_prompt(
        CANONICAL, db_schema, "SELECT 1", "boom", "wrong table"
    )
    assert "wrong table" in prompt
    assert "boom" in prompt
    assert "SELECT 1" in prompt
    assert "Return one corrected SELECT query only" in prompt


def test_explanation_prompt_contains_context():
    prompt = build_explanation_prompt(CANONICAL, "SELECT 1", ["count(*)"])
    assert CANONICAL in prompt
    assert "SELECT 1" in prompt
    assert "count(*)" in prompt
    assert "Do not repeat the SQL code itself" in prompt

def test_inserted_placeholder_text_is_rendered_once(db_schema):
    db_schema.tables["students"].sample_values["gender"] = ["{question}"]
    prompt = build_generation_prompt("private example", db_schema)
    assert prompt.count("private example") == 1
    assert "values: {question}" in prompt
