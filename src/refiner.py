"""Execution-aware SQL refinement for QueryMind.

When generated SQL fails to execute, the refiner uses the database
error as real feedback: it reflects on the likely cause, asks the LLM
for a corrected query and retries, with bounded attempts.
"""

from __future__ import annotations

from pydantic import BaseModel

from .config import settings
from .executor import ExecutionResult, SQLExecutor
from .llm_client import LLMClient, LLMError
from .prompts import build_correction_prompt, build_reflection_prompt, cloud_schema_context
from .schema import DatabaseSchema
from .sql_generator import normalize_sql
from .sql_validator import UnsafeQueryError


class RefinementResult(BaseModel):
    """Outcome of the bounded refinement loop."""

    sql: str | None = None
    success: bool = False
    attempts: int = 0
    reason: str | None = None
    error: str | None = None
    execution: ExecutionResult | None = None


class SQLRefiner:
    """Reflects on execution errors, corrects the SQL and retries."""

    def __init__(
        self,
        client: LLMClient,
        schema_context: DatabaseSchema,
        executor: SQLExecutor | None = None,
        dialect: str = "SQLite",
        max_attempts: int = settings.max_refinement_attempts,
    ) -> None:
        self.client = client
        self.schema_context = schema_context if client.provider == "fake" else cloud_schema_context(schema_context)
        self.executor = executor if executor is not None else SQLExecutor()
        self.dialect = dialect
        self.max_attempts = max(0, min(max_attempts, 2))

    def _reflect(self, question: str, sql: str, error: str) -> str:
        """Ask the LLM to identify the most likely cause of failure."""
        prompt = build_reflection_prompt(
            question, self.schema_context, sql, error, dialect=self.dialect
        )
        return self.client.complete(prompt).text.strip()

    def _correct(self, question: str, sql: str, error: str, reason: str) -> str | None:
        """Ask the LLM for a corrected query; returns None if unusable."""
        prompt = build_correction_prompt(
            question, self.schema_context, sql, error, reason, dialect=self.dialect
        )
        corrected = normalize_sql(self.client.complete(prompt).text)
        return corrected or None

    def refine(self, question: str, sql: str, error: str) -> RefinementResult:
        """Refine a failed SQL statement with bounded retries.

        Args:
            question: The natural-language question.
            sql: The SQL that failed to execute.
            error: The database error message from execution.

        Returns:
            A RefinementResult with the corrected SQL on success, or
            the last corrected SQL and error after the retry budget is
            exhausted.
        """
        current_sql = sql
        current_error = error
        last_reason: str | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                reason = self._reflect(question, current_sql, current_error)
                last_reason = reason
                corrected = self._correct(question, current_sql, current_error, reason)
            except LLMError as exc:
                return RefinementResult(attempts=attempt, error=exc.public_message)
            if corrected is None:
                return RefinementResult(
                    sql=None,
                    success=False,
                    attempts=attempt,
                    reason=reason,
                    error="LLM produced no usable SQL during refinement",
                )
            try:
                execution = self.executor.execute(corrected)
            except UnsafeQueryError:
                # Safety violations are treated as retryable failures.
                current_error = "SQL rejected by read-only policy"
                continue
            current_sql = corrected
            if execution.success:
                return RefinementResult(
                    sql=current_sql,
                    success=True,
                    attempts=attempt,
                    reason=reason,
                    execution=execution,
                )
            current_error = execution.error or "unknown execution error"
        return RefinementResult(
            sql=current_sql,
            success=False,
            attempts=self.max_attempts,
            reason=last_reason,
            error=current_error,
        )


def main() -> None:
    """Demo the refinement loop with a fake LLM that fixes a broken query."""
    from .config import settings
    from .llm_client import FakeLLMClient
    from .retrieval import retrieve
    from .schema import extract_schema

    question = "How many tracks are there?"
    schema = extract_schema(settings.database_path)
    context = retrieve(question, schema).context
    client = FakeLLMClient(
        responses=[
            "The table 'Tracks' does not exist. The schema uses 'Track'.",
            "SELECT COUNT(*) FROM Track",
        ]
    )
    refiner = SQLRefiner(client, context)
    result = refiner.refine(
        question, "SELECT COUNT(*) FROM Tracks", "no such table: Tracks"
    )
    print(result.model_dump())


if __name__ == "__main__":
    main()
