"""QueryMind FastAPI application (PROJECT_CONTEXT.md section 22).

Run with::

    uvicorn app:app --reload

Endpoints:
- GET  /health  -> service status
- GET  /schema  -> the extracted semantic schema
- POST /query   -> run a natural-language question through the pipeline
"""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from src.config import settings
from src.logging_utils import configure_logging
from src.pipeline import QueryMindPipeline, QueryMindResult
from src.schema import DatabaseSchema, extract_schema


class QueryRequest(BaseModel):
    """Request body for POST /query."""

    question: str = Field(..., min_length=1, description="Natural-language question")


class HealthResponse(BaseModel):
    """Response body for GET /health."""

    status: str
    database: str


def create_app(
    pipeline: QueryMindPipeline | None = None,
    schema: DatabaseSchema | None = None,
) -> FastAPI:
    """Build the QueryMind FastAPI application.

    Args:
        pipeline: A pre-configured pipeline (mainly for tests); defaults
            to one built from settings.
        schema: A pre-extracted schema (mainly for tests); defaults to
            extracting from the configured database.
    """
    configure_logging()
    app = FastAPI(title="QueryMind", version="0.1.0")
    app.state.pipeline = pipeline if pipeline is not None else QueryMindPipeline()
    app.state.schema = (
        schema if schema is not None else extract_schema(settings.database_path)
    )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok", database=str(app.state.pipeline.executor.db_path)
        )

    @app.get("/schema", response_model=DatabaseSchema)
    def get_schema() -> DatabaseSchema:
        return app.state.schema

    @app.post("/query", response_model=QueryMindResult)
    def query(request: QueryRequest) -> QueryMindResult:
        """Run a natural-language question through the pipeline."""
        return app.state.pipeline.run(request.question)

    return app


app = create_app()
