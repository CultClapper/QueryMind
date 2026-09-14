"""Schema retrieval for QueryMind.

Selects the most relevant subset of a database schema for a
natural-language question, turning the full semantic schema into a
compact, question-specific context (see PROJECT_CONTEXT.md section 4).

Signals used (simple and dependency-free):

- table name overlap with question words
- column name overlap with question words
- sample-value overlap, with basic stemming and a small alias table
  (e.g. "female" -> stored value "F")
- foreign-key neighbor expansion: when a table is relevant, its
  FK-connected tables are added so joins stay possible

Retained columns are the scored ones plus primary keys, foreign-key
columns and "name"-like columns. The last is a pragmatic heuristic:
entity-listing questions such as "Which students own dogs?" need the
entity's name column even though the word "name" never appears in the
question. Without it the model would be forced to hallucinate columns,
the most common Text-to-SQL failure mode.

Scores are heuristic relevance indicators, not probabilities.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from .schema import DatabaseSchema, TableSchema

# Words that carry no schema-relevance signal in a question.
STOPWORDS = frozenset(
    {
        "a", "an", "the", "of", "for", "and", "or", "in", "on", "at", "to",
        "with", "by", "as", "than", "that", "this", "these", "those", "from",
        "over", "under", "between", "among", "within", "without",
        "how", "many", "much", "which", "what", "who", "whose", "whom",
        "where", "when", "why", "do", "does", "did", "is", "are", "was",
        "were", "be", "show", "list", "give", "me", "all", "any", "some",
        "most", "more", "less", "own", "owns", "owned", "owning", "have",
        "has", "having", "there", "their", "please", "can", "could", "would",
        "will", "tell", "find", "get", "it", "its", "we", "you", "they",
        "he", "she", "them", "us", "i", "not", "no", "yes", "each", "every",
        "also", "only", "just", "about", "like",
    }
)

# Question word -> stored values it may refer to. Kept deliberately tiny;
# this is an extension point for learned value mapping later.
VALUE_ALIASES = {
    "female": ("F",),
    "woman": ("F",),
    "women": ("F",),
    "girl": ("F",),
    "girls": ("F",),
    "male": ("M",),
    "man": ("M",),
    "men": ("M",),
    "boy": ("M",),
    "boys": ("M",),
}


class RetrievalResult(BaseModel):
    """The schema context selected for a question, plus scoring detail."""

    context: DatabaseSchema
    table_scores: dict[str, float]
    column_scores: dict[str, dict[str, float]]
    matched_values: dict[str, dict[str, list]]
    expanded_tables: list[str]


def _normalize_word(word: str) -> str:
    """Lowercase and apply a minimal plural/stem normalization."""
    word = word.lower()
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 1:
        return word[:-1]
    return word


def _question_tokens(question: str) -> set[str]:
    """Normalized, stopword-free tokens of a question."""
    words = re.findall(r"[a-z0-9]+", question.lower())
    return {_normalize_word(w) for w in words if w not in STOPWORDS}


def _name_tokens(name: str) -> set[str]:
    """Normalized tokens of a table or column identifier."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    return {_normalize_word(w) for w in words if w not in STOPWORDS}


def _expand(token: str) -> set[str]:
    """A question token plus any stored values it may alias."""
    expanded = {token}
    for alias in VALUE_ALIASES.get(token, ()):
        expanded.add(_normalize_word(alias))
    return expanded


def _value_tokens(value: object) -> set[str]:
    """Normalized tokens of a stored sample value."""
    return {_normalize_word(w) for w in re.findall(r"[a-z0-9]+", str(value).lower())}


def _name_score(name: str, question_tokens: set[str]) -> float:
    """Fraction of identifier tokens that appear in the question."""
    tokens = _name_tokens(name)
    if not tokens:
        return 0.0
    return len(tokens & question_tokens) / len(tokens)


def _find_value_matches(question_tokens: set[str], values: list) -> list:
    """Sample values whose normalized tokens overlap the question."""
    matched = []
    for value in values:
        if value is None:
            continue
        value_tokens = _value_tokens(value)
        if not value_tokens:
            continue
        for token in question_tokens:
            if _expand(token) & value_tokens:
                matched.append(value)
                break
    return matched


def _reverse_foreign_keys(tables: dict[str, TableSchema]) -> dict[str, set[str]]:
    """Map referenced table -> tables whose foreign keys point to it."""
    reverse: dict[str, set[str]] = {}
    for table_name, table in tables.items():
        for fk in table.foreign_keys:
            reverse.setdefault(fk.table, set()).add(table_name)
    return reverse


def _fk_neighbors(
    table_name: str,
    tables: dict[str, TableSchema],
    reverse: dict[str, set[str]],
) -> set[str]:
    """Tables directly connected to ``table_name`` via foreign keys."""
    neighbors = {fk.table for fk in tables[table_name].foreign_keys}
    neighbors |= reverse.get(table_name, set())
    return neighbors


def _fk_columns(table_name: str, tables: dict[str, TableSchema]) -> set[str]:
    """Columns of a table that participate in any foreign key."""
    columns = {fk.from_column for fk in tables[table_name].foreign_keys}
    for other_name, other in tables.items():
        for fk in other.foreign_keys:
            if fk.table == table_name:
                columns.add(fk.column)
    return columns


def _is_name_like(column_name: str) -> bool:
    """True for columns that name an entity (name, pet_name, ...)."""
    return column_name == "name" or column_name.endswith("_name")


def retrieve(
    question: str,
    schema: DatabaseSchema,
    min_score: float = 0.0,
) -> RetrievalResult:
    """Select the schema context most relevant to a question.

    Args:
        question: The natural-language question.
        schema: The full semantic schema (see src.schema.extract_schema).
        min_score: Tables whose score is at or below this threshold are
            dropped (default 0.0 keeps every table with any signal).

    Returns:
        A RetrievalResult with the filtered schema (tables ranked by
        relevance, relationships restricted to retained tables) plus
        per-table/column scores, matched sample values, and the tables
        added via foreign-key expansion.
    """
    question_tokens = _question_tokens(question)
    if not question_tokens or not schema.tables:
        return RetrievalResult(
            context=DatabaseSchema(tables={}),
            table_scores={},
            column_scores={},
            matched_values={},
            expanded_tables=[],
        )

    tables = schema.tables

    # 1. Score tables and columns; record matched sample values.
    table_scores: dict[str, float] = {}
    column_scores: dict[str, dict[str, float]] = {}
    matched_values: dict[str, dict[str, list]] = {}
    for table_name, table in tables.items():
        name_score = _name_score(table_name, question_tokens)
        columns: dict[str, float] = {}
        matches: dict[str, list] = {}
        for column in table.columns:
            column_name_score = _name_score(column.name, question_tokens)
            found = _find_value_matches(
                question_tokens, table.sample_values.get(column.name, [])
            )
            if found:
                matches[column.name] = found
            columns[column.name] = column_name_score + (1.0 if found else 0.0)
        table_scores[table_name] = name_score + (1.0 if matches else 0.0)
        column_scores[table_name] = columns
        matched_values[table_name] = matches

    # 2. Retain tables above the threshold, then expand via foreign keys.
    retained = {name for name, score in table_scores.items() if score > min_score}
    reverse = _reverse_foreign_keys(tables)
    expanded_tables: list[str] = []
    for table_name in sorted(retained, key=table_scores.get, reverse=True):
        for neighbor in _fk_neighbors(table_name, tables, reverse):
            if neighbor not in retained:
                retained.add(neighbor)
                expanded_tables.append(neighbor)
                table_scores[neighbor] = max(
                    table_scores[neighbor], 0.5 * table_scores[table_name]
                )

    # 3. Build the filtered schema.
    filtered: dict[str, TableSchema] = {}
    for table_name in sorted(retained, key=table_scores.get, reverse=True):
        table = tables[table_name]
        fk_columns = _fk_columns(table_name, tables)
        kept_columns = [
            column
            for column in table.columns
            if column_scores[table_name][column.name] > 0.0
            or column.primary_key
            or column.name in fk_columns
            or _is_name_like(column.name)
        ]
        kept_fks = [fk for fk in table.foreign_keys if fk.table in retained]
        filtered[table_name] = TableSchema(
            columns=kept_columns,
            foreign_keys=kept_fks,
            sample_values={
                column.name: table.sample_values[column.name]
                for column in kept_columns
                if column.name in table.sample_values
            },
        )

    return RetrievalResult(
        context=DatabaseSchema(tables=filtered),
        table_scores={name: table_scores[name] for name in filtered},
        column_scores={name: column_scores[name] for name in filtered},
        matched_values={name: matched_values[name] for name in filtered},
        expanded_tables=expanded_tables,
    )


def main() -> None:
    """Retrieve schema context for an example question and print it."""
    from .config import settings
    from .schema import extract_schema, format_schema

    question = "How many female students own dogs?"
    schema = extract_schema(settings.database_path)
    result = retrieve(question, schema)
    print(f"Question: {question}\n")
    print(format_schema(result.context))
    print("Table scores:", result.table_scores)
    print("Matched values:", result.matched_values)
    print("Expanded tables:", result.expanded_tables)


if __name__ == "__main__":
    main()