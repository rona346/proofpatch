from __future__ import annotations

import base64
import hashlib
import json

import httpx
import pytest
from app.verification.remote import RemoteIsolationBackend, create_remote_runner
from app.verification.runner import (
    RunnerUnavailable,
    SecureVerificationRunner,
    VerificationRequest,
)


def verification_request() -> VerificationRequest:
    return VerificationRequest(
        investigation_id="inv-1",
        patch_proposal_id=2,
        test_proposal_id=3,
        artifact_names=("source.py",),
        unified_diff="--- a/source.py\n+++ b/source.py\n@@ -1 +1 @@\n-x\n+y",
        test_code="def test_value():\n    assert True\n",
        artifact_contents=(("source.py", b"def value():\n    return 1\n"),),
    )


def backend(handler) -> RemoteIsolationBackend:
    return RemoteIsolationBackend(
        "https://runner.example/verify",
        "runner-secret",
        2,
        httpx.MockTransport(handler),
    )


def response_for(request: httpx.Request, **overrides: object) -> httpx.Response:
    payload = json.loads(request.content)
    result = {
        "job_id": payload["job_id"],
        "status": "verified",
        "outcome": "passed",
        "exit_code": 0,
        "output_summary": "1 passed",
        "runner_version": "e2b-2.68.0",
        "started_at": "start",
        "finished_at": "finish",
        "cleanup_confirmed": True,
        "patch_sha256": hashlib.sha256(payload["unified_diff"].encode()).hexdigest(),
        "test_sha256": hashlib.sha256(payload["test_code"].encode()).hexdigest(),
    }
    result.update(overrides)
    return httpx.Response(200, json=result)


def test_remote_success_requires_matching_job_and_exit_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer runner-secret"
        payload = json.loads(request.content)
        assert "C:\\" not in request.content.decode()
        assert base64.b64decode(payload["artifact"]["content_base64"]) == (
            b"def value():\n    return 1\n"
        )
        return response_for(request)

    result = SecureVerificationRunner(backend(handler)).run(verification_request())

    assert result.status == "verified"
    assert result.outcome == "passed"
    assert result.exit_code == 0


def test_remote_failure_is_not_verified() -> None:
    result = SecureVerificationRunner(
        backend(
            lambda request: response_for(
                request, status="not_verified", outcome="failed", exit_code=1
            )
        )
    ).run(verification_request())

    assert result.status == "not_verified"
    assert result.outcome == "failed"


def test_remote_timeout_fails_closed() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(RunnerUnavailable):
        backend(handler).run(verification_request())


def test_authentication_failure_fails_closed() -> None:
    with pytest.raises(RunnerUnavailable):
        backend(lambda _: httpx.Response(401, json={"error": "unauthorized"})).run(
            verification_request()
        )


def test_malformed_response_fails_closed() -> None:
    with pytest.raises(RunnerUnavailable):
        backend(lambda _: httpx.Response(200, json={"job_id": "wrong"})).run(
            verification_request()
        )


def test_job_identity_mismatch_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response_for(request, job_id="different-job")

    with pytest.raises(RunnerUnavailable):
        backend(handler).run(verification_request())


def test_cleanup_uncertainty_is_not_a_pass() -> None:
    result = backend(
        lambda request: response_for(request, cleanup_confirmed=False)
    ).run(verification_request())

    assert result.status == "not_verified"
    assert result.outcome == "runner_unavailable"


@pytest.mark.parametrize(
    "provenance",
    [
        {"patch_sha256": "0" * 64},
        {"patch_sha256": None},
        {"patch_sha256": "not-a-hash"},
    ],
)
def test_runner_provenance_mismatch_or_malformed_fails_closed(
    provenance: dict[str, object],
) -> None:
    with pytest.raises(RunnerUnavailable):
        backend(lambda request: response_for(request, **provenance)).run(verification_request())


def test_missing_runner_provenance_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        response = response_for(request)
        body = response.json()
        body.pop("test_sha256")
        return httpx.Response(200, json=body)

    with pytest.raises(RunnerUnavailable):
        backend(handler).run(verification_request())


def test_unconfigured_factory_preserves_unavailable_default() -> None:
    runner = create_remote_runner(None, None, 2)
    with pytest.raises(RunnerUnavailable):
        runner.run(verification_request())
