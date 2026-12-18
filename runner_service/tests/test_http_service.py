from __future__ import annotations

import base64
import hashlib

import pytest
from fastapi.testclient import TestClient

from runner_service import http_service
from runner_service.regression_execution import RegressionExecutionResult


def payload() -> dict[str, object]:
    return {
        "job_id": "job-1",
        "investigation_id": "inv-1",
        "patch_proposal_id": 2,
        "test_proposal_id": 3,
        "artifact": {
            "name": "source.py",
            "content_base64": base64.b64encode(b"def value():\n    return 1\n").decode(),
        },
        "unified_diff": "--- a/source.py\n+++ b/source.py\n@@ -1 +1 @@\n-x\n+y",
        "test_code": "def test_value():\n    assert True\n",
    }


def result_for(job, outcome: str, exit_code: int | None) -> RegressionExecutionResult:
    return RegressionExecutionResult(
        outcome,
        exit_code,
        "safe summary",
        "e2b-2.68.0",
        True,
        hashlib.sha256(job.unified_diff.encode()).hexdigest(),
        hashlib.sha256(job.test_code.encode()).hexdigest(),
    )


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("RUNNER_SERVICE_TOKEN", "runner-token")
    monkeypatch.setenv("E2B_API_KEY", "e2b-token")
    return TestClient(http_service.create_app())


def test_health_is_public_and_ready_is_secret_free(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_missing_authentication_is_rejected(client: TestClient) -> None:
    response = client.post("/v1/verify", json=payload())
    assert response.status_code == 401


def test_malformed_request_is_generic_and_does_not_echo_content(client: TestClient) -> None:
    invalid = payload()
    invalid["unexpected"] = "secret source"
    response = client.post(
        "/v1/verify",
        json=invalid,
        headers={"Authorization": "Bearer runner-token"},
    )
    assert response.status_code == 422
    assert "secret source" not in response.text


def test_success_returns_actual_runner_result(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        http_service,
        "run_regression_test",
        lambda job, config: RegressionExecutionResult(
            "passed", 0, "1 passed", "e2b-2.68.0", True,
            hashlib.sha256(job.unified_diff.encode()).hexdigest(),
            hashlib.sha256(job.test_code.encode()).hexdigest(),
        ),
    )
    response = client.post(
        "/v1/verify",
        json=payload(),
        headers={"Authorization": "Bearer runner-token"},
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == "passed"
    assert response.json()["exit_code"] == 0
    assert response.json()["cleanup_confirmed"] is True


@pytest.mark.parametrize(
    ("outcome", "exit_code"),
    [("failed", 1), ("timeout", None), ("inconclusive", None)],
)
def test_nonpassing_outcomes_are_preserved(
    client: TestClient, monkeypatch, outcome: str, exit_code: int | None
) -> None:
    monkeypatch.setattr(
        http_service,
        "run_regression_test",
        lambda job, config: result_for(job, outcome, exit_code),
    )
    response = client.post(
        "/v1/verify",
        json=payload(),
        headers={"Authorization": "Bearer runner-token"},
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == outcome
    assert response.json()["status"] == "not_verified"


def test_cleanup_uncertainty_cannot_return_pass(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        http_service,
        "run_regression_test",
        lambda job, config: RegressionExecutionResult(
            "passed", 0, "1 passed", "e2b-2.68.0", False
        ),
    )
    response = client.post(
        "/v1/verify",
        json=payload(),
        headers={"Authorization": "Bearer runner-token"},
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == "runner_unavailable"
    assert response.json()["cleanup_confirmed"] is False


@pytest.mark.parametrize("hash_value", [None, "not-a-hash", "0" * 64])
def test_provenance_mismatch_cannot_return_pass(
    client: TestClient, monkeypatch, hash_value: str | None
) -> None:
    def fake_run(job, config):
        result = result_for(job, "passed", 0)
        return RegressionExecutionResult(
            result.outcome,
            result.exit_code,
            result.output_summary,
            result.runner_version,
            result.cleanup_confirmed,
            hash_value,
            result.test_sha256,
        )

    monkeypatch.setattr(http_service, "run_regression_test", fake_run)
    response = client.post(
        "/v1/verify", json=payload(), headers={"Authorization": "Bearer runner-token"}
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == "runner_unavailable"


def test_runner_unavailable_is_safe(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        http_service,
        "run_regression_test",
        lambda job, config: (_ for _ in ()).throw(
            http_service.LifecycleUnavailable("unavailable")
        ),
    )
    response = client.post(
        "/v1/verify",
        json=payload(),
        headers={"Authorization": "Bearer runner-token"},
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == "runner_unavailable"


def test_timeout_exception_fails_closed(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        http_service,
        "run_regression_test",
        lambda job, config: (_ for _ in ()).throw(TimeoutError()),
    )
    response = client.post(
        "/v1/verify",
        json=payload(),
        headers={"Authorization": "Bearer runner-token"},
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == "runner_unavailable"
