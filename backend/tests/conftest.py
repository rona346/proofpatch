"""Explicit test application overrides and isolated environment setup."""

import os
from pathlib import Path

import pytest
from dotenv import dotenv_values

os.environ["PROOFPATCH_LOAD_DOTENV"] = "false"
os.environ["PROOFPATCH_ENV"] = "development"
os.environ.pop("PROOFPATCH_DATABASE_URL", None)

_test_env = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
if not os.environ.get("PROOFPATCH_TEST_DATABASE_URL"):
    _test_database_url = _test_env.get("PROOFPATCH_TEST_DATABASE_URL")
    if _test_database_url:
        os.environ["PROOFPATCH_TEST_DATABASE_URL"] = _test_database_url

from app.auth.service import AuthSession, require_authenticated, require_state_change  # noqa: E402
from app.main import create_app  # noqa: E402


def create_test_app():
    application = create_app()
    session = AuthSession("owner", "test-csrf", "")
    application.dependency_overrides[require_authenticated] = lambda: session
    application.dependency_overrides[require_state_change] = lambda: session
    return application


@pytest.fixture(autouse=True)
def _test_auth_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROOFPATCH_DATABASE_URL", raising=False)
    monkeypatch.setenv("PROOFPATCH_ARTIFACT_BACKEND", "filesystem")
