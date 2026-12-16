from __future__ import annotations

import json

import httpx
import pytest
from app.ai.openrouter import OpenRouterClient
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import Hypothesis, PatchProposal
from app.proposals.test_service import RegressionTestProposalService, RegressionTestValidationError


def evidence() -> EvidenceRecord:
    return EvidenceRecord(
        id="ev-source",
        type="source_snippet",
        source_artifact_id="artifact-1",
        file_reference="calculator.py",
        start_line=1,
        end_line=2,
        content="def add(a, b):\n    return a - b",
        extraction_method="stack_trace_source_window",
    )


def hypothesis() -> Hypothesis:
    return Hypothesis(
        1, "The operator may be wrong.", "The return line subtracts.", ["ev-source"], "high"
    )


def patch() -> PatchProposal:
    return PatchProposal(
        1,
        1,
        "artifact-1",
        ["ev-source"],
        1,
        2,
        "Use addition.",
        (
            "--- a/calculator.py\n+++ b/calculator.py\n@@ -1,2 +1,2 @@\n"
            " def add(a, b):\n-    return a - b\n+    return a + b"
        ),
        "unverified",
        "2026-01-01T00:00:00+00:00",
    )


def service(content: object) -> RegressionTestProposalService:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(content)}}]}
        )

    return RegressionTestProposalService(
        OpenRouterClient("test-key", "test-model", 1, httpx.MockTransport(handler))
    )


def test_test_proposal_accepts_bounded_evidence_linked_pytest() -> None:
    result = service(
        {
            "purpose": "Ensure addition is used for the regression case.",
            "expected_behavior": "add(2, 3) returns 5.",
            "framework": "pytest",
            "evidence_ids": ["ev-source"],
            "test_code": (
                "from calculator import add\n\ndef test_add_uses_addition():\n"
                "    assert add(2, 3) == 5\n"
            ),
        }
    ).propose(hypothesis(), patch(), [evidence()])
    assert result.framework == "pytest"
    assert result.evidence_ids == ["ev-source"]


@pytest.mark.parametrize(
    "payload",
    [
        {
            "purpose": "x",
            "expected_behavior": "y",
            "framework": "unittest",
            "evidence_ids": ["ev-source"],
            "test_code": "def test_x():\n    pass",
        },
        {
            "purpose": "x",
            "expected_behavior": "y",
            "framework": "pytest",
            "evidence_ids": ["unknown"],
            "test_code": "def test_x():\n    pass",
        },
        {
            "purpose": "x",
            "expected_behavior": "y",
            "framework": "pytest",
            "evidence_ids": ["ev-source"],
            "test_code": "import subprocess\ndef test_x():\n    pass",
        },
        {
            "purpose": "x",
            "expected_behavior": "y",
            "framework": "pytest",
            "evidence_ids": ["ev-source"],
            "test_code": "not a test",
        },
    ],
)
def test_test_proposal_rejects_malformed_unrelated_or_unsafe_output(payload: dict) -> None:
    with pytest.raises(RegressionTestValidationError):
        service(payload).propose(hypothesis(), patch(), [evidence()])
