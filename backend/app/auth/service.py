"""Backend-only opaque session authentication and CSRF validation."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response

from app.investigations.repository import InvestigationRepository
from app.settings import normalize_owner_email

SESSION_COOKIE = "proofpatch_session"
CSRF_HEADER = "X-CSRF-Token"

@dataclass(frozen=True)
class AuthSession:
    owner_id: str
    csrf_token: str
    expires_at: str


class LoginRateLimited(Exception):
    """Raised when the database-backed login limiter blocks a subject."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _row_value(row, key: str, index: int = 0):
    return row[key] if isinstance(row, dict) else row[index]


def _repository(settings) -> InvestigationRepository:
    return InvestigationRepository(settings.database_url or settings.database_path)


def _commit(connection, repository: InvestigationRepository) -> None:
    if repository._is_postgres:  # noqa: SLF001 - shared persistence adapter
        connection._connection.commit()  # noqa: SLF001 - wrapper exposes the transaction
    else:
        connection.commit()


def _record_login_attempt(settings, subject: str) -> None:
    now = _now()
    window = timedelta(seconds=settings.auth_rate_limit_window_seconds)
    blocked_until = now + window
    repository = _repository(settings)
    with repository._connect() as connection:  # noqa: SLF001 - shared persistence adapter
        connection.execute("BEGIN IMMEDIATE" if not repository._is_postgres else "BEGIN")
        if repository._is_postgres:
            connection.execute(
                "INSERT INTO auth_login_attempts "
                "(subject, window_started_at, attempt_count, blocked_until) "
                "VALUES (?, ?, 0, NULL) ON CONFLICT (subject) DO NOTHING",
                (subject, _iso(now)),
            )
        row = connection.execute(
            "SELECT window_started_at, attempt_count, blocked_until "
            "FROM auth_login_attempts WHERE subject = ?"
            + (" FOR UPDATE" if repository._is_postgres else ""),
            (subject,),
        ).fetchone()
        if row is None:
            connection.execute(
                "INSERT INTO auth_login_attempts "
                "(subject, window_started_at, attempt_count, blocked_until) VALUES (?, ?, ?, ?)",
                (subject, _iso(now), 1, None),
            )
            return
        started = datetime.fromisoformat(_row_value(row, "window_started_at"))
        previous_block = _row_value(row, "blocked_until", 2)
        if previous_block:
            blocked = datetime.fromisoformat(previous_block)
            if now < blocked:
                raise LoginRateLimited
        if now - started >= window:
            connection.execute(
                "UPDATE auth_login_attempts SET window_started_at = ?, attempt_count = 1, "
                "blocked_until = NULL WHERE subject = ?",
                (_iso(now), subject),
            )
            return
        attempts = int(_row_value(row, "attempt_count", 1)) + 1
        new_block = _iso(blocked_until) if attempts >= settings.auth_rate_limit_attempts else None
        connection.execute(
            "UPDATE auth_login_attempts SET attempt_count = ?, blocked_until = ? "
            "WHERE subject = ?",
            (attempts, new_block, subject),
        )
        if attempts > settings.auth_rate_limit_attempts:
            raise LoginRateLimited


def _clear_login_attempts(settings, subject: str) -> None:
    repository = _repository(settings)
    with repository._connect() as connection:
        connection.execute("DELETE FROM auth_login_attempts WHERE subject = ?", (subject,))


def login(
    settings, email: str, password: str, response: Response, existing_token: str | None = None
) -> AuthSession:
    """Verify the configured Argon2id hash and issue a fresh opaque session."""

    submitted_email = normalize_owner_email(email)
    configured_email = settings.owner_email
    if not configured_email or not settings.owner_password_hash:
        raise HTTPException(status_code=503, detail="Authentication is not configured.")
    if not settings.owner_password_hash.startswith("$argon2id$"):
        raise HTTPException(status_code=503, detail="Authentication is misconfigured.")
    try:
        from argon2 import PasswordHasher
        from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
    except ImportError as error:
        raise HTTPException(status_code=503, detail="Authentication is unavailable.") from error
    try:
        password_hasher = PasswordHasher()
        _record_login_attempt(settings, "owner")
        valid_email = secrets.compare_digest(submitted_email or "", configured_email)
        valid_password = password_hasher.verify(settings.owner_password_hash, password)
    except LoginRateLimited:
        raise HTTPException(status_code=429, detail="Too many login attempts.") from None
    except (VerificationError, VerifyMismatchError, InvalidHashError):
        raise HTTPException(status_code=401, detail="Invalid credentials.") from None
    if not valid_email or not valid_password:
        raise HTTPException(status_code=401, detail="Invalid credentials.")

    _clear_login_attempts(settings, "owner")
    now = _now()
    expires = now + timedelta(seconds=settings.session_ttl_seconds)
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    repository = _repository(settings)
    with repository._connect() as connection:
        if existing_token:
            connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (_hash(existing_token),)
            )
        connection.execute(
            "INSERT INTO auth_sessions "
            "(token_hash, owner_id, csrf_token_hash, created_at, expires_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                _hash(raw_token), settings.owner_id, _hash(csrf_token),
                _iso(now), _iso(expires), _iso(now),
            ),
        )
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
        max_age=settings.session_ttl_seconds,
        path="/",
    )
    response.set_cookie(
        "proofpatch_csrf",
        csrf_token,
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
        max_age=settings.session_ttl_seconds,
        path="/",
    )
    return AuthSession(settings.owner_id, csrf_token, _iso(expires))


def current_session(settings, request: Request) -> AuthSession:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Authentication required.")
    repository = _repository(settings)
    now = _now()
    with repository._connect() as connection:
        row = connection.execute(
            "SELECT owner_id, csrf_token_hash, expires_at FROM auth_sessions WHERE token_hash = ?",
            (_hash(raw_token),),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        if _row_value(row, "owner_id") != settings.owner_id:
            connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (_hash(raw_token),)
            )
            _commit(connection, repository)
            raise HTTPException(status_code=401, detail="Authentication required.")
        expires_at = datetime.fromisoformat(_row_value(row, "expires_at", 2))
        if expires_at <= now:
            connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (_hash(raw_token),)
            )
            _commit(connection, repository)
            raise HTTPException(status_code=401, detail="Session expired.")
        connection.execute(
            "UPDATE auth_sessions SET last_seen_at = ? WHERE token_hash = ?",
            (_iso(now), _hash(raw_token)),
        )
        csrf_cookie = request.cookies.get("proofpatch_csrf", "")
        if not csrf_cookie or not secrets.compare_digest(
            _hash(csrf_cookie), _row_value(row, "csrf_token_hash", 1)
        ):
            raise HTTPException(status_code=401, detail="Session is incomplete.")
        return AuthSession(_row_value(row, "owner_id"), csrf_cookie, _iso(expires_at))


def require_origin(settings, request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin or origin not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Origin is not allowed.")


def require_authenticated(request: Request) -> AuthSession:
    from app.settings import get_settings

    return current_session(get_settings(), request)


def require_state_change(request: Request) -> AuthSession:
    from app.settings import get_settings

    settings = get_settings()
    session = current_session(settings, request)
    require_origin(settings, request)
    supplied = request.headers.get(CSRF_HEADER, "")
    if not supplied or not secrets.compare_digest(supplied, session.csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    return session


def logout(settings, request: Request, response: Response) -> None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        with _repository(settings)._connect() as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (_hash(raw_token),)
            )
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie("proofpatch_csrf", path="/")
