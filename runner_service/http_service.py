"""Authenticated HTTP boundary for the standalone E2B runner."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .e2b_lifecycle import E2BConfig, LifecycleUnavailable
from .patch_application import ArtifactInput, PatchInputError
from .regression_execution import RegressionExecutionJob, run_regression_test

MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_BASE64_BYTES = 1_450_000
MAX_OUTPUT_BYTES = 1_000


class ArtifactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=MAX_BASE64_BYTES)


class RunnerJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    job_id: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9._-]+$",
    )
    investigation_id: str = Field(min_length=1, max_length=120)
    patch_proposal_id: int = Field(ge=1)
    test_proposal_id: int = Field(ge=1)
    artifact: ArtifactRequest
    unified_diff: str = Field(min_length=1, max_length=12_000)
    test_code: str = Field(min_length=1, max_length=8_000)


class RunnerJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    job_id: str
    status: str
    outcome: str
    exit_code: int | None
    output_summary: str
    runner_version: str
    started_at: str
    finished_at: str
    cleanup_confirmed: bool
    patch_sha256: str | None
    test_sha256: str | None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unavailable(job_id: str, message: str, started_at: str) -> RunnerJobResponse:
    return RunnerJobResponse(
        job_id=job_id,
        status="not_verified",
        outcome="runner_unavailable",
        exit_code=None,
        output_summary=message[:MAX_OUTPUT_BYTES],
        runner_version="e2b-2.68.0",
        started_at=started_at,
        finished_at=_now(),
        cleanup_confirmed=False,
        patch_sha256=None,
        test_sha256=None,
    )


def _authenticate(request: Request) -> None:
    expected = os.getenv("RUNNER_SERVICE_TOKEN", "")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Runner authentication is not configured.",
        )
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Runner authentication failed.",
        )


def _decode_artifact(content_base64: str) -> bytes:
    try:
        content = base64.b64decode(content_base64, validate=True)
    except (ValueError, binascii.Error) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Artifact encoding is invalid.",
        ) from error
    if not content or len(content) > 1 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Artifact content exceeds the configured limit.",
        )
    return content


def create_app() -> FastAPI:
    application = FastAPI(title="ProofPatch Isolated Runner")

    @application.middleware("http")
    async def enforce_request_limit(request: Request, call_next):
        if request.method == "POST" and request.url.path == "/v1/verify":
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    if int(content_length) > MAX_REQUEST_BYTES:
                        return JSONResponse(
                            status_code=413,
                            content={"detail": "Runner request exceeds the size limit."},
                        )
                except ValueError:
                    return JSONResponse(
                        status_code=400,
                        content={"detail": "Malformed request."},
                    )
            body = await request.body()
            if len(body) > MAX_REQUEST_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Runner request exceeds the size limit."},
                )
        return await call_next(request)

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, _error: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"detail": "Runner request is malformed."},
        )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/ready")
    def ready() -> JSONResponse:
        configured = bool(os.getenv("RUNNER_SERVICE_TOKEN")) and bool(os.getenv("E2B_API_KEY"))
        if not configured:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return JSONResponse(status_code=200, content={"status": "ready"})

    @application.post("/v1/verify", response_model=RunnerJobResponse)
    def verify(request: Request, job: RunnerJobRequest) -> RunnerJobResponse:
        _authenticate(request)
        started_at = _now()
        try:
            content = _decode_artifact(job.artifact.content_base64)
            result = run_regression_test(
                RegressionExecutionJob(
                    artifact=ArtifactInput(job.artifact.name, content),
                    unified_diff=job.unified_diff,
                    test_code=job.test_code,
                ),
                E2BConfig.from_environment(),
            )
        except (PatchInputError, ValidationError) as error:
            raise HTTPException(
                status_code=422, detail="Runner request failed safety validation."
            ) from error
        except (LifecycleUnavailable, TimeoutError):
            return _unavailable(job.job_id, "Isolated runner unavailable.", started_at)
        except Exception:
            # An unexpected SDK/provider failure must fail closed and must not
            # leak exception details or accidentally become a verification.
            return _unavailable(job.job_id, "Isolated runner unavailable.", started_at)
        if not result.cleanup_confirmed:
            return _unavailable(job.job_id, "Sandbox cleanup was not confirmed.", started_at)
        expected_patch_hash = hashlib.sha256(job.unified_diff.encode("utf-8")).hexdigest()
        expected_test_hash = hashlib.sha256(job.test_code.encode("utf-8")).hexdigest()
        if result.outcome != "runner_unavailable" and (
            result.patch_sha256 != expected_patch_hash
            or result.test_sha256 != expected_test_hash
        ):
            return _unavailable(job.job_id, "Runner provenance could not be confirmed.", started_at)
        if result.outcome == "passed" and result.exit_code != 0:
            return _unavailable(job.job_id, "Runner returned an invalid pass result.", started_at)
        return RunnerJobResponse(
            job_id=job.job_id,
            status="verified" if result.outcome == "passed" else "not_verified",
            outcome=result.outcome,
            exit_code=result.exit_code,
            output_summary=result.output_summary[:MAX_OUTPUT_BYTES],
            runner_version=result.runner_version,
            started_at=started_at,
            finished_at=_now(),
            cleanup_confirmed=True,
            patch_sha256=result.patch_sha256,
            test_sha256=result.test_sha256,
        )

    return application


app = create_app()
