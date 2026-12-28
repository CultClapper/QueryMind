"""SQL generation for QueryMind.

Generates preliminary SQL for a question by building the prompt
(src.prompts), calling the provider-independent LLM client
(src.llm_client) and normalizing the raw output.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel

from .llm_client import LLMClient, LLMUsage
from .prompts import build_generation_prompt, cloud_schema_context
from .schema import DatabaseSchema


class SQLGenerationResult(BaseModel):
    """Preliminary SQL produced for a question."""

    sql: str | None = None
    raw_response: str
    model: str | None = None
    usage: LLMUsage | None = None


def normalize_sql(raw: str) -> str:
    """Normalize raw LLM output into plain SQL text.

    Strips markdown code fences (`````sql ... `````), trims surrounding
    whitespace and removes a single trailing semicolon.
    """
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:]  # drop the opening fence line
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]  # drop the closing fence line
        text = "\n".join(lines).strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    return text


class SQLGenerator:
    """Builds the prompt, calls the LLM and normalizes its SQL output."""

    def __init__(self, client: LLMClient, dialect: str = "SQLite") -> None:
        self.client = client
        self.dialect = dialect

    def generate(
        self, question: str, schema_context: DatabaseSchema, *, guidance: tuple[str, ...] = (),
        selection_reasons: Mapping[str, list[str]] | None = None,
    ) -> SQLGenerationResult:
        """Generate preliminary SQL for a question.

        Args:
            question: The natural-language question.
            schema_context: The retrieved semantic schema context.

        Returns:
            The normalized SQL (None if the model produced no usable
            SQL) together with the raw response and usage details.
        """
        if self.client.provider != "fake":
            schema_context = cloud_schema_context(schema_context)
        prompt = build_generation_prompt(
            question, schema_context, dialect=self.dialect, guidance=guidance, selection_reasons=selection_reasons
        )
        completion = self.client.complete(prompt)
        sql = normalize_sql(completion.text)
        return SQLGenerationResult(
            sql=sql or None,
            raw_response=completion.text,
            model=completion.model,
            usage=completion.usage,
        )


def main() -> None:
    """Generate SQL for an example question and print it.

    Uses the configured LLM client; with LLM_PROVIDER=fake this works
    without an API key.
    """
    from .config import settings
    from .llm_client import create_client
    from .retrieval import retrieve
    from .schema import extract_schema

    question = "How many tracks are there?"
    schema = extract_schema(settings.database_path)
    context = retrieve(question, schema).context
    client = create_client()
    result = SQLGenerator(client).generate(question, context)
    print(f"Question: {question}")
    print(f"SQL: {result.sql}")
    print(f"Raw: {result.raw_response!r}")
    print(f"Model: {result.model}")


if __name__ == "__main__":
    main()
