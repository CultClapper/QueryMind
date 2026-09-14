"""Query explanation for QueryMind.

After a query succeeds, generate a concise plain-language explanation
of what the final SQL does (see PROJECT_CONTEXT.md section 11). The
explanation is based on the final, executed SQL — not the preliminary
generation.
"""

from __future__ import annotations

from .executor import ExecutionResult
from .llm_client import LLMClient
from .prompts import build_explanation_prompt


class SQLExplainer:
    """Explains a successfully executed query in plain language."""

    def __init__(self, client: LLMClient, dialect: str = "SQLite") -> None:
        self.client = client
        self.dialect = dialect

    def explain(
        self,
        question: str,
        sql: str,
        result: ExecutionResult,
    ) -> str:
        """Return a concise plain-language explanation of ``sql``.

        Args:
            question: The original natural-language question.
            sql: The final SQL that executed successfully.
            result: The ExecutionResult (used for its columns).

        Returns:
            The explanation text, stripped.
        """
        prompt = build_explanation_prompt(
            question, sql, columns=result.columns, dialect=self.dialect
        )
        return self.client.complete(prompt).text.strip()


def main() -> None:
    """Demo the explainer with a fake LLM."""
    from .executor import SQLExecutor
    from .llm_client import FakeLLMClient

    sql = "SELECT count(*) FROM students"
    result = SQLExecutor().execute(sql)
    client = FakeLLMClient(
        responses=["The query counts the number of students in the database."]
    )
    print(SQLExplainer(client).explain("How many students are there?", sql, result))


if __name__ == "__main__":
    main()