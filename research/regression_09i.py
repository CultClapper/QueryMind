"""Run the five Batch 09I questions once on each configured free-tier provider."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from research.regression_09g import (
    CASES, FIXTURE_SHA, MAX_CORRECTIONS, PACE_SECONDS, ROW_CAP, make_witness, references, run,
)
from src.config import CHINOOK_PATH, settings

_BASELINE = Path(__file__).with_name("chinook_09g_results.jsonl")
_TOTAL_QUERY = "SELECT COUNT(TrackId) FROM Track"


def focus_plan():
    """Reuse reference IDs for comparable scoring, with Q13 for the total count."""
    expected = references(CHINOOK_PATH)
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as conn:
        total = conn.execute(_TOTAL_QUERY).fetchall()
    if total != [(3503,)]:
        raise ValueError("Unexpected unfiltered reference count")
    return [
        (5, CASES[4][0], expected[4]),
        (8, CASES[7][0], expected[7]),
        (1, "List songs by AC/DC.", expected[0]),
        (13, "How many songs are there?", total),
        (4, CASES[3][0], expected[3]),
    ]


def check_baseline():
    with _BASELINE.open(encoding="utf-8") as trace:
        baseline = json.loads(trace.readline())
    configuration = {
        "models": {"groq": settings.groq_model, "gemini": settings.gemini_model},
        "fixture_sha256": FIXTURE_SHA, "row_cap": ROW_CAP, "pacing_seconds": PACE_SECONDS,
        "max_corrections": MAX_CORRECTIONS, "provider_timeout_seconds": settings.llm_timeout_seconds,
    }
    if any(baseline[key] != value for key, value in configuration.items()):
        raise SystemExit("The current provider or evaluation settings differ from Batch 09G.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-free-tier", action="store_true", help="Use the previously confirmed free-tier accounts")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    plan = focus_plan()
    if not args.live_free_tier:
        with TemporaryDirectory() as directory:
            make_witness(Path(directory))
        print("Verified references (rows):", [(index, len(rows)) for index, _, rows in plan])
        print("Metallica:", plan[1][2][0][0], "Total songs:", plan[3][2][0][0])
        return
    if args.output is None:
        parser.error("--output is required for a live run")
    check_baseline()
    with args.output.open("x", encoding="utf-8") as output:
        run(output, ("groq", "gemini"), plan=plan)


if __name__ == "__main__":
    main()
