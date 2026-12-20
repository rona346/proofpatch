from __future__ import annotations

import json

import httpx
import pytest
from app.ai.openrouter import OpenRouterClient
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import Hypothesis, InvestigationRepository
from app.proposals.service import (
    PatchProposalService,
    ProposalValidationError,
    ValidatedProposal,
    build_patch_prompt,
)
from fastapi.testclient import TestClient

from conftest import create_test_app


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


def proposal_json(diff: str, evidence_ids: list[str] | None = None) -> str:
    return json.dumps(
        {
            "artifact_id": "artifact-1",
            "file_reference": "calculator.py",
            "start_line": 1,
            "end_line": 2,
            "evidence_ids": evidence_ids or ["ev-source"],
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


def assert_diff_rejected(diff: str, code: str) -> None:
    with pytest.raises(ProposalValidationError) as error:
        mocked_service(proposal_json(diff)).propose(
            hypothesis(),
            source_artifact(),
            [source_evidence()],
            "def add(a, b):\n    return a - b\n",
        )
    assert error.value.code == code
    assert error.value.message == "The provider returned an invalid patch proposal."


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


def test_patch_prompt_allows_only_selected_artifact_evidence() -> None:
    unrelated = EvidenceRecord(
        id="ev-unrelated",
        type="exception",
        source_artifact_id=None,
        file_reference=None,
        start_line=1,
        end_line=1,
        content="ValueError: unrelated",
        extraction_method="exception_line_pattern",
    )
    selected_hypothesis = Hypothesis(
        1,
        "The operator may be wrong.",
        "The return line subtracts.",
        ["ev-source", "ev-unrelated"],
        "high",
    )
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
    prompt = build_patch_prompt(
        selected_hypothesis,
        source_artifact(),
        [source_evidence()],
        "def add(a, b):\n    return a - b\n",
    )
    assert '"evidence_ids": ["ev-source"]' in prompt
    assert unrelated.id not in prompt

    proposal = mocked_service(proposal_json(diff)).propose(
        selected_hypothesis,
        source_artifact(),
        [source_evidence()],
        "def add(a, b):\n    return a - b\n",
    )
    assert proposal.evidence_ids == ["ev-source"]

    with pytest.raises(ProposalValidationError, match="unavailable evidence") as error:
        mocked_service(proposal_json(diff, [unrelated.id])).propose(
            selected_hypothesis,
            source_artifact(),
            [source_evidence()],
            "def add(a, b):\n    return a - b\n",
        )
    assert error.value.code == "invalid_evidence_reference"


def test_patch_prompt_contains_exact_bounded_source_context_and_diff_rules() -> None:
    prompt = build_patch_prompt(
        hypothesis(),
        source_artifact(),
        [source_evidence()],
        "def add(a, b):\n    return a - b\n",
    )

    assert "```text\ndef add(a, b):\n    return a - b\n```" in prompt
    assert "Authoritative source context for calculator.py (lines 1-2)" in prompt
    assert "Never include line-number prefixes in diff lines" in prompt
    assert "preserving all indentation, tabs, and whitespace" in prompt
    assert "hunk count exactly match its body" in prompt


def test_invalid_diff_headers_have_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-x\n+y",
        "invalid_diff_headers",
    )


def test_invalid_diff_hunk_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\nnot a hunk\n-x\n+y",
        "invalid_hunk_header",
    )


def test_hunk_body_prefix_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n?    return a - b\n+    return a + b",
        "invalid_hunk_body_prefix",
    )


def test_hunk_range_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -0,2 +1,2 @@\n"
        " def add(a, b):\n-    return a - b\n+    return a + b",
        "invalid_hunk_range",
    )


def test_hunk_limit_has_diagnostic_code() -> None:
    hunk = "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n"
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n" + hunk * 13,
        "invalid_hunk_limit",
    )


def test_out_of_bounds_diff_hunk_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,3 +1,3 @@\n a\n-b\n+c\n d",
        "diff_hunk_out_of_bounds",
    )


def test_diff_line_count_mismatch_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,3 @@\n"
        " def add(a, b):\n-    return a - b\n+    return a + b",
        "diff_line_count_mismatch",
    )


def test_diff_source_mismatch_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
        " wrong source\n-    return a - b\n+    return a + b",
        "diff_source_mismatch",
    )


@pytest.mark.parametrize("prefix", ["1: ", "   1 | "])
def test_display_prefixed_source_lines_are_rejected(prefix: str) -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
        f" {prefix}def add(a, b):\n-{prefix}    return a - b\n+    return a + b",
        "diff_source_mismatch",
    )


def test_changed_indentation_and_tabs_are_rejected() -> None:
    source = "def add(a, b):\n\treturn a - b\n"
    diff = (
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n-    return a - b\n+\treturn a + b"
    )
    with pytest.raises(ProposalValidationError) as error:
        mocked_service(proposal_json(diff)).propose(
            hypothesis(), source_artifact(), [source_evidence()], source
        )
    assert error.value.code == "diff_source_mismatch"


def test_crlf_source_line_endings_remain_valid() -> None:
    diff = (
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n-    return a - b\n+    return a + b"
    )
    proposal = mocked_service(proposal_json(diff)).propose(
        hypothesis(),
        source_artifact(),
        [source_evidence()],
        "def add(a, b):\r\n    return a - b\r\n",
    )
    assert proposal.unified_diff == diff


def test_empty_diff_has_diagnostic_code() -> None:
    assert_diff_rejected(
        "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n     return a - b",
        "empty_diff",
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
    repository.create(
        "investigation-1", [source_artifact()], [source_evidence()], owner_id="owner"
    )
    stored_hypothesis = repository.replace_hypotheses(
        "investigation-1",
        [("The operator may be wrong.", "The return line subtracts.", ["ev-source"], "high")],
        owner_id="owner",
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
    with TestClient(create_test_app()) as client:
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
