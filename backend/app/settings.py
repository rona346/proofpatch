"""Runtime configuration read from server-side environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Server configuration. Secrets remain backend-only."""

    app_name: str
    database_path: Path
    artifacts_path: Path
    cors_origins: tuple[str, ...]
    openrouter_api_key: str | None
    openrouter_model: str
    openrouter_timeout_seconds: float
    runner_url: str | None
    runner_api_key: str | None
    runner_timeout_seconds: float


def get_settings() -> Settings:
    """Read configuration without loading or exposing frontend variables."""

    database_path = Path(
        os.getenv("PROOFPATCH_DATABASE_PATH", "./data/proofpatch.sqlite3")
    ).expanduser()
    artifacts_path = Path(os.getenv("PROOFPATCH_ARTIFACTS_PATH", "./data/artifacts")).expanduser()
    cors_origins = tuple(
        origin.strip()
        for origin in os.getenv(
            "PROOFPATCH_CORS_ORIGINS",
            "http://127.0.0.1:5173,http://localhost:5173",
        ).split(",")
        if origin.strip()
    )
    return Settings(
        app_name=os.getenv("PROOFPATCH_APP_NAME", "ProofPatch API"),
        database_path=database_path,
        artifacts_path=artifacts_path,
        cors_origins=cors_origins,
        openrouter_api_key=os.getenv("PROOFPATCH_OPENROUTER_API_KEY") or None,
        openrouter_model=os.getenv("PROOFPATCH_OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        openrouter_timeout_seconds=float(os.getenv("PROOFPATCH_OPENROUTER_TIMEOUT_SECONDS", "20")),
        runner_url=os.getenv("PROOFPATCH_RUNNER_URL") or None,
        runner_api_key=os.getenv("PROOFPATCH_RUNNER_API_KEY") or None,
        runner_timeout_seconds=float(os.getenv("PROOFPATCH_RUNNER_TIMEOUT_SECONDS", "35")),
    )
