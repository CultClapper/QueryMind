"""QueryMind FastAPI application.

Run with::

    uvicorn app:app --reload

Endpoints:
- GET  /        -> browser query workbench
- GET  /health  -> service status
- GET  /schema  -> the extracted semantic schema
- POST /query   -> run a natural-language question through the pipeline
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.llm_client import ProviderMode
from src.logging_utils import configure_logging
from src.pipeline import QueryMindPipeline, QueryMindResult
from src.schema import DatabaseSchema


class QueryRequest(BaseModel):
    """Request body for POST /query."""

    question: str = Field(..., min_length=1, max_length=4096, description="Natural-language question")
    provider: ProviderMode | None = None
    clarification_choice: str | None = Field(default=None, min_length=1, max_length=64)


class HealthResponse(BaseModel):
    """Response body for GET /health."""

    status: str


def create_app(
    pipeline: QueryMindPipeline | None = None,
    schema: DatabaseSchema | None = None,
) -> FastAPI:
    """Build the QueryMind FastAPI application.

    Args:
        pipeline: A pre-configured pipeline (mainly for tests); defaults
            to one built from settings.
        schema: A pre-extracted schema (mainly for tests); defaults to
            using the pipeline schema.
    """
    configure_logging()
    app = FastAPI(title="QueryMind", version="0.1.0")
    try:
        app.state.pipeline = pipeline if pipeline is not None else QueryMindPipeline(schema=schema)
    except (OSError, sqlite3.Error, ValueError):
        raise RuntimeError("Could not initialize QueryMind") from None
    app.state.schema = (
        schema if schema is not None else app.state.pipeline.schema
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Provide a question between 1 and 4096 characters and a supported provider when specified."},
        )

    frontend = Path(__file__).resolve().parent / "frontend"
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def workbench() -> FileResponse:
        return FileResponse(frontend / "index.html")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app.get(
        "/schema",
        response_model=DatabaseSchema,
        response_model_exclude={"tables": {"__all__": {"sample_values"}}},
    )
    def get_schema() -> DatabaseSchema:
        return app.state.schema

    @app.post("/query", response_model=QueryMindResult)
    def query(request: QueryRequest) -> QueryMindResult | JSONResponse:
        """Run a natural-language question through the pipeline."""
        try:
            result = app.state.pipeline.run(
                request.question, provider=request.provider, clarification_choice=request.clarification_choice,
            )
            if not result.success:
                return result.model_copy(update={"question": None})
            # Serialize here so unexpected encoding errors get the same safe 500.
            return JSONResponse(content=result.model_dump(mode="json"))
        except Exception:
            return JSONResponse(status_code=500, content={"detail": "Internal query error"})

    return app


app = create_app()
