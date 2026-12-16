from __future__ import annotations

import json

import httpx
import pytest
from app.ai.openrouter import OpenRouterClient
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import Hypothesis, InvestigationRepository
from app.main import create_app
from app.proposals.service import (
    PatchProposalService,
    ProposalValidationError,
    ValidatedProposal,
)
from fastapi.testclient import TestClient


def source_artifact() -> StoredArtifact:
    return StoredArtifact("artifact-1", "calculator.py", 36, "", False, "a" * 64)


def source_evidence() -> EvidenceRecord:
    return EvidenceRecord(
        id="ev-source",
        type="source_snippet",
        source_artifact_id="artifact-1",
        file_reference="calculator.py",
        start_line=1,
        end_line=2,
        content="1: def add(a, b):\n2:     return a - b",
        extraction_method="stack_trace_source_window",
    )


def hypothesis() -> Hypothesis:
    return Hypothesis(
        1, "The operator may be wrong.", "The return line subtracts.", ["ev-source"], "high"
    )


def proposal_json(diff: str) -> str:
    return json.dumps(
        {
            "artifact_id": "artifact-1",
            "file_reference": "calculator.py",
            "start_line": 1,
            "end_line": 2,
            "evidence_ids": ["ev-source"],
            "rationale": "Use addition on the cited return line.",
            "unified_diff": diff,
        }
    )


def mocked_service(content: str) -> PatchProposalService:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return PatchProposalService(
        OpenRouterClient("test-key", "test-model", 1, httpx.MockTransport(handler))
    )


def test_patch_proposal_accepts_a_matching_single_file_diff() -> None:
    diff = "\n".join(
        [
            "--- a/calculator.py",
            "+++ b/calculator.py",
            "@@ -1,2 +1,2 @@",
            " def add(a, b):",
            "-    return a - b",
            "+    return a + b",
        ]
    )

    proposal = mocked_service(proposal_json(diff)).propose(
        hypothesis(), source_artifact(), [source_evidence()], "def add(a, b):\n    return a - b\n"
    )

    assert proposal.artifact_id == "artifact-1"
    assert proposal.evidence_ids == ["ev-source"]
    assert proposal.unified_diff == diff


@pytest.mark.parametrize(
    "content",
    [
        proposal_json("--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-x\n+y"),
        proposal_json("--- a/calculator.py\n+++ b/calculator.py\n@@ -1 +1 @@\n-not source\n+new"),
        json.dumps({"artifact_id": "artifact-1"}),
    ],
)
def test_patch_proposal_rejects_invalid_or_unrelated_provider_output(content: str) -> None:
    with pytest.raises(ProposalValidationError):
        mocked_service(content).propose(
            hypothesis(),
            source_artifact(),
            [source_evidence()],
            "def add(a, b):\n    return a - b\n",
        )


def test_proposal_endpoint_persists_unverified_proposal_and_rejects_unrelated_artifact(
    tmp_path, monkeypatch
) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    artifacts_path = tmp_path / "artifacts"
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(database_path))
    monkeypatch.setenv("PROOFPATCH_ARTIFACTS_PATH", str(artifacts_path))
    initialize_database(database_path)
    repository = InvestigationRepository(database_path)
    repository.create("investigation-1", [source_artifact()], [source_evidence()])
    stored_hypothesis = repository.replace_hypotheses(
        "investigation-1",
        [("The operator may be wrong.", "The return line subtracts.", ["ev-source"], "high")],
    )[0]
    monkeypatch.setattr(
        "app.api.routes.investigations.PrivateArtifactStore.read_text",
        lambda *_: "def add(a, b):\n    return a - b\n",
    )

    class FakeService:
        def propose(self, *_: object) -> ValidatedProposal:
            return ValidatedProposal(
                "artifact-1",
                ["ev-source"],
                1,
                2,
                "Use addition on the cited return line.",
                (
                    "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
                    " def add(a, b):\n-    return a - b\n+    return a + b"
                ),
            )

    monkeypatch.setattr(
        "app.api.routes.investigations.create_patch_proposal_service", lambda _: FakeService()
    )
    with TestClient(create_app()) as client:
        created = client.post(
            f"/api/investigations/investigation-1/hypotheses/{stored_hypothesis.id}/proposals",
            json={"artifact_id": "artifact-1"},
        )
        detail = client.get("/api/investigations/investigation-1")
        invalid = client.post(
            f"/api/investigations/investigation-1/hypotheses/{stored_hypothesis.id}/proposals",
            json={"artifact_id": "other-artifact"},
        )

    assert created.status_code == 201
    assert created.json()["status"] == "unverified"
    assert detail.json()["proposals"][0]["hypothesis_id"] == stored_hypothesis.id
    assert invalid.status_code == 422
