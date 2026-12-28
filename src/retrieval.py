"""Rank SQLite schema context with BM25, optional MiniLM, and FK paths."""

from __future__ import annotations

import math
import re
from collections import Counter, deque
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel

from .embeddings import Embedder
from .schema import DatabaseSchema
from .value_lookup import lookup_values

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
        self._semantic_documents: list[str] = []
        self._graph: dict[str, set[str]] = {name: set() for name in schema.tables}
        frequencies: Counter = Counter()
        for name, table in schema.tables.items():
            columns = [value for column in table.columns for value in (column.name, *column.synonyms)]
            names = " ".join((name, *table.synonyms))
            document = Counter(_tokens(f"{names} {names} {' '.join(columns)}"))
            self._documents[name] = document
            frequencies.update(document.keys())
            identifiers = _SPLIT_IDENTIFIER.sub(" ", " ".join(columns))
            self._semantic_documents.append(f"{names}. {table.description} Fields: {identifiers}.")
            for fk in table.foreign_keys:
                if fk.table in schema.tables and fk.table != name:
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
        if self.db_path is not None and mode != "semantic":
            live_matches = lookup_values(
                self.db_path, self.schema, question, keyword,
                schema_signal=any(set(evidence) - {"sample value match"} for evidence in reasons.values()),
                excluded=self._non_entity_words,
            )
            for name, columns in live_matches.items():
                reasons[name].append("database value match")
                reliable = any(match.kind != "punctuation-normalized"
                               for values in columns.values() for match in values)
                keyword[name] = keyword.get(name, self._bm25(name, words)) + (
                    0 if matches[name] else 2 if reliable else 1
                )
                for column, values in columns.items():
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
            extra = sorted((name for name in semantic if name not in keyword),
                           key=lambda name: (-semantic[name], name))
            admit = extra[:1] if not table_anchors and extra and semantic[extra[0]] >= 0.50 else []
            semantic = {name: score for name, score in semantic.items() if name in keyword or name in admit}

        merged: Counter = Counter()
        for signal in (keyword, semantic):
            for rank, name in enumerate(sorted(signal, key=lambda n: (-signal[n], n)), 1):
                merged[name] += 1 / (_RRF_K + rank)
        seeds = [name for name in sorted(merged, key=lambda n: (-merged[n], -keyword.get(n, 0), n))
                 if merged[name] > min_score][:_MAX_SEEDS]
        retained = dict.fromkeys(seeds)
        connected: set[str] = set()
        paths: list[list[str]] = []
        bridges: list[str] = []
        for seed in seeds:
            if seed in connected:
                continue
            path = self._path(seed, connected)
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
                or _tokens(column.name)[-1:] in (["name"], ["title"])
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
            fk_paths=paths, expanded_tables=bridges,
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
