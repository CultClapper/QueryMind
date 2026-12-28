"""G-SQL-inspired prompt hints drawn from the question and retrieved schema."""

import re
from collections.abc import Mapping

from .intent import IntentPrediction
from .schema import DatabaseSchema

COUNT_REQUEST = re.compile(r"\b(?:how many|counts?|number of)\b")
AVERAGE_REQUEST = re.compile(r"\b(?:average|mean)\b")
_AGGREGATE = re.compile(r"\b(?:sum|total|revenue|spend(?:ing)?|units sold)\b")
_GROUP = re.compile(r"\b(?:group(?:ed)? by|breakdown|per|each|every)\b")
_RANK = re.compile(r"\b(top|bottom|rank(?:ing)?|most|fewest|highest|lowest|longest|shortest|cheapest)\b")
_COMPARE = re.compile(r"\b(compare|comparison|versus|difference|side-by-side|percentage change|more .{1,45} than)\b")


def query_guidance(
    question: str, prediction: IntentPrediction, schema: DatabaseSchema, *,
    selection_reasons: Mapping[str, list[str]] | None = None,
) -> list[str]:
    """Return advisory hints, without constructing or executing SQL."""
    text = question.casefold()
    label = prediction.label if not prediction.advisory else None
    ranking = bool(_RANK.search(text)) or (label == "ranking" and bool(re.search(r"\b(order|sort|best|worst)\b", text)))
    aggregate = bool(COUNT_REQUEST.search(text) or AVERAGE_REQUEST.search(text) or _AGGREGATE.search(text)) or label in {"aggregation", "grouped_analysis"}
    reasons = (selection_reasons or {}).values()
    scoped_filter = (
        any("requested output entity" in labels for labels in reasons)
        and any("database value match" in labels or "possible related filter (value unverified)" in labels
                for labels in reasons)
    )
    grouped = (aggregate and bool(_GROUP.search(text))) or (
        not scoped_filter and (label == "grouped_analysis" or (aggregate and bool(re.search(r"\bby\b", text))))
    )
    compare = bool(_COMPARE.search(text)) or label == "comparison"

    hints = []
    if aggregate:
        hints.append("Aggregate at the requested grain. Count distinct entity keys only if joins duplicate entities.")
    if grouped:
        hints.append("GROUP BY any requested dimensions; use HAVING for aggregate filters.")
    if ranking:
        hints.append("ORDER BY the requested metric and direction; use LIMIT for a requested top or bottom N.")
    if compare:
        hints.append("Apply the same measure and filters to both sides and label each side.")
    if {"Invoice", "InvoiceLine"} <= schema.tables.keys() and re.search(r"\b(revenue|sales|spending)\b", text):
        hints.append("Use the schema's receipt or line-item revenue definition at its matching grain.")
    return hints
