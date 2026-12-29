"""Focused, conservative semantic checks and stateless clarification."""

from __future__ import annotations

import re

from pydantic import BaseModel

from .query_guidance import AVERAGE_REQUEST, COUNT_REQUEST
from .retrieval import RetrievalResult
from .schema import DatabaseSchema
from .semantic_filters import filter_issues
from .sql_validator import sql_tokens

_GROUP = re.compile(r"\b(?:per|for each|grouped by)\b")
_TOP = re.compile(r"\b(?:top|bottom)\s+(\d{1,4}|one|two|three|four|five|six|seven|eight|nine|ten)\b")
_RANK_CHOICES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_METRIC = re.compile(r"\b(?:revenue|units?|amount|spend(?:ing)?|orders?|invoices?|receipts?|purchases?|tracks counted|count|price|duration|play count|alphabetically|by name|by date)\b")

ISSUE_GUIDANCE = {
    "incomplete_value_normalization": "The comparison misses the verified value. Use the supplied spelling if available; otherwise fold case and apply the same separator normalization to both operands. Preserve the output and joins.",
    "constant_false_filter": "Replace the unconditional false predicate with the requested database filter. Let the database determine whether it matches rows.",
    "missing_requested_filter": "Apply the requested value filter to the appropriate entity or column. Keep the requested output and join it to the filtering entity if needed.",
    "wrong_filter_column": "Apply the requested value to the intended entity column. Use the retrieval roles and value candidates; a matching title on the output is not a substitute for filtering a related entity.",
    "missing_entity_relationship": "Connect the filtered entity to the requested output through the supplied foreign keys. Include intermediate tables and key comparisons where needed.",

    "expected_count": "The question asks for a count. Return the requested count rather than individual rows.",
    "expected_average": "The question asks for an average. Compute the requested mean.",
    "expected_grouping": "Return an aggregate for each requested group rather than a single overall total.",
    "missing_rank_order": "The question requests ranked results. Order them by the requested metric.",
    "too_many_ranked_rows": "Limit the result to the explicitly requested number of ranked rows.",
    "wrong_revenue_grain": "Use line-item revenue at track or artist grain, following the InvoiceLine definition.",
}


class ClarificationOption(BaseModel):
    id: str
    label: str


class Clarification(BaseModel):
    prompt: str
    options: list[ClarificationOption]


def clarification_for(question: str, schema: DatabaseSchema) -> Clarification | None:
    """Ask only about known Chinook metrics that yield materially different answers."""
    text = question.casefold()
    if _METRIC.search(text):
        return None
    ranking = r"\b(?:top|best|most popular|popular|favorite)\b"
    if not re.search(ranking, text):
        return None
    if {"Track", "InvoiceLine"} <= schema.tables.keys() and re.search(
        r"\b(?:tracks?|songs?|artists?|performers?|genres?|albums?)\b", text,
    ):
        options = [
            ClarificationOption(id="units_sold", label="Rank by units sold (sum of InvoiceLine.Quantity)"),
            ClarificationOption(id="item_revenue", label="Rank by line-item revenue (sum of InvoiceLine.UnitPrice × Quantity)"),
        ]
        return Clarification(prompt="Which sales measure should define the ranking?", options=options)
    if {"Customer", "Invoice"} <= schema.tables.keys() and re.search(r"\b(?:customers?|buyers?|clients?)\b", text):
        options = [
            ClarificationOption(id="customer_spend", label="Rank by total customer spending (sum of Invoice.Total)"),
            ClarificationOption(id="receipt_count", label="Rank by number of purchase receipts"),
        ]
        return Clarification(prompt="How should customers be ranked?", options=options)
    return None


def semantic_issues(
    question: str, sql: str, row_count: int, truncated: bool, schema: DatabaseSchema,
    *, retrieval: RetrievalResult | None = None, database_schema: DatabaseSchema | None = None,
) -> list[str]:
    """Flag observable mismatches, without attempting to prove SQL correctness."""
    question = question.casefold()
    tokens = list(sql_tokens(sql))
    words = {token.upper() for token in tokens if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", token)}
    functions = {
        token.upper() for token, following in zip(tokens, tokens[1:])
        if following == "(" and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", token)
    }
    issues = []
    if COUNT_REQUEST.search(question) and not functions & {"COUNT", "SUM", "TOTAL"}:
        issues.append("expected_count")
    if AVERAGE_REQUEST.search(question) and not functions & {"AVG", "SUM", "TOTAL"}:
        issues.append("expected_average")
    if (
        _GROUP.search(question) and row_count == 1 and functions & {"AVG", "COUNT", "SUM", "TOTAL"}
        and not words & {"GROUP", "OVER", "DISTINCT"}
        and sum(token.upper() == "SELECT" for token in tokens) == 1
    ):
        issues.append("expected_grouping")
    if match := _TOP.search(question):
        n = int(match[1]) if match[1].isdigit() else _RANK_CHOICES[match[1]]
        if "ORDER" not in words:
            issues.append("missing_rank_order")
        if row_count > n or (truncated and row_count >= n):
            issues.append("too_many_ranked_rows")
    identifiers = {token.strip('`"[]').upper() for token in tokens if not token.startswith("'")}
    if (
        {"InvoiceLine", "Invoice"} <= schema.tables.keys()
        and re.search(r"\brevenue\b", question)
        and re.search(r"\b(?:per|by)\s+(?:track|artist|song|performer)s?\b", question)
        and {"INVOICE", "TOTAL"} <= identifiers
        and not {"UNITPRICE", "QUANTITY"} <= identifiers
    ):
        issues.append("wrong_revenue_grain")
    return [*issues, *filter_issues(question, tokens, database_schema or schema, retrieval)]
