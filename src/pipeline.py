"""Pipeline orchestration for QueryMind.

Wires schema extraction, retrieval, SQL generation, validation,
execution and refinement into a single entry point:

    QueryMindPipeline().run(question) -> QueryMindResult
"""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from .config import settings
from .embeddings import Embedder, MiniLMEmbedder
from .executor import ExecutionResult, SQLExecutor
from .explainer import SQLExplainer
from .intent import IntentPrediction, load_intent_classifier
from .llm_client import LLMClient, LLMError, ProviderMode, create_client
from .logging_utils import (
    RequestLogRecord,
    TokenUsage,
    UsageTrackingClient,
    log_pipeline_run,
    new_request_id,
)
from .query_guidance import query_guidance
from .refiner import SQLRefiner
from .retrieval import RetrievalResult, RetrievalTrace, SchemaRetriever
from .schema import DatabaseSchema, extract_schema
from .semantic import Clarification, clarification_for, semantic_issues
from .sql_generator import SQLGenerator
from .sql_validator import UnsafeQueryError


class ReviewOutcome(BaseModel):
    """Checks and revisions performed without exposing rejected SQL or model text."""

    status: Literal["passed", "corrected", "unresolved", "not_checked"]
    checks: int = 0
    issues: list[str] = Field(default_factory=list)
    corrections: list[Literal["execution", "semantic"]] = Field(default_factory=list)


class QueryMindResult(BaseModel):
    """Outcome of running a question through the pipeline."""

    question: str | None = None
    sql: str | None = None
    success: bool = False
    columns: list[str] | None = None
    rows: list[list[Any]] | None = None
    explanation: str | None = None
    attempts: int = 0
    truncated: bool = False
    error: str | None = None
    model_usage: TokenUsage | None = None
    retrieval: RetrievalTrace | None = None
    intent: IntentPrediction | None = None
    guidance: list[str] = []
    clarification: Clarification | None = None
    review: ReviewOutcome | None = None


class QueryMindPipeline:
    """Orchestrates the full Text-to-SQL pipeline for a question."""

    def __init__(
        self,
        client: LLMClient | None = None,
        schema: DatabaseSchema | None = None,
        executor: SQLExecutor | None = None,
        dialect: str = "SQLite",
        max_refinement_attempts: int | None = None,
        enable_explanation: bool | None = None,
        embedder: Embedder | None = None,
        enable_guidance: bool = True,
    ) -> None:
        client = client if client is not None else create_client()
        # Wrap the client so every completion call is tracked for the
        # structured run log (token usage, call count, LLM time).
        self.client = (
            client
            if isinstance(client, UsageTrackingClient)
            else UsageTrackingClient(client)
        )
        self.executor = executor if executor is not None else SQLExecutor()
        self.schema = (
            schema if schema is not None else extract_schema(self.executor.db_path)
        )
        if embedder is None and settings.embedding_model_dir is not None:
            try:
                embedder = MiniLMEmbedder(settings.embedding_model_dir)
            except Exception:
                raise ValueError("Could not initialize the configured MiniLM model") from None
        self.retriever = SchemaRetriever(
            self.schema, embedder, db_path=getattr(self.executor, "db_path", None)
        )
        self.dialect = dialect
        self.classifier = load_intent_classifier()
        self.enable_guidance = enable_guidance
        self.max_refinement_attempts = (
            max_refinement_attempts
            if max_refinement_attempts is not None
            else settings.max_refinement_attempts
        )
        self.enable_explanation = (
            enable_explanation
            if enable_explanation is not None
            else settings.enable_explanation
        )

    def _run(
        self, question: str, timings: dict[str, float], client: UsageTrackingClient,
        retrieval: RetrievalResult, guidance: list[str],
    ) -> QueryMindResult:
        if not retrieval.context.tables:
            return QueryMindResult(
                question=question,
                success=False,
                error="no relevant schema context found for the question",
            )

        stage = time.perf_counter()
        generated = SQLGenerator(client, dialect=self.dialect).generate(
            question, retrieval.context, guidance=tuple(guidance), selection_reasons=retrieval.selection_reasons
        )
        timings["generation_ms"] = (time.perf_counter() - stage) * 1000
        if generated.sql is None:
            return QueryMindResult(
                question=question, success=False, error="LLM produced no usable SQL"
            )

        stage = time.perf_counter()
        try:
            execution = self.executor.execute(generated.sql)
        except UnsafeQueryError:
            return QueryMindResult(question=question, error="SQL rejected by read-only policy")
        timings["execution_ms"] = (time.perf_counter() - stage) * 1000
        checks = 0
        observed: dict[str, None] = {}

        def check(sql: str, result: ExecutionResult) -> list[str]:
            nonlocal checks
            checks += 1
            review_started = time.perf_counter()
            issues = semantic_issues(
                question, sql, len(result.rows or []), result.truncated, retrieval.context,
                retrieval=retrieval, database_schema=self.schema,
            )
            timings["semantic_ms"] = timings.get("semantic_ms", 0.0) + (time.perf_counter() - review_started) * 1000
            observed.update(dict.fromkeys(issues))
            return issues

        sql = generated.sql
        attempts = 1
        pending = check(sql, execution) if execution.success else []
        corrections = []
        if not execution.success or pending:
            stage = time.perf_counter()
            refinement = SQLRefiner(
                client, retrieval.context, executor=self.executor, dialect=self.dialect,
                max_attempts=self.max_refinement_attempts, guidance=tuple(guidance),
                selection_reasons=retrieval.selection_reasons,
            ).refine(
                question, sql, execution.error or "The query executed but failed a semantic check",
                issues=pending, check=check,
            )
            timings["refinement_ms"] = (time.perf_counter() - stage) * 1000
            attempts += refinement.attempts
            corrections = refinement.corrections
            if not refinement.success or refinement.execution is None or refinement.sql is None:
                return QueryMindResult(
                    question=question, attempts=attempts, error=refinement.error,
                    review=ReviewOutcome(
                        status="unresolved" if observed else "not_checked",
                        checks=checks, issues=list(observed), corrections=corrections,
                    ),
                )
            sql, execution = refinement.sql, refinement.execution

        return QueryMindResult(
            question=question,
            sql=sql,
            success=True,
            columns=execution.columns,
            rows=execution.rows,
            attempts=attempts,
            truncated=execution.truncated,
            explanation=self._explain(question, sql, execution, timings, client),
            review=ReviewOutcome(
                status="corrected" if observed else "passed",
                checks=checks, issues=list(observed), corrections=corrections,
            ),
        )

    def _explain(
        self,
        question: str,
        sql: str,
        execution: ExecutionResult,
        timings: dict[str, float],
        client: UsageTrackingClient,
    ) -> str | None:
        """Explain a successful query; best-effort (None on failure)."""
        if not self.enable_explanation:
            return None
        stage = time.perf_counter()
        explanation: str | None
        try:
            explanation = SQLExplainer(client, dialect=self.dialect).explain(question, sql, execution)
        except LLMError:
            explanation = None
        timings["explanation_ms"] = (time.perf_counter() - stage) * 1000
        return explanation

    def run(
        self, question: str, *, provider: ProviderMode | None = None,
        clarification_choice: str | None = None,
    ) -> QueryMindResult:
        """Run a question and log only operational metrics."""
        request_id = new_request_id()
        timings: dict[str, float] = {}
        start = time.perf_counter()
        result: QueryMindResult | None = None
        retrieval: RetrievalResult | None = None
        prediction: IntentPrediction | None = None
        guidance: list[str] = []
        client = self.client if provider is None else UsageTrackingClient(create_client(mode=provider))
        with client.track() as usage:
            try:
                clarification = clarification_for(question, self.schema)
                option = next(
                    (item for item in clarification.options if item.id == clarification_choice), None,
                ) if clarification else None
                if clarification and option is None:
                    result = QueryMindResult(
                        clarification=clarification,
                        error="Choose one of the listed options" if clarification_choice is not None else None,
                    )
                elif clarification_choice is not None and option is None:
                    result = QueryMindResult(error="No clarification choice applies to this question")
                else:
                    effective_question = f"{question} {option.label}." if option is not None else question
                    stage = time.perf_counter()
                    retrieval = self.retriever.retrieve(effective_question)
                    timings["retrieval_ms"] = (time.perf_counter() - stage) * 1000
                    stage = time.perf_counter()
                    prediction = self.classifier.predict(effective_question)
                    if self.enable_guidance and retrieval.context.tables:
                        guidance = query_guidance(
                            effective_question, prediction, retrieval.context,
                            selection_reasons=retrieval.selection_reasons,
                        )
                    timings["intent_ms"] = (time.perf_counter() - stage) * 1000
                    result = self._run(effective_question, timings, client, retrieval, guidance)
                    result.question = question
            except LLMError as exc:
                result = QueryMindResult(question=question, error=exc.public_message)
            finally:
                log_pipeline_run(
                    RequestLogRecord(
                        request_id=request_id,
                        success=bool(result and result.success),
                        error=result.error if result is not None else "Internal query error",
                        attempts=result.attempts if result is not None else 0,
                        truncated=bool(result and result.truncated),
                        latency_ms=(time.perf_counter() - start) * 1000,
                        token_usage=usage,
                        stage_timings_ms=timings,
                    )
                )
        return result.model_copy(update={
            "model_usage": usage, "retrieval": retrieval.public_trace() if retrieval is not None else None,
            "intent": prediction, "guidance": guidance,
        })


def main() -> None:
    """Run an example question through the full pipeline (fake LLM)."""
    from .logging_utils import configure_logging

    configure_logging()

    from .llm_client import FakeLLMClient

    question = "How many tracks are there?"
    client = FakeLLMClient(
        responses=[
            "SELECT COUNT(*) FROM Track",
            "The query counts the tracks in the music catalog.",
        ]
    )
    pipeline = QueryMindPipeline(client=client)
    print(pipeline.run(question).model_dump())


if __name__ == "__main__":
    main()
