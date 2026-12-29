"""Prompt construction for QueryMind.

Builds the LLM prompts from templates kept in ``prompts/`` so prompt
text stays outside business logic. Prompts are explicit, short, schema-grounded,
dialect-specific and output-constrained; generation, reflection,
correction and explanation get separate prompts when reliability
matters.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from .config import PROJECT_ROOT
from .schema import DatabaseSchema
from .value_lookup import normalization_values

PROMPTS_DIR = PROJECT_ROOT / "prompts"
GENERATION_TEMPLATE = "generate_sql.txt"
REFLECTION_TEMPLATE = "reflect_error.txt"
CORRECTION_TEMPLATE = "correct_sql.txt"
EXPLANATION_TEMPLATE = "explain_sql.txt"
SQL_RULES = "sql_rules.txt"


# Exact public labels from the pinned Chinook fixture. Everything else,
# including data from database overrides, is excluded unless it matches.
_CLOUD_SAMPLES = {
    "Genre": {"Name": frozenset({
        "Alternative", "Alternative & Punk", "Blues", "Bossa Nova", "Classical",
        "Comedy", "Drama", "Easy Listening", "Electronica/Dance", "Heavy Metal",
        "Hip Hop/Rap", "Jazz", "Latin", "Metal", "Opera", "Pop", "R&B/Soul",
        "Reggae", "Rock", "Rock And Roll", "Sci Fi & Fantasy", "Science Fiction",
        "Soundtrack", "TV Shows", "World",
    })},
    "MediaType": {"Name": frozenset({
        "AAC audio file", "MPEG audio file", "Protected AAC audio file",
        "Protected MPEG-4 video file", "Purchased AAC audio file",
    })},
}
_LIST_REQUEST = re.compile(r"^\s*(?:list|show|display)\b", re.IGNORECASE)
_CHAR_WIDTH = re.compile(r"^((?:N?VAR)?CHAR)\(\s*\d+\s*\)$", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def cloud_schema_context(schema: DatabaseSchema) -> DatabaseSchema:
    """Keep column hints and question text, with only allowlisted stored values."""
    tables = {}
    spellings = normalization_values(schema)
    for name, table in schema.tables.items():
        allowed_columns = _CLOUD_SAMPLES.get(name, {})
        samples = {}
        for column, allowed in allowed_columns.items():
            values = [
                value for value in table.sample_values.get(column, [])
                if isinstance(value, str) and value in allowed
            ]
            if values:
                samples[column] = values
        matches = {
            column: [
                match.model_copy(update={
                    "value": match.value if match.value in allowed_columns.get(column, ()) else None,
                    "ambiguous": match.ambiguous or len(spellings.get(match.mention.casefold(), ())) > 1,
                })
                for match in values
            ]
            for column, values in table.value_matches.items()
        }
        tables[name] = table.model_copy(update={"sample_values": samples, "value_matches": matches})
    return schema.model_copy(update={"tables": tables})


@lru_cache(maxsize=None)
def _load_template(template_path: Path) -> str:
    """Read a prompt template file (cached for repeated calls)."""
    return template_path.read_text(encoding="utf-8")


def _render(template_path: Path | str, **values: str) -> str:
    """Substitute template placeholders without reinterpreting inserted text."""
    text = _load_template(Path(template_path))
    return _PLACEHOLDER.sub(lambda match: values.get(match[1], match[0]), text)


def _prompt_schema(
    schema: DatabaseSchema,
    question: str,
    guidance: tuple[str, ...],
    selection_reasons: Mapping[str, list[str]] | None,
    *,
    diagnostic: bool = False,
) -> str:
    """Keep identifiers, roles and FK endpoints, consolidating repeated evidence."""
    reasons = selection_reasons or {}
    output = any("requested output entity" in labels for labels in reasons.values())
    compact_listing = not guidance and (output or len(schema.tables) == 1) and _LIST_REQUEST.match(question)
    lines = []
    relationships = []
    evidence: dict[tuple[str, str, str | None], list[str]] = {}
    normalize = False
    ambiguous = False
    spellings = normalization_values(schema) if not diagnostic else {}
    for name, table in schema.tables.items():
        labels = reasons.get(name, [])
        role = ""
        if "requested output entity" in labels:
            role = " [output]"
        elif "possible related filter (value unverified)" in labels:
            role = " [possible filter, unverified]"
        elif "foreign-key bridge" in labels:
            role = " [bridge]"
        if diagnostic:
            columns = ", ".join(column.name for column in table.columns)
        else:
            columns = ", ".join(
                f"{column.name} {_CHAR_WIDTH.sub(r'\1', column.type)}".rstrip()
                + (" PK" if column.primary_key else "") for column in table.columns
            )
        lines.append(f"Table: {name}{role} ({columns})")
        if table.description and not (diagnostic or compact_listing):
            lines.append(table.description)
        relationships.extend(f"{name}.{fk.from_column} -> {fk.table}.{fk.column}" for fk in table.foreign_keys)
        if diagnostic:
            continue
        for column in table.columns:
            qualified = f"{name}.{column.name}"
            matches = table.value_matches.get(column.name, [])
            samples = table.sample_values.get(column.name, [])
            if samples and not matches:
                lines.append(f"  {column.name} sample values: {', '.join(str(value) for value in samples)}")
            for match in matches:
                stored = match.value if match.value != match.mention else None
                evidence.setdefault((match.mention, match.kind, stored), []).append(qualified)
                if match.kind == "punctuation-normalized":
                    multiple = match.ambiguous or len(spellings.get(match.mention.casefold(), ())) > 1
                    ambiguous |= multiple
                    normalize |= not multiple and match.value is None
    if relationships:
        lines.extend(("Relationships:", *relationships))
    if evidence:
        for (mention, kind, stored), columns in evidence.items():
            spelling = f", stored {json.dumps(stored, ensure_ascii=False)}" if stored is not None else ""
            lines.append(f"question match {json.dumps(mention, ensure_ascii=False)} ({kind}){spelling}: {', '.join(columns)}")
        if normalize:
            lines.append(
                "For unambiguous matches with withheld spelling, normalize case and separators on both sides. "
                "Use nested REPLACE for separators (e.g. slash, space, dot, hyphen, underscore, apostrophe); LOWER alone leaves them."
            )
        if ambiguous:
            lines.append("Ambiguous normalized matches may denote different entities; do not merge them on normalized spelling alone.")
    return "\n".join(lines) or "(none)"


def _guidance_block(guidance: tuple[str, ...]) -> str:
    return "Guidance:\n" + "\n".join(dict.fromkeys(guidance)) + "\n\n" if guidance else ""


def build_generation_prompt(
    question: str,
    schema_context: DatabaseSchema,
    dialect: str = "SQLite",
    template_path: Path | str | None = None,
    *,
    guidance: tuple[str, ...] = (),
    selection_reasons: Mapping[str, list[str]] | None = None,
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
        schema=_prompt_schema(schema_context, question, guidance, selection_reasons),
        question=question,
        guidance=_guidance_block(guidance),
        rules=_load_template(PROMPTS_DIR / SQL_RULES).strip(),
    )


def build_reflection_prompt(
    question: str,
    schema_context: DatabaseSchema,
    sql: str,
    error: str,
    dialect: str = "SQLite",
    template_path: Path | str | None = None,
    *,
    selection_reasons: Mapping[str, list[str]] | None = None,
) -> str:
    """Build the error-reflection prompt (identify the cause, no SQL)."""
    template = template_path or PROMPTS_DIR / REFLECTION_TEMPLATE
    return _render(
        template,
        dialect=dialect,
        schema=_prompt_schema(schema_context, question, (), selection_reasons, diagnostic=True),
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
    *,
    semantic: bool = False,
    guidance: tuple[str, ...] = (),
    selection_reasons: Mapping[str, list[str]] | None = None,
) -> str:
    """Build the correction prompt (return one corrected SELECT only)."""
    template = template_path or PROMPTS_DIR / CORRECTION_TEMPLATE
    return _render(
        template,
        dialect=dialect,
        schema=_prompt_schema(schema_context, question, guidance, selection_reasons),
        guidance=_guidance_block(guidance),
        rules=_load_template(PROMPTS_DIR / SQL_RULES).strip(),
        question=question,
        sql=sql,
        error=error,
        reason=reason,
        task="Review and correct the" if semantic else "Correct the failed",
        feedback="Semantic check" if semantic else "Database error",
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

    question = "How many tracks are there?"
    schema = extract_schema(settings.database_path)
    context = retrieve(question, schema).context
    print(build_generation_prompt(question, context))


if __name__ == "__main__":
    main()
