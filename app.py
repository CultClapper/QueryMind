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
from html import escape
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import CHINOOK_PATH, settings
from src.history import QueryHistory
from src.llm_client import ProviderMode
from src.logging_utils import configure_logging
from src.pipeline import QueryMindPipeline, QueryMindResult
from src.schema import DatabaseSchema


HISTORY_ERRORS = (OSError, sqlite3.Error, ValueError)
NO_STORE = {"Cache-Control": "no-store"}
HistoryId = Annotated[int, PathParam(ge=1, le=2**63 - 1)]


def is_local(request: Request) -> bool:
    try:
        return request.url.hostname in {"localhost", "127.0.0.1", "::1"}
    except ValueError:
        return False


def require_local_history(request: Request) -> None:
    if not is_local(request):
        raise HTTPException(403, "History is available on loopback only", headers=NO_STORE)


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
    *,
    history_path: Path | None = None,
) -> FastAPI:
    """Build the QueryMind FastAPI application.

    Args:
        pipeline: A pre-configured pipeline (mainly for tests); defaults
            to one built from settings.
        schema: A pre-extracted schema (mainly for tests); defaults to
            using the pipeline schema.
        history_path: Override the configured history database path.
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

    history = QueryHistory(
        history_path if history_path is not None else settings.history_database_path,
        app.state.pipeline.executor.db_path,
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Provide a question between 1 and 4096 characters and a supported provider when specified."},
        )

    frontend = Path(__file__).resolve().parent / "frontend"
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    database_path = app.state.pipeline.executor.db_path
    workbench_html = (frontend / "index.html").read_text(encoding="utf-8").replace(
        "{{ examples_hidden }}", "" if database_path.resolve() == CHINOOK_PATH else " hidden"
    )
    workbench_html = workbench_html.replace("{{ database_name }}", escape(database_path.name))

    @app.get("/", include_in_schema=False, response_class=HTMLResponse)
    def workbench() -> HTMLResponse:
        return HTMLResponse(workbench_html)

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

    history_guard = [Depends(require_local_history)]

    @app.get("/history", dependencies=history_guard)
    def list_history() -> JSONResponse:
        try:
            return JSONResponse(history.list(), headers=NO_STORE)
        except HISTORY_ERRORS:
            raise HTTPException(503, "History is unavailable", headers=NO_STORE) from None

    @app.get("/history/{entry_id}", dependencies=history_guard)
    def get_history(entry_id: HistoryId) -> Response:
        try:
            entry = history.get(entry_id)
            if entry is None:
                raise HTTPException(404, "Saved result was not found", headers=NO_STORE)
            headers = dict(NO_STORE)
            if entry["choice"] is not None:
                headers["X-QueryMind-Clarification"] = entry["choice"]
            return Response(entry["payload"], media_type="application/json", headers=headers)
        except HISTORY_ERRORS:
            raise HTTPException(503, "History is unavailable", headers=NO_STORE) from None

    @app.delete("/history/{entry_id}", status_code=204, dependencies=history_guard)
    def delete_history(entry_id: HistoryId) -> Response:
        try:
            history.delete(entry_id)
            return Response(status_code=204, headers=NO_STORE)
        except HISTORY_ERRORS:
            raise HTTPException(503, "History is unavailable", headers=NO_STORE) from None

    @app.delete("/history", status_code=204, dependencies=history_guard)
    def clear_history() -> Response:
        try:
            history.clear()
            return Response(status_code=204, headers=NO_STORE)
        except HISTORY_ERRORS:
            raise HTTPException(503, "History is unavailable", headers=NO_STORE) from None

    @app.post("/query", response_model=QueryMindResult)
    def query(request: QueryRequest, http_request: Request) -> QueryMindResult | JSONResponse:
        """Run a natural-language question through the pipeline."""
        try:
            result = app.state.pipeline.run(
                request.question, provider=request.provider, clarification_choice=request.clarification_choice,
            )
            if not result.success:
                return result.model_copy(update={"question": None})
            # Serialize here so unexpected encoding errors get the same safe 500.
            response = JSONResponse(content=result.model_dump(mode="json"))
            if http_request.headers.get("X-QueryMind-History") == "save":
                response.headers.update(NO_STORE)
                try:
                    entry_id = history.save(
                        request.question, request.clarification_choice, response.body,
                    ) if is_local(http_request) else None
                except HISTORY_ERRORS:
                    entry_id = None
                if entry_id is None:
                    response.headers["X-QueryMind-History-Status"] = "not-saved"
                else:
                    response.headers["X-QueryMind-History-Id"] = str(entry_id)
            return response
        except Exception:
            return JSONResponse(status_code=500, content={"detail": "Internal query error"})

    return app


app = create_app()
