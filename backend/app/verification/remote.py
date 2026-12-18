"""Authenticated remote runner adapter for the separately isolated E2B service."""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.verification.runner import (
    IsolationBackend,
    RunnerUnavailable,
    UnsafeRunnerInput,
    VerificationRequest,
    VerificationResult,
    unavailable_result,
    validate_result,
    verification_hashes,
)

MAX_REMOTE_RESPONSE_BYTES = 64 * 1024
MAX_REMOTE_OUTPUT_BYTES = 1_000


class RemoteRunnerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    job_id: str = Field(min_length=1, max_length=80)
    status: str = Field(min_length=1, max_length=32)
    outcome: str = Field(min_length=1, max_length=32)
    exit_code: int | None = Field(default=None, ge=-1)
    output_summary: str = Field(max_length=MAX_REMOTE_OUTPUT_BYTES)
    runner_version: str = Field(min_length=1, max_length=120)
    started_at: str = Field(min_length=1, max_length=80)
    finished_at: str = Field(min_length=1, max_length=80)
    cleanup_confirmed: bool
    patch_sha256: str | None
    test_sha256: str | None


def _valid_endpoint(endpoint: str) -> bool:
    parsed = urlparse(endpoint)
    return parsed.scheme == "https" or (
        parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
    )


class RemoteIsolationBackend(IsolationBackend):
    """Call a configured runner service; never executes code in this process."""

    version = "remote-e2b"

    def __init__(
        self,
        endpoint: str,
        api_key: str,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not endpoint or not _valid_endpoint(endpoint) or not api_key:
            raise RunnerUnavailable("Remote runner configuration is unavailable.")
        if timeout_seconds <= 0:
            raise RunnerUnavailable("Remote runner timeout configuration is invalid.")
        self.endpoint = endpoint
        self._api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _payload(self, request: VerificationRequest, job_id: str) -> dict[str, Any]:
        if len(request.artifact_contents) != 1:
            raise UnsafeRunnerInput("Exactly one approved artifact is required.")
        name, content = request.artifact_contents[0]
        if request.artifact_names != (name,):
            raise UnsafeRunnerInput("Artifact metadata and content do not match.")
        return {
            "job_id": job_id,
            "investigation_id": request.investigation_id,
            "patch_proposal_id": request.patch_proposal_id,
            "test_proposal_id": request.test_proposal_id,
            "artifact": {
                "name": name,
                "content_base64": base64.b64encode(content).decode("ascii"),
            },
            "unified_diff": request.unified_diff,
            "test_code": request.test_code,
        }

    def run(self, request: VerificationRequest) -> VerificationResult:
        job_id = uuid4().hex
        payload = self._payload(request, job_id)
        try:
            with httpx.Client(
                timeout=self.timeout_seconds,
                transport=self.transport,
                follow_redirects=False,
            ) as client:
                response = client.post(
                    self.endpoint,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as error:
            raise RunnerUnavailable("The remote runner timed out.") from error
        except httpx.HTTPError as error:
            raise RunnerUnavailable("The remote runner is unavailable.") from error

        if response.status_code in {401, 403}:
            raise RunnerUnavailable("The remote runner rejected authentication.")
        if response.status_code >= 400 or len(response.content) > MAX_REMOTE_RESPONSE_BYTES:
            raise RunnerUnavailable("The remote runner returned an invalid response.")
        try:
            parsed = RemoteRunnerResponse.model_validate(response.json())
        except (ValueError, ValidationError) as error:
            raise RunnerUnavailable("The remote runner returned malformed data.") from error
        if parsed.job_id != job_id:
            raise RunnerUnavailable("The remote runner returned an unexpected job.")
        if not parsed.cleanup_confirmed:
            return unavailable_result("The remote runner did not confirm sandbox cleanup.")
        expected_patch_hash, expected_test_hash = verification_hashes(request)
        if parsed.patch_sha256 != expected_patch_hash or parsed.test_sha256 != expected_test_hash:
            raise RunnerUnavailable("The remote runner returned mismatched provenance.")
        result = VerificationResult(
            status=parsed.status,
            outcome=parsed.outcome,
            exit_code=parsed.exit_code,
            output_summary=parsed.output_summary,
            runner_version=parsed.runner_version,
            started_at=parsed.started_at,
            finished_at=parsed.finished_at,
            patch_sha256=parsed.patch_sha256,
            test_sha256=parsed.test_sha256,
        )
        try:
            validate_result(result)
        except UnsafeRunnerInput as error:
            raise RunnerUnavailable("The remote runner returned an unsafe result.") from error
        return result


def create_remote_runner(
    endpoint: str | None,
    api_key: str | None,
    timeout_seconds: float,
) -> IsolationBackend:
    """Keep the existing unavailable runner until complete configuration exists."""

    if not endpoint or not api_key:
        from app.verification.runner import UnavailableRunner

        return UnavailableRunner()
    try:
        return RemoteIsolationBackend(endpoint, api_key, timeout_seconds)
    except RunnerUnavailable:
        from app.verification.runner import UnavailableRunner

        return UnavailableRunner()
