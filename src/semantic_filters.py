"""Conservative predicate checks over tokens from an executed SQLite query."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from .retrieval import RetrievalResult, _label
from .schema import DatabaseSchema
from .value_lookup import _stored_key, normalization_key, normalization_values

_END = frozenset("GROUP HAVING ORDER LIMIT WINDOW UNION INTERSECT EXCEPT".split())
_SOURCE_END = _END | {"WHERE"}
_ALIAS_END = _SOURCE_END | frozenset("JOIN ON USING NATURAL LEFT RIGHT FULL INNER OUTER CROSS INDEXED NOT".split())
_COMPLEX = frozenset("CASE FILTER OVER UNION INTERSECT EXCEPT BETWEEN".split())
_SET_OPS = {"UNION", "INTERSECT", "EXCEPT"}
_TRUE = {("1",), ("TRUE",), ("1", "=", "1"), ("0", "=", "0")}
_FALSE = {("0",), ("FALSE",), ("1", "=", "0"), ("0", "=", "1")}
_IDENTIFIER = re.compile(r"(?:[A-Za-z_][A-Za-z_0-9]*|\[[^\]]+\]|\x60(?:[^\x60]|\x60\x60)+\x60|\"(?:[^\"]|\"\")+\")\Z")
_EMPTY_REQUEST = re.compile(r"\b(?:zero rows|empty result|schema only)\b", re.IGNORECASE)


def _top(tokens: list[str]) -> Iterator[int]:
    depth = 0
    for index, token in enumerate(tokens):
        if token == ")":
            depth -= 1
        if depth == 0:
            yield index
        if token == "(":
            depth += 1


def _unparen(tokens: list[str]) -> list[str]:
    for _ in range(16):
        if not tokens or tokens[0] != "(" or tokens[-1] != ")" or list(_top(tokens)) != [0, len(tokens) - 1]:
            break
        tokens = tokens[1:-1]
    return tokens


def _parts(tokens: list[str], separator: str) -> list[list[str]]:
    result = []
    start = 0
    for index in _top(tokens):
        if tokens[index].upper() == separator:
            result.append(tokens[start:index])
            start = index + 1
    return [*result, tokens[start:]]


def _constant(tokens: list[str]) -> tuple[str, ...]:
    atom = tuple(token.upper() for token in tokens)
    if len(atom) == 4 and atom[1:3] == ("=", "="):
        return atom[:2] + atom[3:]
    return atom


def _always_false(tokens: list[str], *, false_keyword: bool) -> bool:
    def false_atom(part: list[str]) -> bool:
        atom = _constant(_unparen(part))
        return atom in _FALSE and (atom != ("FALSE",) or false_keyword)

    tokens = _unparen(tokens)
    if false_atom(tokens):
        return True
    if {"BETWEEN", "CASE"} & {token.upper() for token in tokens}:
        return False
    # Prove only a top-level false conjunction, or a disjunction of false atoms.
    branches = _parts(tokens, "OR")
    if len(branches) > 1:
        return all(false_atom(branch) for branch in branches)
    return any(false_atom(part) for part in _parts(tokens, "AND"))


def _name(token: str) -> str | None:
    if not _IDENTIFIER.fullmatch(token):
        return None
    if token[0] in '`"[':
        return token[1:-1].replace(token[0] * 2, token[0]).casefold()
    return token.casefold()


def _sources(
    tokens: list[str], top: list[int], schema: DatabaseSchema,
) -> tuple[dict[str, str], dict[str, set[str]]] | None:
    fields = {name.casefold(): {c.name.casefold() for c in table.columns}
              for name, table in schema.tables.items()}
    sources = {}
    active = False
    for index in top:
        word = tokens[index].upper()
        if word == "FROM":
            active = True
        elif word in _SOURCE_END:
            active = False
        if not active or word not in {"FROM", "JOIN", ","}:
            continue
        start = index + 1
        if tokens[start:start + 2] in (["main", "."], ["MAIN", "."]):
            start += 2
        if start >= len(tokens) or (name := _name(tokens[start])) not in fields:
            return None
        following = tokens[start + 1:start + 3]
        alias = name
        if following and following[0].upper() == "AS":
            alias = _name(following[1]) if len(following) == 2 else None
        elif following and following[0].upper() not in _ALIAS_END:
            alias = _name(following[0]) or name
        if alias is None or alias in sources:
            return None
        sources[alias] = name
    return sources, fields


def _reference(
    tokens: list[str], sources: dict[str, str], fields: dict[str, set[str]],
) -> tuple[str, str] | None:
    tokens = _unparen(tokens)
    if len(tokens) == 3 and tokens[1] == ".":
        table = sources.get(_name(tokens[0]))
        column = _name(tokens[2])
        return (table, column) if table and column else None
    if len(tokens) != 1 or (column := _name(tokens[0])) is None:
        return None
    candidates = list(sources.values())
    if len(candidates) != 1:
        candidates = [table for table in candidates if column in fields[table]]
    return (candidates[0], column) if len(candidates) == 1 else None


def _predicates(tokens: list[str], top: list[int]) -> Iterator[list[str]]:
    for position, index in enumerate(top):
        word = tokens[index].upper()
        if word not in {"WHERE", "ON", "HAVING"}:
            continue
        ends = _END | {";"}
        if word == "ON":
            ends |= {"WHERE", "JOIN", "LEFT", "RIGHT", "FULL", "INNER", "CROSS", "NATURAL", ","}
        stop = next((end for end in top[position + 1:] if tokens[end].upper() in ends), len(tokens))
        yield tokens[index + 1:stop]


def _connected(graph: dict[str, set[str]], start: str, target: str) -> bool:
    pending = [start]
    seen = {start}
    while pending:
        table = pending.pop()
        if table == target:
            return True
        unseen = graph[table] - seen
        pending.extend(unseen)
        seen.update(unseen)
    return False


def _literal(tokens: list[str]) -> str | None:
    tokens = _unparen(tokens)
    if len(tokens) == 1 and tokens[0].startswith("'") and tokens[0].endswith("'"):
        return tokens[0][1:-1].replace("''", "'")
    return None


_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_ASCII_UPPER = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _value_expression(
    tokens: list[str], stored: str, sources: dict[str, str], fields: dict[str, set[str]],
    depth: int = 0,
) -> tuple[tuple[str, str], str] | None:
    """Evaluate a small set of SQLite text operations on already retrieved evidence."""
    tokens = _unparen(tokens)
    if len(tokens) > 2 and tokens[-2].upper() == "COLLATE" and tokens[-1].upper() in {"BINARY", "NOCASE", "RTRIM"}:
        tokens = tokens[:-2]
    if reference := _reference(tokens, sources, fields):
        return reference, stored
    if depth >= 12 or len(tokens) < 4 or tokens[1] != "(" or tokens[-1] != ")":
        return None
    name = tokens[0].upper()
    if name not in {"LOWER", "UPPER", "REPLACE", "TRIM"}:
        return None
    args = _parts(tokens[2:-1], ",")
    if len(args) != (3 if name == "REPLACE" else 1):
        return None
    result = _value_expression(args[0], stored, sources, fields, depth + 1)
    if result is None:
        return None
    reference, value = result
    if name == "REPLACE":
        old, new = _literal(args[1]), _literal(args[2])
        if not old or new is None or len(new) > 32:
            return None
        value = value.replace(old, new)
    elif name == "TRIM":
        value = value.strip(" ")
    else:
        value = value.translate(_ASCII_LOWER if name == "LOWER" else _ASCII_UPPER)
    return (reference, value) if len(value) <= 256 else None


def _equality(tokens: list[str]) -> list[list[str]]:
    parts = _parts(_unparen(tokens), "=")
    return [parts[0], parts[2]] if len(parts) == 3 and not parts[1] else parts


def _misses_normalized_value(
    predicates: list[list[str]], schema: DatabaseSchema, qualifier: str,
    sources: dict[str, str], fields: dict[str, set[str]],
) -> bool:
    groups = normalization_values(schema)
    if len(groups) != 1:
        return False
    mention, spellings = next(iter(groups.items()))
    if len(spellings) != 1 or mention not in qualifier.casefold():
        return False
    stored = next(iter(spellings))
    key = normalization_key(mention)
    candidates = {
        (name.casefold(), column.casefold())
        for name, table in schema.tables.items() for column, matches in table.value_matches.items()
        if any(match.mention.casefold() == mention and match.value == stored for match in matches)
    }

    def branch_misses(branch: list[str]) -> bool:
        parts = _equality(branch)
        if len(parts) != 2:
            return False
        for expression, literal in (parts, parts[::-1]):
            value = _literal(literal)
            if value is None or normalization_key(value) != key:
                continue
            result = _value_expression(expression, stored, sources, fields)
            if result and result[0] in candidates:
                # Uncollated function calls use binary comparison. A bare
                # column may instead have a case-insensitive or RTRIM collation.
                expr = _unparen(expression)
                if len(expr) > 2 and expr[1] == "(" and not any(t.upper() == "COLLATE" for t in expr):
                    return result[1] != value
                return result[1].casefold().rstrip(" ") != value.casefold().rstrip(" ")
        return False

    for predicate in predicates:
        top = _unparen(predicate)
        # Unknown or viable OR branches prevent proof of a mismatch.
        conjuncts = [top] if len(_parts(top, "OR")) > 1 else _parts(top, "AND")
        if any(all(branch_misses(branch) for branch in _parts(_unparen(part), "OR")) for part in conjuncts):
            return True
    return False


def _linked_filters(
    tokens: list[str], top: list[int], words: list[str],
    schema: DatabaseSchema, retrieval: RetrievalResult,
) -> list[str]:
    scope = retrieval.filter_scope
    if scope is None or words.count("SELECT") != 1 or (
        _COMPLEX | {"WITH", "LEFT", "RIGHT", "FULL"}
    ) & set(words):
        return []
    output, kind, qualifier = scope
    context = retrieval.context
    allowed = {
        (table.casefold(), column.casefold())
        for table, info in context.tables.items() for column, matches in info.value_matches.items() if matches
    }
    verified = bool(allowed)
    unverified = any(
        "possible related filter (value unverified)" in labels
        for labels in retrieval.selection_reasons.values()
    )
    if not (verified or unverified or kind in {"titled", "named", "called"}):
        return []
    if not (parsed := _sources(tokens, top, schema)):
        return []
    sources, fields = parsed
    predicates = list(_predicates(tokens, top))
    if any(
        match.kind == "punctuation-normalized"
        for table in context.tables.values() for matches in table.value_matches.values() for match in matches
    ) and _misses_normalized_value(predicates, context, qualifier, sources, fields):
        return ["incomplete_value_normalization"]
    output_key = output.casefold()
    endpoints = {
        path[0].casefold() if path[-1] == output else path[-1].casefold()
        for path in retrieval.fk_paths if path[0] == output or path[-1] == output
    }
    indirect = {
        path[0].casefold() if path[-1] == output else path[-1].casefold()
        for path in retrieval.fk_paths if len(path) > 2 and (path[0] == output or path[-1] == output)
    }
    primary_keys = {
        (name.casefold(), column.name.casefold())
        for name, table in schema.tables.items() for column in table.columns if column.primary_key
    }

    graph: dict[str, set[str]] = defaultdict(set)
    comparisons = []
    for predicate in predicates:
        if len(_parts(_unparen(predicate), "OR")) > 1:
            return []
        for part in _parts(_unparen(predicate), "AND"):
            part = _unparen(part)
            constant = _constant(part)
            if constant in _TRUE and (constant != ("TRUE",) or all("true" not in cols for cols in fields.values())):
                continue
            split = _equality(part)
            equality = len(split) == 2
            if not equality:
                split = _parts(part, "LIKE")
            if len(split) != 2:
                return []
            left, right = split
            a = _reference(left, sources, fields)
            b = _reference(right, sources, fields)
            if a and b:
                if not equality or a[0] == b[0]:
                    return []
                # Equating endpoint primary keys cannot replace a known intermediate path.
                if a in primary_keys and b in primary_keys and output_key in {a[0], b[0]} and {a[0], b[0]} & indirect:
                    continue
                graph[a[0]].add(b[0])
                graph[b[0]].add(a[0])
                continue
            reference, literal = (a, right) if a else (b, left)
            literal = _unparen(literal)
            if reference is None or len(literal) != 1 or not literal[0].startswith("'"):
                return []
            comparisons.append((reference, _stored_key(literal[0][1:-1].replace("''", "'"))))
    if not comparisons:
        return ["missing_requested_filter"] if output_key in sources.values() else []
    if not verified:
        return []

    accepted_values = {
        _stored_key(text)
        for info in context.tables.values() for matches in info.value_matches.values()
        for match in matches for text in (match.mention, match.value) if text
    }
    accepted_values.add(_stored_key(qualifier.strip().strip(".?!").strip('\"\'')))
    if kind in {"by", "aggregate"} and any(
        _label(column) and any(match.kind != "punctuation-normalized" for match in table.value_matches.get(column.name, []))
        for name, table in context.tables.items() if name != output for column in table.columns
    ):
        local_labels = {column.name.casefold() for column in context.tables[output].columns if _label(column)}
        allowed -= {(output_key, column) for column in local_labels}

    matched = [field for field, value in comparisons if value and value in accepted_values]
    usable = [field for field in matched if field in allowed]
    if matched and not usable:
        return ["wrong_filter_column"]
    if {"USING", "NATURAL"} & set(words):
        return []
    if any(table in endpoints and not _connected(graph, output_key, table) for table, _ in usable):
        return ["missing_entity_relationship"]
    return []


def filter_issues(
    question: str, tokens: list[str], schema: DatabaseSchema, retrieval: RetrievalResult | None,
) -> list[str]:
    """Inspect clear contradictions and abstain on uncertain SQL structure."""
    if len(tokens) > 4096 or not tokens or tokens[0].upper() == "EXPLAIN":
        return []
    if retrieval is None or retrieval.filter_scope is None:
        if not any(token.upper() == "WHERE" for token in tokens):
            return []
    words = [token.upper() for token in tokens]
    top = list(_top(tokens))
    if "WHERE" in words and not _SET_OPS & {words[i] for i in top} and not _EMPTY_REQUEST.search(question):
        false_keyword = (
            "FALSE" in words and sum(_name(token) == "false" for token in tokens) == 1
            and all(c.name.casefold() != "false" for t in schema.tables.values() for c in t.columns)
        )
        for position, index in enumerate(top):
            if words[index] == "WHERE":
                stop = next((i for i in top[position + 1:] if words[i] in _END or words[i] == ";"), len(tokens))
                if _always_false(tokens[index + 1:stop], false_keyword=false_keyword):
                    return ["constant_false_filter"]
    return _linked_filters(tokens, top, words, schema, retrieval) if retrieval else []
