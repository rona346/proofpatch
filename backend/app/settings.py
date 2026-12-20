"""Runtime configuration read from server-side environment variables."""

from __future__ import annotations

import ipaddress
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if "pytest" not in sys.modules or os.getenv("PROOFPATCH_LOAD_DOTENV", "true").lower() == "true":
    load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Server configuration. Secrets remain backend-only."""

    app_name: str
    database_path: Path
    database_url: str | None
    artifacts_path: Path
    artifact_backend: str
    s3_endpoint_url: str | None
    s3_bucket: str | None
    s3_region: str | None
    s3_access_key_id: str | None
    s3_secret_access_key: str | None
    cors_origins: tuple[str, ...]
    openrouter_api_key: str | None
    openrouter_model: str
    openrouter_timeout_seconds: float
    runner_url: str | None
    runner_api_key: str | None
    runner_timeout_seconds: float
    owner_id: str
    owner_email: str | None
    owner_password_hash: str | None
    session_ttl_seconds: int
    auth_cookie_secure: bool
    auth_cookie_samesite: str
    auth_rate_limit_attempts: int
    auth_rate_limit_window_seconds: int


_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_OWNER_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_owner_email(value: str | None) -> str | None:
    """Normalize the configured/login email without exposing it."""

    if value is None:
        return None
    normalized = value.strip().casefold()
    return normalized or None


def _valid_owner_email(value: str | None) -> bool:
    return value is not None and len(value) <= 254 and bool(_OWNER_EMAIL.fullmatch(value))


def _valid_origin_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        labels = hostname.split(".")
        return len(hostname) <= 253 and all(_HOST_LABEL.fullmatch(label) for label in labels)


def _validate_cors_origins(origins: tuple[str, ...], environment: str, secure: bool) -> None:
    """Accept exact origins only; local HTTP is limited to loopback development origins."""

    for origin in origins:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or not _valid_origin_host(parsed.hostname)
        ):
            raise ValueError("CORS origins must be exact scheme-and-host origins.")
        try:
            parsed.port
        except ValueError as error:
            raise ValueError("CORS origins must use valid ports.") from error
        if parsed.netloc.endswith(":"):
            raise ValueError("CORS origins must use valid ports.")
        hostname = parsed.hostname or ""
        loopback = hostname in {"localhost", "127.0.0.1", "::1"}
        if parsed.scheme == "http" and (environment == "production" or not loopback):
            raise ValueError("HTTP CORS origins are limited to localhost development.")
        if secure and parsed.scheme != "https":
            raise ValueError("Secure deployments require HTTPS CORS origins.")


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
    environment = os.getenv("PROOFPATCH_ENV", "development").strip().lower()
    cookie_secure = os.getenv(
        "PROOFPATCH_AUTH_COOKIE_SECURE", "false" if environment == "development" else "true"
    ).lower() == "true"
    cookie_samesite = os.getenv("PROOFPATCH_AUTH_COOKIE_SAMESITE", "lax").lower()
    if cookie_samesite not in {"lax", "strict", "none"}:
        raise ValueError("PROOFPATCH_AUTH_COOKIE_SAMESITE must be lax, strict, or none.")
    if cookie_samesite == "none" and not cookie_secure:
        raise ValueError("SameSite=None requires Secure cookies.")
    if environment == "production" and not cookie_secure:
        raise ValueError("Production sessions require Secure cookies.")
    owner_email = normalize_owner_email(os.getenv("PROOFPATCH_OWNER_EMAIL"))
    if environment == "production" and not _valid_owner_email(owner_email):
        raise ValueError("Production authentication requires a valid owner email.")
    _validate_cors_origins(cors_origins, environment, cookie_secure)
    return Settings(
        app_name=os.getenv("PROOFPATCH_APP_NAME", "ProofPatch API"),
        database_path=database_path,
        database_url=os.getenv("PROOFPATCH_DATABASE_URL") or None,
        artifacts_path=artifacts_path,
        artifact_backend=os.getenv("PROOFPATCH_ARTIFACT_BACKEND", "filesystem").strip().lower(),
        s3_endpoint_url=os.getenv("PROOFPATCH_S3_ENDPOINT_URL") or None,
        s3_bucket=os.getenv("PROOFPATCH_S3_BUCKET") or None,
        s3_region=os.getenv("PROOFPATCH_S3_REGION") or None,
        s3_access_key_id=os.getenv("PROOFPATCH_S3_ACCESS_KEY_ID") or None,
        s3_secret_access_key=os.getenv("PROOFPATCH_S3_SECRET_ACCESS_KEY") or None,
        cors_origins=cors_origins,
        openrouter_api_key=os.getenv("PROOFPATCH_OPENROUTER_API_KEY") or None,
        openrouter_model=os.getenv("PROOFPATCH_OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        openrouter_timeout_seconds=float(os.getenv("PROOFPATCH_OPENROUTER_TIMEOUT_SECONDS", "20")),
        runner_url=os.getenv("PROOFPATCH_RUNNER_URL") or None,
        runner_api_key=os.getenv("PROOFPATCH_RUNNER_API_KEY") or None,
        runner_timeout_seconds=float(os.getenv("PROOFPATCH_RUNNER_TIMEOUT_SECONDS", "35")),
        owner_id=os.getenv("PROOFPATCH_OWNER_ID", "owner").strip() or "owner",
        owner_email=owner_email,
        owner_password_hash=os.getenv("PROOFPATCH_OWNER_PASSWORD_HASH") or None,
        session_ttl_seconds=min(
            86_400, max(300, int(os.getenv("PROOFPATCH_SESSION_TTL_SECONDS", "28800")))
        ),
        auth_cookie_secure=cookie_secure,
        auth_cookie_samesite=cookie_samesite,
        auth_rate_limit_attempts=max(1, int(os.getenv("PROOFPATCH_AUTH_RATE_LIMIT_ATTEMPTS", "5"))),
        auth_rate_limit_window_seconds=max(
            60, int(os.getenv("PROOFPATCH_AUTH_RATE_LIMIT_WINDOW_SECONDS", "900"))
        ),
    )
