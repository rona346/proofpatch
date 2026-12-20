from __future__ import annotations

from pathlib import Path
from shutil import rmtree

from app.proposals.service import ValidatedProposal
from app.proposals.test_service import ValidatedTestProposal
from fastapi.testclient import TestClient

from conftest import create_test_app


def test_full_investigation_journey_persists_runner_unavailable(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "proofpatch.sqlite3"))
    artifact_root = Path(".test-e2e-artifacts").resolve()
    rmtree(artifact_root, ignore_errors=True)
    artifact_root.mkdir()
    monkeypatch.setenv("PROOFPATCH_ARTIFACTS_PATH", str(artifact_root))
    source = "def calculate(value):\n    return value - 1\n"
    log = (
        'Traceback (most recent call last):\n  File "app.py", line 2, in <module>\n'
        "ValueError: bad value\n"
    )

    class FakeAnalysis:
        def analyze(self, evidence):
            assert evidence
            return [
                type(
                    "Hypothesis",
                    (),
                    {
                        "claim": "The calculation operator may be incorrect.",
                        "rationale": "The source line is linked to the traceback.",
                        "evidence_ids": [evidence[-1].id],
                        "confidence": "medium",
                    },
                )()
            ]

    class FakePatch:
        def propose(self, hypothesis, artifact, evidence, source_text):
            assert hypothesis.evidence_ids == [evidence[0].id]
            assert artifact.name == "app.py"
            assert source_text
            return ValidatedProposal(
                artifact.id,
                [evidence[0].id],
                1,
                2,
                "Correct the cited operator.",
                "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n"
                " def calculate(value):\n-    return value - 1\n+    return value + 1",
            )

    class FakeTest:
        def propose(self, hypothesis, patch, evidence):
            assert patch.evidence_ids == [evidence[0].id]
            return ValidatedTestProposal(
                "Protect the calculation regression.",
                "calculate(2) returns 3.",
                "pytest",
                [evidence[0].id],
                "def test_calculate_regression():\n    assert calculate(2) == 3\n",
            )

    monkeypatch.setattr(
        "app.api.routes.investigations.create_analysis_service", lambda _: FakeAnalysis()
    )
    monkeypatch.setattr(
        "app.api.routes.investigations.create_patch_proposal_service", lambda _: FakePatch()
    )
    monkeypatch.setattr(
        "app.api.routes.investigations.create_test_proposal_service", lambda _: FakeTest()
    )

    try:
        with TestClient(create_test_app()) as client:
            intake = client.post(
                "/api/investigations",
                data={"error_log": log},
                files={"source_files": ("app.py", source, "text/x-python")},
            )
            assert intake.status_code == 201
            investigation_id = intake.json()["intake_id"]
            assert intake.json()["evidence"]

            history = client.get("/api/investigations")
            assert history.status_code == 200
            assert history.json()[0]["id"] == investigation_id

            analysis = client.post(f"/api/investigations/{investigation_id}/analyze")
            assert analysis.status_code == 200
            hypothesis_id = analysis.json()[0]["id"]

            detail = client.get(f"/api/investigations/{investigation_id}").json()
            source_evidence = next(
                item for item in detail["evidence"] if item["source_artifact_id"] is not None
            )
            artifact_id = source_evidence["source_artifact_id"]
            patch = client.post(
                f"/api/investigations/{investigation_id}/hypotheses/{hypothesis_id}/proposals",
                json={"artifact_id": artifact_id},
            )
            assert patch.status_code == 201
            proposal_id = patch.json()["id"]

            test = client.post(
                f"/api/investigations/{investigation_id}/proposals/{proposal_id}/test"
            )
            assert test.status_code == 201
            test_id = test.json()["id"]

            verified = client.post(
                f"/api/investigations/{investigation_id}/proposals/{proposal_id}/verify",
                json={"test_proposal_id": test_id},
            )
            assert verified.status_code == 200
            assert verified.json()["outcome"] == "runner_unavailable"
            assert verified.json()["status"] == "not_verified"

            final_detail = client.get(f"/api/investigations/{investigation_id}")
            assert final_detail.json()["verification_runs"][0]["outcome"] == "runner_unavailable"
    finally:
        rmtree(artifact_root, ignore_errors=True)
