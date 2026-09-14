"""Execution-aware SQL refinement for QueryMind.

When generated SQL fails to execute, the refiner uses the database
error as real feedback: it reflects on the likely cause, asks the LLM
for a corrected query and retries, with bounded attempts (see
PROJECT_CONTEXT sections 10 and 21 — Execute -> Reflect -> Correct ->
Execute again).
"""

from __future__ import annotations

from pydantic import BaseModel

from .config import settings
from .executor import ExecutionResult, SQLExecutor
from .llm_client import LLMClient
from .prompts import build_correction_prompt, build_reflection_prompt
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
        self.schema_context = schema_context
        self.executor = executor if executor is not None else SQLExecutor()
        self.dialect = dialect
        self.max_attempts = max_attempts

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
            reason = self._reflect(question, current_sql, current_error)
            last_reason = reason
            corrected = self._correct(question, current_sql, current_error, reason)
            if corrected is None:
                return RefinementResult(
                    sql=None,
                    success=False,
                    attempts=attempt,
                    reason=reason,
                    error="LLM produced no usable SQL during refinement",
                )
            current_sql = corrected
            try:
                execution = self.executor.execute(current_sql)
            except UnsafeQueryError as exc:
                # Safety violations are treated as retryable failures.
                current_error = str(exc)
                continue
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

    question = "Which female students own dogs?"
    schema = extract_schema(settings.database_path)
    context = retrieve(question, schema).context
    client = FakeLLMClient(
        responses=[
            "The table 'student' does not exist; the schema uses 'students'.",
            (
                "SELECT s.name FROM students s "
                "JOIN student_pets sp ON s.student_id = sp.student_id "
                "JOIN pets p ON sp.pet_id = p.pet_id "
                "WHERE s.gender = 'F' AND p.pet_type = 'dog'"
            ),
        ]
    )
    refiner = SQLRefiner(client, context)
    result = refiner.refine(
        question, "SELECT name FROM student", "no such table: student"
    )
    print(result.model_dump())


if __name__ == "__main__":
    main()