"""Run the frozen Batch 08B benchmark without changing the application."""
import argparse
import hashlib
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from src.config import CHINOOK_PATH, PROJECT_ROOT, settings
from src.embeddings import MiniLMEmbedder
from src.evaluation import load_questions, results_match
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient, LLMError, create_client
from src.logging_utils import UsageTrackingClient
from src.pipeline import QueryMindPipeline, QueryMindResult
from src.retrieval import SchemaRetriever
from src.schema import extract_schema
from src.sql_generator import SQLGenerator
from src.sql_validator import UnsafeQueryError

DATASET = Path(__file__).with_name("chinook_questions.json")
ARMS = ("complete", "bm25", "hybrid", "full")
MODEL = "openai/gpt-oss-20b"
FIXTURE_SHA = "bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a"


def rows_match(actual, expected, ordered, abs_tol):
    if actual is None or len(actual) != len(expected):
        return False

    def equal(left, right):
        return len(left) == len(right) and all(
            math.isclose(a, b, rel_tol=0, abs_tol=abs_tol)
            if (abs_tol and type(a) in (int, float) and type(b) in (int, float))
            else type(a) is type(b) and a == b
            for a, b in zip(left, right)
        )

    if ordered:
        return all(equal(a, b) for a, b in zip(actual, expected))
    if abs_tol:
        raise ValueError("Tolerance is specified only for an ordered result")
    return results_match(actual, expected)


class PacedClient(UsageTrackingClient):
    """Enforce spacing across baseline, generation and repair HTTP calls."""

    def __init__(self, client, seconds):
        super().__init__(client)
        self.seconds = seconds
        self.next_call = 0
        self.wait_seconds = 0

    def complete(self, prompt):
        delay = self.next_call - time.monotonic()
        if delay > 0:
            start = time.perf_counter()
            time.sleep(delay)
            self.wait_seconds += time.perf_counter() - start
        self.next_call = time.monotonic() + self.seconds
        return super().complete(prompt)


def baseline(question, schema, client, executor):
    with client.track() as usage:
        try:
            if not schema.tables:
                result = QueryMindResult(error="no relevant schema context found for the question")
            else:
                sql = SQLGenerator(client).generate(question, schema).sql
                if sql is None:
                    result = QueryMindResult(error="LLM produced no usable SQL")
                else:
                    execution = executor.execute(sql)
                    result = QueryMindResult(
                        sql=sql, attempts=1, success=execution.success, rows=execution.rows,
                        columns=execution.columns, error=execution.error, truncated=execution.truncated,
                    )
        except UnsafeQueryError:
            result = QueryMindResult(attempts=1, error="SQL rejected by read-only policy")
        except LLMError as exc:
            result = QueryMindResult(error=exc.public_message)
    return result.model_copy(update={"model_usage": usage})


def run(output, live):
    questions = load_questions(DATASET)
    policies = json.loads(DATASET.read_text())
    fixture_sha = hashlib.sha256(CHINOOK_PATH.read_bytes()).hexdigest()
    if fixture_sha != FIXTURE_SHA:
        raise ValueError("Unexpected Chinook fixture digest")
    schema = extract_schema(CHINOOK_PATH)
    executor = SQLExecutor(CHINOOK_PATH, max_rows=100, timeout_seconds=10)
    embedder = MiniLMEmbedder(PROJECT_ROOT / ".cache/querymind-minilm")
    if live:
        provider = create_client(mode="groq")
        if provider.model != MODEL or not settings.groq_api_key:
            raise ValueError("Configure the benchmark Groq model and free-only key in .env")
        provider.retries = 0
    else:
        provider = FakeLLMClient(record_calls=False)
    client = PacedClient(provider, 8 if live else 0)
    index = SchemaRetriever(schema, embedder)
    full = QueryMindPipeline(client=client, schema=schema, executor=executor, embedder=embedder,
                             enable_explanation=False, max_refinement_attempts=2)
    warmup = "Show Chinook catalog metadata."
    index.retrieve(warmup)
    full.retriever.retrieve(warmup)

    def write(record):
        output.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        output.flush()

    write(dict(kind="settings", provider=provider.provider, model=provider.model,
               started=datetime.now(timezone.utc).isoformat(), fixture_sha256=fixture_sha,
               dataset_sha256=hashlib.sha256(DATASET.read_bytes()).hexdigest(),
               sqlite=sqlite3.sqlite_version, pacing_seconds=client.seconds, row_cap=100,
               sql_timeout_seconds=10, provider_timeout_seconds=provider.timeout if live else None,
               repetitions=1, temperature=0, provider_retries=0, explanations=False))

    def evaluate(q, policy, arm, phase, choice=None):
        started, waited = time.perf_counter(), client.wait_seconds
        if arm == "full":
            result = full.run(q.question, clarification_choice=choice)
            retrieved = list(result.retrieval.context.tables) if result.retrieval else []
        else:
            context = schema if arm == "complete" else index.retrieve(
                q.question, mode="keyword" if arm == "bm25" else "hybrid").context
            retrieved = list(context.tables)
            result = baseline(q.question, context, client, executor)
        latency = (time.perf_counter() - started - (client.wait_seconds - waited)) * 1000
        usage = result.model_usage
        accepted = [opt.id for opt in result.clarification.options] if result.clarification else []
        initial = phase == "ambiguous"
        correct = None if initial else result.success and not result.truncated and rows_match(
            result.rows, q.expected_result, policy["ordered"], policy["abs_tol"],
        )
        write(dict(kind="outcome", question=q.id, arm=arm, phase=phase, choice=choice,
                   latency_ms=round(latency, 3), retrieved=retrieved,
                   covered=len(set(retrieved).intersection(policy["tables"])),
                   required=len(policy["tables"]), correct=correct, success=result.success,
                   error=result.error, sql=result.sql, rows=result.rows, truncated=result.truncated,
                   attempts=result.attempts, corrections=result.review.corrections if result.review else [],
                   options=accepted,
                   clarification_correct=(set(accepted) == set(policy["clarification"]["options"])
                                          and usage.llm_calls == 0) if initial else None,
                   usage=usage.model_dump()))
        print(f"{q.id} {arm} {phase}: {result.error or (correct if not initial else accepted or result.success)}",
              flush=True)
        errors = {call.error_code for call in usage.provider_calls}
        for fatal in ("quota", "authentication", "configuration", "network"):
            if fatal in errors:
                return fatal
        return None

    for i, (q, policy) in enumerate(zip(questions, policies, strict=True)):
        phase = "ambiguous" if policy["clarification"] else "direct"
        offset = i % len(ARMS)
        for arm in ARMS[offset:] + ARMS[:offset]:
            reason = evaluate(q, policy, arm, phase)
            if reason is None and policy["clarification"] and arm == "full":
                reason = evaluate(q, policy, arm, "resumed", policy["clarification"]["select"])
            if reason:
                write(dict(kind="stop", reason=reason, question=q.id, arm=arm))
                return
    write(dict(kind="complete"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live-free-groq", action="store_true",
                        help="Use the existing, confirmed free-only Groq account")
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as output:
        run(output, args.live_free_groq)


if __name__ == "__main__":
    main()
