"""Prompt construction for QueryMind.

Builds the LLM prompts from templates kept in ``prompts/`` so prompt
text stays outside business logic (see PROJECT_CONTEXT.md sections 5,
10 and 33). Prompts are explicit, short, schema-grounded,
dialect-specific and output-constrained; generation, reflection,
correction and explanation get separate prompts when reliability
matters.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .config import PROJECT_ROOT
from .schema import DatabaseSchema, format_schema

PROMPTS_DIR = PROJECT_ROOT / "prompts"
GENERATION_TEMPLATE = "generate_sql.txt"
REFLECTION_TEMPLATE = "reflect_error.txt"
CORRECTION_TEMPLATE = "correct_sql.txt"
EXPLANATION_TEMPLATE = "explain_sql.txt"


@lru_cache(maxsize=None)
def _load_template(template_path: Path) -> str:
    """Read a prompt template file (cached for repeated calls)."""
    return template_path.read_text(encoding="utf-8")


def _render(template_path: Path | str, **values: str) -> str:
    """Fill {placeholders} in a template via manual replacement.

    Manual replacement (not str.format) so braces in questions, schema
    values or SQL can never break rendering.
    """
    text = _load_template(Path(template_path))
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def build_generation_prompt(
    question: str,
    schema_context: DatabaseSchema,
    dialect: str = "SQLite",
    template_path: Path | str | None = None,
) -> str:
    """Build the SQL generation prompt for a question.

    Args:
        question: The natural-language question.
        schema_context: The retrieved semantic schema context (see
            src.retrieval.retrieve).
        dialect: The target SQL dialect (defaults to SQLite).
        template_path: Override the template file (mainly for tests).

    Returns:
        The rendered prompt: system instructions, strict output rules,
        the formatted schema context, and the question.
    """
    template = template_path or PROMPTS_DIR / GENERATION_TEMPLATE
    return _render(
        template,
        dialect=dialect,
        schema=format_schema(schema_context),
        question=question,
    )


def build_reflection_prompt(
    question: str,
    schema_context: DatabaseSchema,
    sql: str,
    error: str,
    dialect: str = "SQLite",
    template_path: Path | str | None = None,
) -> str:
    """Build the error-reflection prompt (identify the cause, no SQL)."""
    template = template_path or PROMPTS_DIR / REFLECTION_TEMPLATE
    return _render(
        template,
        dialect=dialect,
        schema=format_schema(schema_context),
        question=question,
        sql=sql,
        error=error,
    )


def build_correction_prompt(
    question: str,
    schema_context: DatabaseSchema,
    sql: str,
    error: str,
    reason: str,
    dialect: str = "SQLite",
    template_path: Path | str | None = None,
) -> str:
    """Build the correction prompt (return one corrected SELECT only)."""
    template = template_path or PROMPTS_DIR / CORRECTION_TEMPLATE
    return _render(
        template,
        dialect=dialect,
        schema=format_schema(schema_context),
        question=question,
        sql=sql,
        error=error,
        reason=reason,
    )


def build_explanation_prompt(
    question: str,
    sql: str,
    columns: list[str] | None = None,
    dialect: str = "SQLite",
    template_path: Path | str | None = None,
) -> str:
    """Build the SQL explanation prompt (plain language, no SQL)."""
    template = template_path or PROMPTS_DIR / EXPLANATION_TEMPLATE
    rendered_columns = ", ".join(columns) if columns else "(none)"
    return _render(
        template,
        dialect=dialect,
        question=question,
        sql=sql,
        columns=rendered_columns,
    )


def main() -> None:
    """Print the generation prompt for an example question."""
    from .config import settings
    from .retrieval import retrieve
    from .schema import extract_schema

    question = "How many female students own dogs?"
    schema = extract_schema(settings.database_path)
    context = retrieve(question, schema).context
    print(build_generation_prompt(question, context))


if __name__ == "__main__":
    main()