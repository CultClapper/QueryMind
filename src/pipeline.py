"""Pipeline orchestration for QueryMind.

Wires schema extraction, retrieval, SQL generation, validation,
execution and refinement into a single entry point (see
PROJECT_CONTEXT.md section 13):

    QueryMindPipeline().run(question) -> QueryMindResult
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from .config import settings
from .executor import ExecutionResult, SQLExecutor
from .explainer import SQLExplainer
from .llm_client import LLMClient, LLMError, create_client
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
        self.client = client if client is not None else create_client()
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

    def _run(self, question: str) -> QueryMindResult:
        # 1. Retrieve the most relevant schema context.
        retrieval = retrieve(question, self.schema)
        if not retrieval.context.tables:
            return QueryMindResult(
                question=question,
                success=False,
                error="no relevant schema context found for the question",
            )

        # 2. Generate preliminary SQL.
        generated = SQLGenerator(self.client, dialect=self.dialect).generate(
            question, retrieval.context
        )
        if generated.sql is None:
            return QueryMindResult(
                question=question, success=False, error="LLM produced no usable SQL"
            )

        # 3. Safety validation (the executor re-validates as well).
        try:
            require_safe(generated.sql)
        except UnsafeQueryError as exc:
            return QueryMindResult(
                question=question, sql=generated.sql, success=False, error=str(exc)
            )

        # 4. Execute; on failure, refine with bounded retries.
        execution = self.executor.execute(generated.sql)
        if execution.success:
            return QueryMindResult(
                question=question,
                sql=generated.sql,
                success=True,
                columns=execution.columns,
                rows=execution.rows,
                attempts=1,
                explanation=self._explain(question, generated.sql, execution),
            )

        refiner = SQLRefiner(
            self.client,
            retrieval.context,
            executor=self.executor,
            dialect=self.dialect,
            max_attempts=self.max_refinement_attempts,
        )
        refinement = refiner.refine(question, generated.sql, execution.error or "")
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
        self, question: str, sql: str, execution: ExecutionResult
    ) -> str | None:
        """Explain a successful query; best-effort (None on failure)."""
        if not self.enable_explanation:
            return None
        try:
            return self.explainer.explain(question, sql, execution)
        except LLMError:
            return None

    def run(self, question: str) -> QueryMindResult:
        """Run a natural-language question through the full pipeline.

        Returns:
            A QueryMindResult with the final SQL, query result,
            explanation and attempt count, or an error describing what
            went wrong.
        """
        try:
            return self._run(question)
        except LLMError as exc:
            return QueryMindResult(question=question, success=False, error=str(exc))


def main() -> None:
    """Run an example question through the full pipeline (fake LLM)."""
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