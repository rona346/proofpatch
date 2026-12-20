from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository
from app.verification.runner import (
    DockerCapabilityProbe,
    EphemeralWorkspace,
    IsolationBackend,
    RunnerUnavailable,
    SecureVerificationRunner,
    UnsafeRunnerInput,
    VerificationRequest,
    VerificationResult,
    validate_result,
)


def request() -> VerificationRequest:
    return VerificationRequest(
        investigation_id="inv-1",
        patch_proposal_id=1,
        test_proposal_id=1,
        artifact_names=("source.py",),
        unified_diff="--- a/source.py\n+++ b/source.py",
        test_code="def test_regression():\n    assert True\n",
    )


def test_default_runner_fails_closed_without_execution() -> None:
    with pytest.raises(RunnerUnavailable):
        SecureVerificationRunner().run(request())


def test_mocked_isolation_timeout_is_not_verified() -> None:
    class TimedOutBackend(IsolationBackend):
        version = "mock-isolated"

        def run(self, _: VerificationRequest) -> VerificationResult:
            return VerificationResult(
                "not_verified",
                "timeout",
                None,
                "execution timed out",
                self.version,
                "start",
                "finish",
                hashlib.sha256(request().unified_diff.encode()).hexdigest(),
                hashlib.sha256(request().test_code.encode()).hexdigest(),
            )

    result = SecureVerificationRunner(TimedOutBackend()).run(request())
    assert result.status == "not_verified"
    assert result.outcome == "timeout"


def test_status_transition_rejects_unearned_pass() -> None:
    with pytest.raises(UnsafeRunnerInput):
        validate_result(
            VerificationResult("verified", "passed", 1, "claimed pass", "mock", "start", "finish")
        )


@pytest.mark.parametrize(
    "mutated",
    [
        {"artifact_names": ("..\\secret.py",)},
        {"artifact_names": ("C:\\secret.py",)},
        {"test_code": "\x00"},
    ],
)
def test_runner_rejects_unsafe_inputs(mutated: dict) -> None:
    values = request().__dict__
    values.update(mutated)
    with pytest.raises(UnsafeRunnerInput):
        SecureVerificationRunner().run(VerificationRequest(**values))


def test_ephemeral_workspace_cleans_up() -> None:
    path: Path
    with EphemeralWorkspace() as workspace:
        path = workspace
        assert path.exists()
    assert not path.exists()


def test_capability_probe_is_mockable_and_never_accepts_failed_probe(monkeypatch) -> None:
    monkeypatch.setattr("app.verification.runner.shutil.which", lambda _: None)
    assert DockerCapabilityProbe().detect() is False


def test_verification_metadata_persists_safe_unavailable_result(tmp_path) -> None:
    database = tmp_path / "proofpatch.sqlite3"
    initialize_database(database)
    repository = InvestigationRepository(database)
    evidence = EvidenceRecord(
        "ev-1", "source_snippet", "artifact-1", "source.py", 1, 1, "x", "test"
    )
    repository.create(
        "inv-1", [StoredArtifact("artifact-1", "source.py", 1, "", False, "a" * 64)], [evidence],
        owner_id="owner",
    )
    hypothesis = repository.replace_hypotheses(
        "inv-1", [("claim", "reason", ["ev-1"], "low")], owner_id="owner"
    )[0]
    patch = repository.add_proposal(
        "inv-1", hypothesis.id, "artifact-1", ["ev-1"], 1, 1, "reason", "diff",
        owner_id="owner",
    )
    test = repository.add_test_proposal(
        "inv-1",
        patch.id,
        hypothesis.id,
        ["ev-1"],
        "purpose",
        "expected",
        "pytest",
        "def test_x(): pass",
        owner_id="owner",
    )
    run = repository.add_verification_run(
        "inv-1",
        patch.id,
        test.id,
        "not_verified",
        "runner_unavailable",
        None,
        "No verified isolated runner is available.",
        "unavailable",
        "start",
        "finish",
        "diff",
        "def test_x(): pass",
        hashlib.sha256(b"diff").hexdigest(),
        hashlib.sha256(b"def test_x(): pass").hexdigest(),
        owner_id="owner",
    )
    detail = repository.get("inv-1")
    assert run.status == "not_verified"
    assert detail is not None and detail.verification_runs[0].outcome == "runner_unavailable"
