"""Rank SQLite schema context with BM25, optional MiniLM, and FK paths."""

from __future__ import annotations

import math
import re
from collections import Counter, deque
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel, Field

from .embeddings import Embedder
from .schema import ColumnInfo, DatabaseSchema, ValueMatch
from .value_lookup import _QUOTED, lookup_values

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


_SPLIT_IDENTIFIER = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_WORDS = re.compile(r"[a-z0-9]+")
_COMMON_COLUMNS = {"id", "name", "title"}
_GENERIC_SAMPLE_TERMS = {"music", "store", "catalog"}
_MAX_SEEDS = 4
_MAX_TABLES = 8
_MAX_HOPS = 5
_RRF_K = 10
_MIN_COSINE = 0.42
_FILTER_MARKER = re.compile(r"\b(by|from|titled|named|called)\b", re.IGNORECASE)
_COUNT_SUBJECT = re.compile(
    r"^\s*(?:how many|what is the number of)\s+(.+?)\s+(?:does|do|did|has|have)\s+(.+?)"
    r"\s+(?:have|own(?:s|ed)?|provide[sd]?|release[sd]?|sell|sold|supply|supplied|produce[sd]?|make|made)\s*[?!.]*$",
    re.IGNORECASE,
)
_AGGREGATE_OF = re.compile(
    r"^\s*((?:(?:what (?:is|was)|show(?: me)?|calculate)\s+)?(?:the\s+)?"
    r"(?:total|sum|average|mean)\s+.+?)\s+(?:of|for)\s+(.+?)\s*[?!.]*$",
    re.IGNORECASE,
)
_SORT_PREFIX = re.compile(r"\b(?:order(?:ed)?|sort(?:ed)?|group(?:ed)?|rank(?:ed)?)\s*$", re.IGNORECASE)
_VALUE_STRENGTH = {"exact": 3, "case-insensitive": 2, "punctuation-normalized": 1}
_LABEL_TERMS = {"name", "title", "label"}
Mode = Literal["keyword", "semantic", "hybrid"]


class RetrievalTrace(BaseModel):
    """Per-question metadata and score signals safe for the API."""

    context: DatabaseSchema
    table_scores: dict[str, float]
    keyword_scores: dict[str, float]
    semantic_scores: dict[str, float]
    selection_reasons: dict[str, list[str]]
    fk_paths: list[list[str]]
    mode: Mode


class RetrievalResult(RetrievalTrace):
    """Internal retrieval result including local sample-value evidence."""

    column_scores: dict[str, dict[str, float]]
    matched_values: dict[str, dict[str, list]]
    expanded_tables: list[str]
    filter_scope: tuple[str, str, str] | None = Field(default=None, exclude=True)

    def public_trace(self) -> RetrievalTrace:
        schema = DatabaseSchema(tables={
            name: table.model_copy(update={"sample_values": {}, "value_matches": {}})
            for name, table in self.context.tables.items()
        })
        return RetrievalTrace(
            context=schema, table_scores=self.table_scores, keyword_scores=self.keyword_scores,
            semantic_scores=self.semantic_scores, selection_reasons=self.selection_reasons,
            fk_paths=self.fk_paths, mode=self.mode,
        )


def _tokens(text: str, *, split_identifiers: bool = True) -> list[str]:
    if split_identifiers:
        text = _SPLIT_IDENTIFIER.sub(" ", text)
    words = []
    for word in _WORDS.findall(text.lower()):
        if word in STOPWORDS or word.isdigit():
            continue
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
        words.append(word)
    return words


def _contains(words: set[str], expression: str) -> bool:
    terms = set(_tokens(expression))
    return bool(terms) and terms <= words


def _label(column: ColumnInfo) -> bool:
    return bool(set(_tokens(column.name)[-1:]) & _LABEL_TERMS)


def _matches(values: list, words: set[str], *, anchored: bool) -> list:
    matched = []
    for value in values:
        if not isinstance(value, str):
            continue
        tokens = set(_tokens(value, split_identifiers=False))
        if tokens and tokens <= words and (anchored or tokens - _GENERIC_SAMPLE_TERMS):
            matched.append(value)
    return matched


class SchemaRetriever:
    """Index the schema once and reuse its embeddings across requests."""

    def __init__(
        self, schema: DatabaseSchema, embedder: Embedder | None = None, *, db_path: Path | None = None,
    ) -> None:
        self.schema = schema
        self.embedder = embedder
        self.db_path = db_path
        self._vectors: list[list[float]] | None = None
        self._embedding_lock = Lock()
        self._documents: dict[str, Counter] = {}
        self._table_terms: dict[str, list[list[str]]] = {}
        self._semantic_documents: list[str] = []
        self._graph: dict[str, set[str]] = {name: set() for name in schema.tables}
        self._parents: dict[str, set[str]] = {name: set() for name in schema.tables}
        frequencies: Counter = Counter()
        for name, table in schema.tables.items():
            columns = [value for column in table.columns for value in (column.name, *column.synonyms)]
            self._table_terms[name] = [_tokens(term) for term in (name, *table.synonyms)]
            names = " ".join((name, *table.synonyms))
            document = Counter(_tokens(f"{names} {names} {' '.join(columns)}"))
            self._documents[name] = document
            frequencies.update(document.keys())
            identifiers = _SPLIT_IDENTIFIER.sub(" ", " ".join(columns))
            self._semantic_documents.append(f"{names}. {table.description} Fields: {identifiers}.")
            for fk in table.foreign_keys:
                if fk.table in schema.tables and fk.table != name:
                    self._parents[name].add(fk.table)
                    self._graph[name].add(fk.table)
                    self._graph[fk.table].add(name)
        schema_plurals = {word[:-1] + "ies" if word.endswith("y") else word + "s" for word in frequencies}
        self._non_entity_words = STOPWORDS | frequencies.keys() | schema_plurals
        n = len(self._documents)
        self._lengths = {name: sum(doc.values()) for name, doc in self._documents.items()}
        self._avg_length = sum(self._lengths.values()) / max(n, 1) or 1
        self._idf = {word: math.log(1 + (n - hits + 0.5) / (hits + 0.5))
                     for word, hits in frequencies.items()}

    def _bm25(self, name: str, words: set[str]) -> float:
        doc = self._documents[name]
        norm = 1.2 * (0.25 + 0.75 * self._lengths[name] / self._avg_length)
        return sum(self._idf[word] * (doc[word] * 2.2 / (doc[word] + norm))
                   for word in sorted(words & doc.keys()))

    def _semantic(self, question: str) -> dict[str, float]:
        if self.embedder is None or not self._semantic_documents:
            return {}
        with self._embedding_lock:
            if self._vectors is None:
                self._vectors = self.embedder.encode(self._semantic_documents)
            query, = self.embedder.encode([question])
        result = {}
        query_norm = math.hypot(*query)
        for name, vector in zip(self.schema.tables, self._vectors, strict=True):
            norm = query_norm * math.hypot(*vector)
            cosine = sum(a * b for a, b in zip(query, vector, strict=True)) / norm if norm else 0.0
            if cosine >= _MIN_COSINE:
                result[name] = cosine
        return result

    def _path(self, start: str, endpoints: set[str]) -> list[str]:
        pending = deque([[start]])
        seen = {start}
        while pending:
            path = pending.popleft()
            if path[-1] in endpoints:
                return path
            if len(path) <= _MAX_HOPS:
                for neighbor in sorted(self._graph[path[-1]] - seen):
                    seen.add(neighbor)
                    pending.append([*path, neighbor])
        return []

    def _output_tables(self, prefix: str) -> list[str]:
        words = _tokens(prefix)
        return [
            name for name, phrases in self._table_terms.items()
            if any(phrase and any(words[i:i + len(phrase)] == phrase for i in range(len(words)))
                   for phrase in phrases)
        ]

    def _aggregate_scope(self, question: str) -> tuple[str, str, str] | None:
        count = _COUNT_SUBJECT.fullmatch(question)
        match = count or _AGGREGATE_OF.fullmatch(question)
        if not match:
            return None
        prefix, qualifier = match.groups()
        names = self._output_tables(prefix)
        if not names and not count:
            terms = set(_tokens(prefix))
            names = [
                name for name, table in self.schema.tables.items()
                if any(
                    not column.primary_key
                    and any(affinity in column.type.upper() for affinity in ("INT", "REAL", "FLOAT", "DOUBLE", "NUMERIC", "DECIMAL"))
                    and any(_contains(terms, label) for label in (column.name, *column.synonyms))
                    for column in table.columns
                )
            ]
        if len(names) == 1:
            return names[0], "aggregate", qualifier
        return None

    def _filter_scope(self, question: str) -> tuple[str, str, str] | None:
        if aggregate := self._aggregate_scope(question):
            return aggregate
        quotes = list(_QUOTED.finditer(question))
        marker = next((candidate for candidate in _FILTER_MARKER.finditer(question)
                       if not any(quote.start() < candidate.start() < quote.end() for quote in quotes)), None)
        if marker is None:
            return None
        prefix = question[:marker.start()]
        kind = marker.group().lower()
        if kind == "by" and _SORT_PREFIX.search(prefix):
            return None
        names = self._output_tables(prefix)
        qualifier = question[marker.end():].strip()
        if len(names) == 1 and qualifier:
            return names[0], kind, qualifier
        return None

    def _related_parents(self, output: str) -> dict[str, int]:
        """Identify named outgoing FK ancestors and their distance from the output."""
        pending = deque([(output, 0)])
        seen = {output}
        candidates = {}
        while pending:
            table, depth = pending.popleft()
            if depth and any(_label(column) for column in self.schema.tables[table].columns):
                candidates[table] = depth
            if depth < _MAX_HOPS:
                for parent in sorted(self._parents[table] - seen):
                    seen.add(parent)
                    pending.append((parent, depth + 1))
        return candidates

    def _scope_values(
        self, output: str, kind: str, qualifier: str, live: dict[str, dict[str, list[ValueMatch]]],
    ) -> dict[str, dict[str, list[ValueMatch]]]:
        named = kind in {"titled", "named", "called"}
        label_columns = {column.name for column in self.schema.tables[output].columns if _label(column)}
        folded_qualifier = qualifier.casefold()
        scoped = {}
        for name, columns in live.items():
            if name != output and (named or not self._path(name, {output})):
                continue
            found = {}
            for column, matches in columns.items():
                if named and column not in label_columns:
                    continue
                evidence = [match for match in matches if match.mention.casefold() in folded_qualifier]
                if evidence:
                    found[column] = evidence
            if found:
                scoped[name] = found
        if kind == "from" and any(
            match.kind != "punctuation-normalized"
            for column, values in scoped.get(output, {}).items() if column not in label_columns
            for match in values
        ):
            # A direct origin attribute suffices when no related entity is named.
            qualifier_words = set(_tokens(qualifier))
            return {
                name: columns for name, columns in scoped.items()
                if name == output or any(phrase and set(phrase) <= qualifier_words for phrase in self._table_terms[name])
            }
        return scoped

    def retrieve(self, question: str, min_score: float = 0.0, *, mode: Mode = "hybrid") -> RetrievalResult:
        words = set(_tokens(question))
        # Also recognize compact spellings such as invoiceline and unitprice
        # when a known identifier itself supplies the split.
        compact = set(_WORDS.findall(question.lower()))
        for name, table in self.schema.tables.items():
            for identifier in (name, *(column.name for column in table.columns)):
                parts = _tokens(identifier)
                if len(parts) > 1 and "".join(parts) in compact:
                    words.update(parts)

        value_words = words | {
            value.lower() for word in words for value in VALUE_ALIASES.get(word, ())
        }
        reasons: dict[str, list[str]] = {}
        keyword: dict[str, float] = {}
        column_scores: dict[str, dict[str, float]] = {}
        matches: dict[str, dict[str, list]] = {}
        table_anchors = {
            name for name, table in self.schema.tables.items()
            if any(_contains(words, expression) for expression in (name, *table.synonyms))
        }
        for name, table in self.schema.tables.items():
            table_reasons = []
            direct = _contains(words, name)
            alias = any(_contains(words, phrase) for phrase in table.synonyms)
            if direct:
                table_reasons.append("table identifier")
            if alias:
                table_reasons.append("schema synonym")
            columns = {}
            found_values = {}
            discriminative = False
            for column in table.columns:
                terms = set(_tokens(column.name))
                exact = bool(terms) and terms <= words
                alias_column = any(_contains(words, phrase) for phrase in column.synonyms)
                found = _matches(table.sample_values.get(column.name, []), value_words, anchored=name in table_anchors)
                if found:
                    found_values[column.name] = found
                columns[column.name] = float(exact or alias_column) + float(bool(found))
                anchor_key = "id" in terms and any(
                    anchor != name and set(_tokens(anchor)) == terms - {"id"}
                    for anchor in table_anchors
                )
                discriminative |= alias_column or (exact and bool(terms - _COMMON_COLUMNS) and not anchor_key)
            if discriminative:
                table_reasons.append("column match")
            if found_values:
                table_reasons.append("sample value match")
            if table_reasons:
                score = self._bm25(name, words) + 3 * direct + 2 * alias + 2 * bool(found_values)
                keyword[name] = score
            reasons[name] = table_reasons
            column_scores[name] = columns
            matches[name] = found_values

        live_matches = {}
        scope = None
        hint = None
        value_scores = {}
        if self.db_path is not None and mode != "semantic":
            scope = self._filter_scope(question)
            related = self._related_parents(scope[0]) if scope and scope[1] in {"by", "aggregate"} else {}
            live_matches = lookup_values(
                self.db_path, self.schema, question, keyword,
                schema_signal=any(set(evidence) - {"sample value match"} for evidence in reasons.values()),
                excluded=self._non_entity_words, related=related,
            )
            if scope:
                output, kind, qualifier = scope
                scoped = self._scope_values(output, kind, qualifier, live_matches)
                if kind == "aggregate" and not any(
                    name != output or any(
                        column.name in columns and not _label(column)
                        for column in self.schema.tables[name].columns
                    )
                    for name, columns in scoped.items()
                ):
                    scope = None
                else:
                    live_matches = scoped
            if scope:
                reasons[output].append("requested output entity")
                if kind == "by" and related and not live_matches and table_anchors <= {output}:
                    if set(_tokens(qualifier)) - self._non_entity_words:
                        deepest = max(related.values())
                        endpoints = [name for name, depth in related.items() if depth == deepest]
                        if len(endpoints) == 1:
                            hint = endpoints[0]
            for name, columns in live_matches.items():
                reasons[name].append("database value match")
                value_scores[name] = max(_VALUE_STRENGTH[value.kind]
                                         for values in columns.values() for value in values)
                for column, values in columns.items():
                    quality = ", ".join(dict.fromkeys(value.kind for value in values))
                    reasons[name].append(f"filter candidate: {column} ({quality})")
                    column_scores[name][column] += 1
                    matched = matches[name].setdefault(column, [])
                    matched.extend(match.value for match in values if match.value not in matched)

        semantic = self._semantic(question) if words and mode != "keyword" else {}
        if mode == "semantic":
            keyword = {}
            reasons = {name: [] for name in reasons}
        # Select at most one semantic-only expansion when clear lexical
        # evidence already defines the entities in the question.
        if keyword and semantic:
            extra = sorted((name for name in semantic if name not in keyword and name not in value_scores),
                           key=lambda name: (-semantic[name], name))
            admit = extra[:1] if not table_anchors and extra and semantic[extra[0]] >= 0.50 else []
            semantic = {name: score for name, score in semantic.items() if name in keyword or name in value_scores or name in admit}

        merged: Counter = Counter()
        for signal in (keyword, semantic):
            for rank, name in enumerate(sorted(signal, key=lambda n: (-signal[n], n)), 1):
                merged[name] += 1 / (_RRF_K + rank)
        for name, strength in value_scores.items():
            # Equal-quality values receive equal evidence even if one table sorts first.
            rank = 1 + sum(other > strength for other in value_scores.values())
            merged[name] += 1 / (_RRF_K + rank)
        ranked = [name for name in sorted(merged, key=lambda n: (-merged[n], -keyword.get(n, 0), n))
                  if merged[name] > min_score]
        if scope and scope[0] in ranked:
            output = scope[0]
            candidates = [name for name in ranked if name in value_scores and name != output]
            lexical = [
                name for name in ranked if name != output and (
                    name in table_anchors or "column match" in reasons[name]
                )
            ]
            seeds = list(dict.fromkeys([output, *candidates, *lexical]))[:_MAX_SEEDS]
            if hint and hint not in seeds and len(seeds) < _MAX_SEEDS and min_score <= 0:
                seeds.append(hint)
                reasons[hint].append("possible related filter (value unverified)")
        else:
            strong = [name for name in ranked if value_scores.get(name, 0) >= 2]
            # Keep the leading lexical/semantic result and reserve remaining room for verified values.
            seeds = list(dict.fromkeys([*ranked[:1], *strong, *ranked]))[:_MAX_SEEDS]
        retained = dict.fromkeys(seeds)
        connected: set[str] = set()
        paths: list[list[str]] = []
        bridges: list[str] = []
        for seed in seeds:
            if seed in connected:
                continue
            endpoints = {scope[0]} if scope and scope[0] in connected else connected
            path = self._path(seed, endpoints)
            additions = [name for name in path if name not in retained]
            if path and len(retained) + len(additions) <= _MAX_TABLES:
                paths.append(path)
                connected.update(path)
                retained.update(dict.fromkeys(additions))
                bridges.extend(additions)
            connected.add(seed)

        # Only retain FK relationships supported by the chosen tables. Keep
        # both endpoint columns, even if the question did not name them.
        join_columns: dict[str, set[str]] = {name: set() for name in retained}
        fks = {}
        for name in retained:
            fks[name] = [fk for fk in self.schema.tables[name].foreign_keys if fk.table in retained]
            for fk in fks[name]:
                join_columns[name].add(fk.from_column)
                join_columns[fk.table].add(fk.column)
        tables = {}
        for name in retained:
            table = self.schema.tables[name]
            cols = [
                column for column in table.columns
                if column_scores[name][column.name] > 0 or column.primary_key
                or column.name in join_columns[name]
                or _label(column)
            ]
            tables[name] = table.model_copy(update={
                "columns": cols, "foreign_keys": fks[name],
                "value_matches": live_matches.get(name, {}),
                "sample_values": {c.name: table.sample_values[c.name]
                                  for c in cols if c.name in table.sample_values},
            })
        for name in semantic:
            reasons[name].append("semantic similarity")
        for name in bridges:
            reasons[name] = ["foreign-key bridge"]
        return RetrievalResult(
            context=DatabaseSchema(tables=tables),
            table_scores={name: round(merged[name], 6) if name not in bridges else 0.0 for name in tables},
            keyword_scores={name: round(keyword[name], 6) for name in tables if name in keyword},
            semantic_scores={name: round(semantic[name], 6) for name in tables if name in semantic},
            selection_reasons={name: reasons[name] for name in tables},
            fk_paths=paths, expanded_tables=bridges, filter_scope=scope,
            column_scores={name: column_scores[name] for name in tables},
            matched_values={name: matches[name] for name in tables},
            mode=("hybrid" if self.embedder is not None else "keyword") if mode == "hybrid" else mode,
        )


def retrieve(question: str, schema: DatabaseSchema, min_score: float = 0.0) -> RetrievalResult:
    """Convenience entry point for callers without a persistent index."""
    return SchemaRetriever(schema).retrieve(question, min_score, mode="keyword")


def main() -> None:
    from .config import settings
    from .schema import extract_schema, format_schema

    index = SchemaRetriever(extract_schema(settings.database_path))
    result = index.retrieve("Show tracks by genre.")
    print(format_schema(result.context))
    print(result.selection_reasons)


if __name__ == "__main__":
    main()
