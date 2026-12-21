"""Central configuration for QueryMind.

Values come from environment variables (optionally loaded from a .env
file) with sensible defaults, so modules stay stateless and testable.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Root of the project (parent of the src/ package).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHINOOK_PATH = PROJECT_ROOT / "database" / "Chinook_Sqlite.sqlite"

# Load .env if present; a missing file is a no-op.
load_dotenv(PROJECT_ROOT / ".env")


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return int(value) if value not in (None, "") else default


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value not in (None, "") else default


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value in (None, ""):
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the QueryMind MVP."""

    database_path: Path
    max_sample_values: int
    max_distinct_threshold: int
    llm_provider: str
    llm_model: str
    llm_api_key: str = field(repr=False)
    llm_base_url: str
    llm_timeout_seconds: float
    max_result_rows: int
    query_timeout_seconds: float
    max_refinement_attempts: int
    enable_explanation: bool
    log_level: str = "INFO"
    log_format: str = "json"
    groq_api_key: str = field(default="", repr=False)
    groq_model: str = "openai/gpt-oss-20b"
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.5-flash-lite"
    embedding_model_dir: Path | None = None
    history_database_path: Path = PROJECT_ROOT / "database" / "query-history.sqlite"


def _load_settings() -> Settings:
    """Build Settings from environment variables (used by tests too)."""
    return Settings(
        database_path=Path(
            os.getenv("DATABASE_PATH", str(CHINOOK_PATH))
        ),
        history_database_path=Path(os.getenv("HISTORY_DATABASE_PATH", str(Settings.history_database_path))),
        max_sample_values=_env_int("MAX_SAMPLE_VALUES", 10),
        max_distinct_threshold=_env_int("MAX_DISTINCT_THRESHOLD", 20),
        llm_provider=os.getenv("LLM_PROVIDER", "fake"),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_timeout_seconds=_env_float("LLM_TIMEOUT_SECONDS", 15.0),
        max_result_rows=_env_int("MAX_RESULT_ROWS", 100),
        query_timeout_seconds=_env_float("QUERY_TIMEOUT_SECONDS", 10.0),
        max_refinement_attempts=_env_int("MAX_REFINEMENT_ATTEMPTS", 2),
        enable_explanation=_env_bool("ENABLE_EXPLANATION", True),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        log_format=os.getenv("LOG_FORMAT", "json"),
        groq_api_key=os.getenv("GROQ_API_KEY", ""),
        groq_model=os.getenv("GROQ_MODEL", Settings.groq_model),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", Settings.gemini_model),
        embedding_model_dir=Path(model_dir) if (model_dir := os.getenv("EMBEDDING_MODEL_DIR")) else None,
    )


settings = _load_settings()
