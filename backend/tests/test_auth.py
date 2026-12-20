from __future__ import annotations

import hashlib
import sqlite3
import sys
import types
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.artifacts.intake import StoredArtifact
from app.auth import service
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository
from app.main import create_app
from app.settings import get_settings
from fastapi.testclient import TestClient


def _fake_argon(monkeypatch) -> None:
    class FakeHasher:
        def verify(self, _encoded: str, password: str) -> bool:
            return password == "correct"

    argon = types.ModuleType("argon2")
    argon.PasswordHasher = FakeHasher
    exceptions = types.ModuleType("argon2.exceptions")
    exceptions.InvalidHashError = ValueError
    exceptions.VerificationError = ValueError
    exceptions.VerifyMismatchError = ValueError
    monkeypatch.setitem(sys.modules, "argon2", argon)
    monkeypatch.setitem(sys.modules, "argon2.exceptions", exceptions)


def test_investigations_require_authentication(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_ENV", "production")
    monkeypatch.setenv("PROOFPATCH_CORS_ORIGINS", "https://client.example")
    monkeypatch.setenv("PROOFPATCH_DATABASE_URL", "")
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "db.sqlite3"))
    monkeypatch.setenv("PROOFPATCH_OWNER_PASSWORD_HASH", "$argon2id$placeholder")
    monkeypatch.setenv("PROOFPATCH_OWNER_EMAIL", "owner@example.com")
    with TestClient(create_app()) as client:
        assert client.get("/api/investigations").status_code == 401


def test_login_session_csrf_and_logout(tmp_path, monkeypatch) -> None:
    _fake_argon(monkeypatch)
    monkeypatch.setenv("PROOFPATCH_ENV", "production")
    monkeypatch.setenv("PROOFPATCH_CORS_ORIGINS", "https://client.example")
    monkeypatch.setenv("PROOFPATCH_DATABASE_URL", "")
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "db.sqlite3"))
    monkeypatch.setenv("PROOFPATCH_OWNER_PASSWORD_HASH", "$argon2id$placeholder")
    monkeypatch.setenv("PROOFPATCH_OWNER_EMAIL", "owner@example.com")
    with TestClient(create_app(), base_url="https://client.example") as client:
        login_payload = {"email": "owner@example.com", "password": "correct"}
        assert client.post("/api/auth/login", json=login_payload).status_code == 403
        denied = client.post(
            "/api/auth/login", json=login_payload, headers={"Origin": "https://evil.example"}
        )
        assert denied.status_code == 403
        logged_in = client.post(
            "/api/auth/login",
            json=login_payload,
            headers={"Origin": "https://client.example"},
        )
        assert logged_in.status_code == 200
        assert logged_in.headers["cache-control"] == "no-store"
        csrf = logged_in.json()["csrf_token"]
        assert client.get("/api/auth/session").status_code == 200
        assert client.post("/api/investigations", data={"error_log": "x"}).status_code == 403
        assert client.post(
            "/api/auth/logout",
            headers={"X-CSRF-Token": csrf, "Origin": "https://client.example"},
        ).status_code == 204
        assert client.get("/api/investigations").status_code == 401


def _configure_production(monkeypatch, database_path, *, samesite: str = "lax") -> None:
    monkeypatch.setenv("PROOFPATCH_ENV", "production")
    monkeypatch.setenv("PROOFPATCH_CORS_ORIGINS", "https://client.example")
    monkeypatch.setenv("PROOFPATCH_DATABASE_URL", "")
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(database_path))
    monkeypatch.setenv("PROOFPATCH_OWNER_PASSWORD_HASH", "$argon2id$placeholder")
    monkeypatch.setenv("PROOFPATCH_OWNER_EMAIL", "owner@example.com")
    monkeypatch.setenv("PROOFPATCH_AUTH_COOKIE_SECURE", "true")
    monkeypatch.setenv("PROOFPATCH_AUTH_COOKIE_SAMESITE", samesite)


def test_expired_session_is_deleted_before_authentication_rejection(tmp_path, monkeypatch) -> None:
    _fake_argon(monkeypatch)
    database = tmp_path / "expired.sqlite3"
    _configure_production(monkeypatch, database)
    with TestClient(create_app(), base_url="https://client.example") as client:
        logged_in = client.post(
            "/api/auth/login", json={"email": "owner@example.com", "password": "correct"},
            headers={"Origin": "https://client.example"},
        )
        assert logged_in.status_code == 200
        token = client.cookies.get("proofpatch_session")
        assert token
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with sqlite3.connect(database) as connection:
            connection.execute(
                "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
                ("2000-01-01T00:00:00+00:00", token_hash),
            )
        rejected = client.get("/api/auth/session")
        assert rejected.status_code == 401
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM auth_sessions WHERE token_hash = ?", (token_hash,)
        ).fetchone() is None


def test_login_rotates_session_and_invalidates_old_token(tmp_path, monkeypatch) -> None:
    _fake_argon(monkeypatch)
    database = tmp_path / "rotation.sqlite3"
    _configure_production(monkeypatch, database)
    with TestClient(create_app(), base_url="https://client.example") as client:
        first = client.post(
            "/api/auth/login", json={"email": "OWNER@EXAMPLE.COM", "password": "correct"},
            headers={"Origin": "https://client.example"},
        )
        old_token = client.cookies.get("proofpatch_session")
        old_csrf = first.json()["csrf_token"]
        second = client.post(
            "/api/auth/login", json={"email": "owner@example.com", "password": "correct"},
            headers={"Origin": "https://client.example"},
        )
        new_token = client.cookies.get("proofpatch_session")
        assert second.status_code == 200
        assert old_token and new_token and old_token != new_token
        assert second.json()["owner_id"] == "owner"
        assert client.get("/api/auth/session").status_code == 200

    with TestClient(create_app(), base_url="https://client.example") as old_client:
        old_client.cookies.set("proofpatch_session", old_token)
        old_client.cookies.set("proofpatch_csrf", old_csrf)
        assert old_client.get("/api/auth/session").status_code == 401


def test_production_session_cookie_security_attributes(tmp_path, monkeypatch) -> None:
    _fake_argon(monkeypatch)
    _configure_production(monkeypatch, tmp_path / "cookies.sqlite3", samesite="strict")
    monkeypatch.setenv("PROOFPATCH_SESSION_TTL_SECONDS", "3600")
    with TestClient(create_app(), base_url="https://client.example") as client:
        response = client.post(
            "/api/auth/login", json={"email": "owner@example.com", "password": "correct"},
            headers={"Origin": "https://client.example"},
        )
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(cookie for cookie in cookies if cookie.startswith("proofpatch_session="))
    csrf_cookie = next(cookie for cookie in cookies if cookie.startswith("proofpatch_csrf="))
    assert "Secure" in session_cookie
    assert "HttpOnly" in session_cookie
    assert "SameSite=strict" in session_cookie
    assert "Max-Age=3600" in session_cookie
    assert "Path=/" in session_cookie
    assert "HttpOnly" not in csrf_cookie


@pytest.mark.parametrize(
    "origin",
    [
        "https://",
        "https://client.example:invalid",
        "https://client.example:99999",
        "https://user:password@client.example",
        "https://client.example/path",
        "https://client.example?query=1",
        "http://client.example",
        "https://client_example",
    ],
)
def test_production_cors_rejects_malformed_or_non_https_origins(monkeypatch, origin) -> None:
    monkeypatch.setenv("PROOFPATCH_ENV", "production")
    monkeypatch.setenv("PROOFPATCH_CORS_ORIGINS", origin)
    monkeypatch.setenv("PROOFPATCH_AUTH_COOKIE_SECURE", "true")
    monkeypatch.setenv("PROOFPATCH_OWNER_EMAIL", "owner@example.com")
    with pytest.raises(ValueError):
        get_settings()


def test_production_cors_accepts_exact_https_origin(monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_ENV", "production")
    monkeypatch.setenv("PROOFPATCH_CORS_ORIGINS", "https://client.example:8443")
    monkeypatch.setenv("PROOFPATCH_AUTH_COOKIE_SECURE", "true")
    monkeypatch.setenv("PROOFPATCH_OWNER_EMAIL", "owner@example.com")
    settings = get_settings()
    assert settings.cors_origins == ("https://client.example:8443",)


def test_development_cors_preserves_loopback_http_origins(monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_ENV", "development")
    monkeypatch.setenv(
        "PROOFPATCH_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    monkeypatch.setenv("PROOFPATCH_AUTH_COOKIE_SECURE", "false")
    settings = get_settings()
    assert settings.cors_origins == ("http://localhost:5173", "http://127.0.0.1:5173")


def test_login_rejects_wrong_email_and_password(tmp_path, monkeypatch) -> None:
    _fake_argon(monkeypatch)
    _configure_production(monkeypatch, tmp_path / "credentials.sqlite3")
    with TestClient(create_app(), base_url="https://client.example") as client:
        wrong_email = client.post(
            "/api/auth/login", json={"email": "other@example.com", "password": "correct"},
            headers={"Origin": "https://client.example"},
        )
        wrong_password = client.post(
            "/api/auth/login", json={"email": "owner@example.com", "password": "wrong"},
            headers={"Origin": "https://client.example"},
        )
    assert wrong_email.status_code == 401
    assert wrong_password.status_code == 401


def test_production_owner_email_is_required_and_normalized(monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_ENV", "production")
    monkeypatch.setenv("PROOFPATCH_CORS_ORIGINS", "https://client.example")
    monkeypatch.setenv("PROOFPATCH_AUTH_COOKIE_SECURE", "true")
    monkeypatch.delenv("PROOFPATCH_OWNER_EMAIL", raising=False)
    with pytest.raises(ValueError, match="owner email"):
        get_settings()

    monkeypatch.setenv("PROOFPATCH_OWNER_EMAIL", "  Owner@Example.COM ")
    assert get_settings().owner_email == "owner@example.com"


def test_custom_owner_mutations_and_restart_preserve_assignment(tmp_path) -> None:
    database = tmp_path / "db.sqlite3"
    initialize_database(database, "primary-owner")
    repository = InvestigationRepository(database)
    artifact = StoredArtifact("artifact", "source.py", 1, "x", False, "a" * 64)
    evidence = EvidenceRecord(
        "evidence", "source_snippet", "artifact", "source.py", 1, 1, "x", "test"
    )
    repository.create("investigation", [artifact], [evidence], owner_id="primary-owner")
    hypothesis = repository.replace_hypotheses(
        "investigation", [("claim", "reason", ["evidence"], "low")], owner_id="primary-owner"
    )[0]
    proposal = repository.add_proposal(
        "investigation", hypothesis.id, "artifact", ["evidence"], 1, 1, "reason", "diff",
        owner_id="primary-owner",
    )
    test = repository.add_test_proposal(
        "investigation", proposal.id, hypothesis.id, ["evidence"], "purpose", "expected",
        "pytest", "assert True", owner_id="primary-owner",
    )
    run = repository.add_verification_run(
        "investigation", proposal.id, test.id, "not_verified", "runner_unavailable", None,
        "safe", "runner", "start", "finish", "diff", "assert True",
        hashlib.sha256(b"diff").hexdigest(),
        hashlib.sha256(b"assert True").hexdigest(), owner_id="primary-owner",
    )
    assert run.id > 0
    initialize_database(database, "primary-owner")
    assert repository.get("investigation", "primary-owner") is not None
    assert repository.get("investigation", "other-owner") is None


def test_repository_mutations_require_explicit_non_empty_owner(tmp_path) -> None:
    repository = InvestigationRepository(tmp_path / "db.sqlite3")

    with pytest.raises(TypeError):
        repository.create("missing", [], [])
    with pytest.raises(TypeError):
        repository.replace_hypotheses("missing", [])
    with pytest.raises(TypeError):
        repository.add_proposal("missing", 1, "artifact", [], 1, 1, "reason", "diff")
    with pytest.raises(TypeError):
        repository.add_test_proposal(
            "missing", 1, 1, [], "purpose", "expected", "pytest", "test"
        )
    with pytest.raises(TypeError):
        repository.add_verification_run(
            "missing", 1, 1, "not_verified", "runner_unavailable", None,
            "summary", "runner", "start", "finish", "diff", "test",
            hashlib.sha256(b"diff").hexdigest(), hashlib.sha256(b"test").hexdigest(),
        )

    with pytest.raises(ValueError, match="owner_id is required"):
        repository.create("empty", [], [], owner_id=" ")
    with pytest.raises(ValueError, match="owner_id is required"):
        repository.replace_hypotheses("empty", [], owner_id="")
    with pytest.raises(ValueError, match="owner_id is required"):
        repository.add_proposal("empty", 1, "artifact", [], 1, 1, "reason", "diff", owner_id="")
    with pytest.raises(ValueError, match="owner_id is required"):
        repository.add_test_proposal(
            "empty", 1, 1, [], "purpose", "expected", "pytest", "test", owner_id=""
        )
    with pytest.raises(ValueError, match="owner_id is required"):
        repository.add_verification_run(
            "empty", 1, 1, "not_verified", "runner_unavailable", None,
            "summary", "runner", "start", "finish", "diff", "test",
            hashlib.sha256(b"diff").hexdigest(), hashlib.sha256(b"test").hexdigest(),
            owner_id="",
        )


def test_wrong_owner_cannot_mutate_existing_records(tmp_path) -> None:
    database = tmp_path / "db.sqlite3"
    initialize_database(database)
    repository = InvestigationRepository(database)
    artifact = StoredArtifact("artifact", "source.py", 1, "", False, "a" * 64)
    evidence = EvidenceRecord(
        "evidence", "source_snippet", "artifact", "source.py", 1, 1, "x", "test"
    )
    repository.create("owned", [artifact], [evidence], owner_id="owner-a")

    with pytest.raises(KeyError):
        repository.replace_hypotheses(
            "owned", [("claim", "reason", ["evidence"], "low")], owner_id="owner-b"
        )
    detail = repository.get("owned", "owner-a")
    assert detail is not None and detail.hypotheses == []

    hypothesis = repository.replace_hypotheses(
        "owned", [("claim", "reason", ["evidence"], "low")], owner_id="owner-a"
    )[0]
    with pytest.raises(KeyError):
        repository.add_proposal(
            "owned", hypothesis.id, "artifact", ["evidence"], 1, 1, "reason", "diff",
            owner_id="owner-b",
        )
    detail = repository.get("owned", "owner-a")
    assert detail is not None and detail.proposals == []


def test_legacy_owner_backfill_runs_once(tmp_path) -> None:
    database = tmp_path / "legacy.sqlite3"
    initialize_database(database)
    repository = InvestigationRepository(database)
    repository.create("legacy", [], [], owner_id="owner")
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_metadata WHERE key = 'auth_schema_version'")
    initialize_database(database, "primary-owner")
    assert repository.get("legacy", "primary-owner") is not None
    repository.create("separate", [], [], owner_id="separate-owner")
    initialize_database(database, "primary-owner")
    assert repository.get("separate", "separate-owner") is not None


def test_rate_limit_boundary_and_concurrent_updates(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "db.sqlite3"))
    monkeypatch.setenv("PROOFPATCH_DATABASE_URL", "")
    monkeypatch.setenv("PROOFPATCH_AUTH_RATE_LIMIT_ATTEMPTS", "5")
    initialize_database(tmp_path / "db.sqlite3")
    settings = get_settings()

    def attempt() -> str:
        try:
            service._record_login_attempt(settings, "owner")
            return "accepted"
        except service.LoginRateLimited:
            return "limited"

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: attempt(), range(8)))
    assert results.count("accepted") == 5
    assert results.count("limited") == 3


def test_real_argon2id_hash_verification() -> None:
    from argon2 import PasswordHasher

    password_hasher = PasswordHasher()
    encoded = password_hasher.hash("proofpatch-test-password")
    assert encoded.startswith("$argon2id$")
    assert password_hasher.verify(encoded, "proofpatch-test-password")
