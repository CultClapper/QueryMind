"""Summarize Batch 09G and check relevant extra columns locally."""

import argparse
from contextlib import closing
from itertools import permutations
import json
from pathlib import Path
import sqlite3
from statistics import mean, median

from research.regression_09g import ARTIST_TRACKS, CASES, ROW_CAP, references, rows_match
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.sql_validator import UnsafeQueryError

# Secondary check permits only independently verified columns alongside the
# requested names. The strict, pre-run score stays in the original trace.
_TRACK_FIELDS = "SELECT t.Name, t.TrackId, a.Title, ar.Name, t.AlbumId, t.Milliseconds"
_EXTENDED = {
    **{index: (_TRACK_FIELDS + ARTIST_TRACKS, CASES[index - 1][2]) for index in (1, 2, 3, 5)},
    6: (_TRACK_FIELDS + " FROM Track t LEFT JOIN Album a ON t.AlbumId=a.AlbumId "
        "LEFT JOIN Artist ar ON a.ArtistId=ar.ArtistId WHERE t.Name=?", ("Iron Maiden",)),
    7: ("SELECT a.Title, a.AlbumId, ar.Name FROM Album a JOIN Artist ar ON a.ArtistId=ar.ArtistId "
        "WHERE ar.Name=?", ("AC/DC",)),
    11: ("SELECT FirstName, LastName, Country, CustomerId, FirstName || ' ' || LastName "
         "FROM Customer WHERE Country=?", ("Germany",)),
}


def extended_match(executor, sql, index, gold):
    if sql is None or "[redacted]" in sql or index not in gold:
        return False
    try:
        execution = executor.execute(sql)
    except UnsafeQueryError:
        return False
    expected = gold[index]
    if not execution.success or execution.truncated or len(execution.rows) != len(expected):
        return False
    width = len(execution.columns)
    if not 1 <= width <= len(expected[0]):
        return False
    for columns in permutations(range(len(expected[0])), width):
        required = (
            ({0, 1} <= set(columns) or 4 in columns) if index == 11 else 0 in columns
        )
        if required and rows_match(execution.rows, [tuple(row[i] for i in columns) for row in expected], False, 0):
            return True
    return False


def average(values, fn=mean):
    return round(fn(values), 2) if values else None


def summarize(path):
    references(CHINOOK_PATH)
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as conn:
        gold = {index: conn.execute(sql, args).fetchall() for index, (sql, args) in _EXTENDED.items()}
    executor = SQLExecutor(CHINOOK_PATH, max_rows=ROW_CAP, timeout_seconds=10)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    outcomes = [row for row in rows if row["kind"] == "outcome"]
    for row in outcomes:
        index = int(row["id"][1:])
        row["verified_first"] = (
            None if row["first_correct"] is None else
            row["first_correct"] or extended_match(executor, row["initial_sql"], index, gold)
        )
        row["verified_final"] = (
            None if row["final_correct"] is None else
            row["final_correct"] or extended_match(executor, row["final_sql"], index, gold)
        )
    providers = {}
    for name in rows[0]["models"]:
        attempts = [row for row in outcomes if row["provider"] == name]
        scored = [row for row in attempts if row["verified_final"] is not None]
        repaired = [row for row in scored if row["correction_attempts"]]
        calls = [call for row in attempts for call in row["usage"]["provider_calls"]]
        aggregate = dict(
            attempted=len(attempts), scored=len(scored),
            first_executed=sum(row["first_executed"] for row in scored),
            final_executed=sum(row["final_executed"] for row in scored),
            first_correct=sum(bool(row["verified_first"]) for row in scored),
            final_correct=sum(bool(row["verified_final"]) for row in scored),
            strict_first=sum(bool(row["first_correct"]) for row in scored),
            strict_final=sum(bool(row["final_correct"]) for row in scored),
            refined=len(repaired), correctly_refined=sum(bool(row["verified_final"]) for row in repaired),
            unresolved=[row["id"] for row in scored if not row["verified_final"]],
            provider_failures=[(row["id"], row["failure"]) for row in attempts if row["verified_final"] is None],
            mean_wall_ms=average([row["latency_ms"] for row in scored]),
            median_wall_ms=average([row["latency_ms"] for row in scored], median),
            mean_unpaced_ms=average([row["unpaced_ms"] for row in scored]),
            median_unpaced_ms=average([row["unpaced_ms"] for row in scored], median),
            llm_calls=sum(row["usage"]["llm_calls"] for row in attempts),
            http_attempts=sum(call["http_attempts"] for call in calls),
        )
        for metric in ("prompt_tokens", "completion_tokens"):
            reported = [call["usage"][metric] for call in calls if call["usage"][metric] is not None]
            aggregate[metric] = dict(total=sum(reported) if reported else None, reported_calls=len(reported),
                                     average_per_reporting_call=average(reported),
                                     average_per_attempt=round(sum(reported) / len(attempts), 2)
                                     if attempts and len(reported) == len(calls) else None)
        providers[name] = aggregate
    return dict(settings=rows[0], status=rows[-1]["kind"], providers=providers, outcomes=outcomes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.trace), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
