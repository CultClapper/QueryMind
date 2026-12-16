"""Pipeline orchestration for QueryMind.

Wires schema extraction, retrieval, SQL generation, validation,
execution and refinement into a single entry point (see
PROJECT_CONTEXT.md section 13):

    QueryMindPipeline().run(question) -> QueryMindResult
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel

from .config import settings
from .executor import ExecutionResult, SQLExecutor
from .explainer import SQLExplainer
from .llm_client import LLMClient, LLMError, create_client
from .logging_utils import (
    RequestLogRecord,
    TokenUsage,
    UsageTrackingClient,
    log_pipeline_run,
    new_request_id,
)
from .refiner import SQLRefiner
from .retrieval import retrieve
from .schema import DatabaseSchema, extract_schema
from .sql_generator import SQLGenerator
from .sql_validator import UnsafeQueryError, require_safe


class QueryMindResult(BaseModel):
    """Outcome of running a question through the pipeline."""

    question: str
    sql: str | None = None
    success: bool = False
    columns: list[str] | None = None
    rows: list[list[Any]] | None = None
    explanation: str | None = None
    attempts: int = 0
    error: str | None = None


class _RunTelemetry:
    """Telemetry collected while one pipeline run executes."""

    def __init__(self) -> None:
        self.timings: dict[str, float] = {}
        self.retrieved_tables: list[str] = []
        self.retrieved_columns: dict[str, list[str]] = {}
        self.generated_sql: str | None = None
        self.refined_sql: str | None = None
        self.validation_result: str | None = None
        self.refinement_reason: str | None = None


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
    ) -> None:
        client = client if client is not None else create_client()
        # Wrap the client so every completion call is tracked for the
        # structured run log (token usage, call count, LLM time).
        self.client: LLMClient = (
            client
            if isinstance(client, UsageTrackingClient)
            else UsageTrackingClient(client)
        )
        self.schema = (
            schema if schema is not None else extract_schema(settings.database_path)
        )
        self.executor = executor if executor is not None else SQLExecutor()
        self.dialect = dialect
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
        self.explainer = SQLExplainer(self.client, dialect=self.dialect)

    def _run(
        self, question: str, telemetry: _RunTelemetry | None = None
    ) -> QueryMindResult:
        if telemetry is None:
            telemetry = _RunTelemetry()

        # 1. Retrieve the most relevant schema context.
        stage = time.perf_counter()
        retrieval = retrieve(question, self.schema)
        telemetry.timings["retrieval_ms"] = (time.perf_counter() - stage) * 1000
        telemetry.retrieved_tables = list(retrieval.context.tables)
        telemetry.retrieved_columns = {
            name: [column.name for column in table.columns]
            for name, table in retrieval.context.tables.items()
        }
        if not retrieval.context.tables:
            return QueryMindResult(
                question=question,
                success=False,
                error="no relevant schema context found for the question",
            )

        # 2. Generate preliminary SQL.
        stage = time.perf_counter()
        generated = SQLGenerator(self.client, dialect=self.dialect).generate(
            question, retrieval.context
        )
        telemetry.timings["generation_ms"] = (time.perf_counter() - stage) * 1000
        if generated.sql is None:
            return QueryMindResult(
                question=question, success=False, error="LLM produced no usable SQL"
            )
        telemetry.generated_sql = generated.sql

        # 3. Safety validation (the executor re-validates as well).
        try:
            require_safe(generated.sql)
        except UnsafeQueryError as exc:
            telemetry.validation_result = str(exc)
            return QueryMindResult(
                question=question, sql=generated.sql, success=False, error=str(exc)
            )
        telemetry.validation_result = "ok"

        # 4. Execute; on failure, refine with bounded retries.
        stage = time.perf_counter()
        execution = self.executor.execute(generated.sql)
        telemetry.timings["execution_ms"] = (time.perf_counter() - stage) * 1000
        if execution.success:
            return QueryMindResult(
                question=question,
                sql=generated.sql,
                success=True,
                columns=execution.columns,
                rows=execution.rows,
                attempts=1,
                explanation=self._explain(
                    question, generated.sql, execution, telemetry
                ),
            )

        stage = time.perf_counter()
        refiner = SQLRefiner(
            self.client,
            retrieval.context,
            executor=self.executor,
            dialect=self.dialect,
            max_attempts=self.max_refinement_attempts,
        )
        refinement = refiner.refine(question, generated.sql, execution.error or "")
        telemetry.timings["refinement_ms"] = (time.perf_counter() - stage) * 1000
        telemetry.refinement_reason = refinement.reason
        telemetry.refined_sql = refinement.sql
        if refinement.success:
            return QueryMindResult(
                question=question,
                sql=refinement.sql,
                success=True,
                columns=refinement.execution.columns if refinement.execution else None,
                rows=refinement.execution.rows if refinement.execution else None,
                attempts=1 + refinement.attempts,
                explanation=self._explain(
                    question,
                    refinement.sql or "",
                    refinement.execution or execution,
                    telemetry,
                ),
            )
        return QueryMindResult(
            question=question,
            sql=refinement.sql,
            success=False,
            attempts=1 + refinement.attempts,
            error=refinement.error,
        )

    def _explain(
        self,
        question: str,
        sql: str,
        execution: ExecutionResult,
        telemetry: _RunTelemetry | None = None,
    ) -> str | None:
        """Explain a successful query; best-effort (None on failure)."""
        if not self.enable_explanation:
            return None
        stage = time.perf_counter()
        explanation: str | None
        try:
            explanation = self.explainer.explain(question, sql, execution)
        except LLMError:
            explanation = None
        if telemetry is not None:
            telemetry.timings["explanation_ms"] = (
                time.perf_counter() - stage
            ) * 1000
        return explanation

    def run(self, question: str) -> QueryMindResult:
        """Run a natural-language question through the full pipeline.

        Every run emits one structured log record with the
        request id, question, retrieved schema, SQL, attempts, latency,
        model and token usage.

        Returns:
            A QueryMindResult with the final SQL, query result,
            explanation and attempt count, or an error describing what
            went wrong.
        """
        request_id = new_request_id()
        telemetry = _RunTelemetry()
        tracker = self.client if isinstance(self.client, UsageTrackingClient) else None
        usage_mark = len(tracker.calls) if tracker else 0
        start = time.perf_counter()
        result: QueryMindResult | None = None
        error: str | None = None
        try:
            result = self._run(question, telemetry)
            return result
        except LLMError as exc:
            error = str(exc)
            return QueryMindResult(question=question, success=False, error=error)
        except Exception as exc:  # log, then preserve the original failure
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            log_pipeline_run(
                RequestLogRecord(
                    request_id=request_id,
                    question=question,
                    retrieved_tables=telemetry.retrieved_tables,
                    retrieved_columns=telemetry.retrieved_columns,
                    generated_sql=telemetry.generated_sql,
                    refined_sql=telemetry.refined_sql,
                    validation_result=telemetry.validation_result,
                    success=bool(result and result.success),
                    error=result.error if result is not None else error,
                    refinement_reason=telemetry.refinement_reason,
                    attempts=result.attempts if result is not None else 0,
                    latency_ms=(time.perf_counter() - start) * 1000,
                    model=self.client.model,
                    token_usage=(
                        tracker.usage_since(usage_mark)
                        if tracker
                        else TokenUsage()
                    ),
                    stage_timings_ms=telemetry.timings,
                )
            )


def main() -> None:
    """Run an example question through the full pipeline (fake LLM)."""
    from .logging_utils import configure_logging

    configure_logging()

    from .llm_client import FakeLLMClient

    question = "How many female students own dogs?"
    client = FakeLLMClient(
        responses=[
            "SELECT count(*) FROM students s "
            "JOIN student_pets sp ON s.student_id = sp.student_id "
            "JOIN pets p ON sp.pet_id = p.pet_id "
            "WHERE s.gender = 'F' AND p.pet_type = 'dog'",
            "The query joins students with their pets, keeps only "
            "female students who own dogs, and returns the count.",
        ]
    )
    pipeline = QueryMindPipeline(client=client)
    print(pipeline.run(question).model_dump())


if __name__ == "__main__":
    main()
