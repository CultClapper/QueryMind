"""Execution-aware SQL refinement for QueryMind.

When generated SQL fails to execute, the refiner uses the database
error as real feedback: it reflects on the likely cause, asks the LLM
for a corrected query and retries, with bounded attempts.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Literal

from pydantic import BaseModel, Field

from .config import settings
from .executor import ExecutionResult, SQLExecutor
from .llm_client import LLMClient, LLMError
from .prompts import build_correction_prompt, build_reflection_prompt, cloud_schema_context
from .schema import DatabaseSchema
from .semantic import ISSUE_GUIDANCE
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
    corrections: list[Literal["execution", "semantic"]] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class SQLRefiner:
    """Reflects on execution errors, corrects the SQL and retries."""

    def __init__(
        self,
        client: LLMClient,
        schema_context: DatabaseSchema,
        executor: SQLExecutor | None = None,
        dialect: str = "SQLite",
        max_attempts: int = settings.max_refinement_attempts,
        *,
        guidance: tuple[str, ...] = (),
        selection_reasons: Mapping[str, list[str]] | None = None,
    ) -> None:
        self.client = client
        self.schema_context = schema_context if client.provider == "fake" else cloud_schema_context(schema_context)
        self.executor = executor if executor is not None else SQLExecutor()
        self.dialect = dialect
        self.max_attempts = max(0, min(max_attempts, 2))
        self.guidance = guidance
        self.selection_reasons = selection_reasons

    def _reflect(self, question: str, sql: str, error: str) -> str:
        """Ask the LLM to identify the most likely cause of failure."""
        prompt = build_reflection_prompt(
            question, self.schema_context, sql, error, dialect=self.dialect,
            selection_reasons=self.selection_reasons,
        )
        return self.client.complete(prompt).text.strip()

    def _correct(self, question: str, sql: str, error: str, reason: str, *, semantic: bool = False) -> str | None:
        """Ask the LLM for a corrected query; returns None if unusable."""
        prompt = build_correction_prompt(
            question, self.schema_context, sql, error, reason, dialect=self.dialect, semantic=semantic,
            guidance=self.guidance, selection_reasons=self.selection_reasons,
        )
        corrected = normalize_sql(self.client.complete(prompt).text)
        return corrected or None

    def refine(
        self, question: str, sql: str, error: str, *,
        issues: list[str] | None = None,
        check: Callable[[str, ExecutionResult], list[str]] | None = None,
    ) -> RefinementResult:
        """Repair execution and semantic failures with the same revision budget."""
        current_sql = sql
        current_error = error
        pending = issues or []
        last_reason: str | None = None
        corrections: list[Literal["execution", "semantic"]] = []
        for attempt in range(1, self.max_attempts + 1):
            semantic = bool(pending)
            corrections.append("semantic" if semantic else "execution")
            try:
                if semantic:
                    reason = " ".join(ISSUE_GUIDANCE[issue] for issue in pending)
                else:
                    reason = self._reflect(question, current_sql, current_error)
                last_reason = reason
                corrected = self._correct(question, current_sql, current_error, reason, semantic=semantic)
            except LLMError as exc:
                return RefinementResult(
                    attempts=attempt, error=exc.public_message, corrections=corrections, issues=pending,
                )
            if corrected is None:
                return RefinementResult(
                    attempts=attempt, reason=reason, corrections=corrections, issues=pending,
                    error="LLM produced no usable SQL during refinement",
                )
            pending = []
            try:
                execution = self.executor.execute(corrected)
            except UnsafeQueryError:
                current_error = "SQL rejected by read-only policy"
                continue
            current_sql = corrected
            if execution.success:
                pending = check(current_sql, execution) if check is not None else []
                if not pending:
                    return RefinementResult(
                        sql=current_sql, success=True, attempts=attempt, reason=reason,
                        execution=execution, corrections=corrections,
                    )
                current_error = "The query executed but failed a semantic check"
            else:
                current_error = execution.error or "unknown execution error"
        return RefinementResult(
            sql=current_sql, attempts=self.max_attempts, reason=last_reason,
            error="SQL could not be verified after refinement" if pending else current_error,
            corrections=corrections, issues=pending,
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
