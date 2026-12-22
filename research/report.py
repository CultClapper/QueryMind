"""Summarize a complete or interrupted Batch 08B JSONL trace."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

from research.benchmark import ARMS, DATASET

LABELS = {"complete": "Complete schema", "bm25": "BM25", "hybrid": "Hybrid RAG", "full": "Full QueryMind"}


def show(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    dataset = DATASET.read_bytes()
    if records[0]["dataset_sha256"] != hashlib.sha256(dataset).hexdigest():
        raise ValueError("Trace does not match the frozen Chinook questions")
    cases = json.loads(dataset)
    outcomes = [record for record in records if record["kind"] == "outcome"]
    by_trial = {(r["question"], r["arm"], r["phase"]): r for r in outcomes}
    if len(by_trial) != len(outcomes):
        raise ValueError("Trace contains duplicated trials")
    direct = [record for record in outcomes if record["phase"] == "direct"]
    planned = sum(q["clarification"] is None for q in cases)
    ended = records[-1]
    status = ended.get("reason", ended["kind"]) if ended["kind"] in {"stop", "complete"} else "incomplete"
    print(f"Run status **{status}**. Direct trials recorded **{len(direct)}/{planned * len(ARMS)}**.\n")
    print("| Configuration | Recorded | Correct | Executed | Final accepted | Table recall | All tables | Median latency | Input / output tokens | Calls | Cases with repair / cycles |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arm in ARMS:
        rows = [r for r in direct if r["arm"] == arm]
        recall = f'{sum(r["covered"] for r in rows)}/{sum(r["required"] for r in rows)}'
        complete = sum(r["covered"] == r["required"] for r in rows)
        latency = f'{median(r["latency_ms"] for r in rows):.0f} ms' if rows else "—"
        input_tokens = sum(r["usage"]["prompt_tokens"] for r in rows)
        output_tokens = sum(r["usage"]["completion_tokens"] for r in rows)
        calls = sum(r["usage"]["llm_calls"] for r in rows)
        executed = sum(r["success"] or "semantic" in r["corrections"] for r in rows)
        accepted = sum(r["success"] for r in rows)
        corrected = sum(bool(r["corrections"]) for r in rows)
        cycles = sum(len(r["corrections"]) for r in rows)
        print(f'| {LABELS[arm]} | {len(rows)}/{planned} | {sum(r["correct"] for r in rows)} | {executed} | '
              f'{accepted} | {recall} | {complete} | {latency} | {input_tokens:,} / {output_tokens:,} | '
              f'{calls} | {corrected} / {cycles} |')

    def status_for(qid, arm):
        r = by_trial.get((qid, arm, "direct"))
        if r is None:
            return "Unrun"
        if r["correct"]:
            return "Correct after repair" if r["corrections"] else "Correct"
        if r["truncated"]:
            return "Truncated"
        if r["success"]:
            return "Wrong rows"
        return r["error"] or "Failed"

    print("\n| Case | Category | Complete schema | BM25 | Hybrid RAG | Full QueryMind |")
    print("| --- | --- | --- | --- | --- | --- |")
    for q in cases:
        if not q["clarification"]:
            statuses = " | ".join(status_for(q["id"], arm) for arm in ARMS)
            print(f'| {q["id"]} | {q["intent"]} | {statuses} |')

    print("\n| Ambiguous case | Configuration | Phase | Outcome | Latency | Input / output tokens | Calls |")
    print("| --- | --- | --- | --- | ---: | ---: | ---: |")
    for q in cases:
        if not q["clarification"]:
            continue
        for arm in ARMS:
            for phase in ("ambiguous", "resumed") if arm == "full" else ("ambiguous",):
                r = by_trial.get((q["id"], arm, phase))
                if r is None:
                    print(f'| {q["id"]} | {LABELS[arm]} | {phase} | Unrun | — | — | — |')
                    continue
                if phase == "resumed":
                    result = "Correct" if r["correct"] else (r["error"] or "Wrong rows")
                elif r["clarification_correct"]:
                    result = "Expected options"
                else:
                    result = r["error"] or ("Executed a guess" if r["success"] else "No valid clarification")
                usage = r["usage"]
                print(f'| {q["id"]} | {LABELS[arm]} | {phase} | {result} | {r["latency_ms"]:.0f} ms | '
                      f'{usage["prompt_tokens"]} / {usage["completion_tokens"]} | {usage["llm_calls"]} |')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    show(parser.parse_args().trace)
