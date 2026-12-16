"""Generate and validate review-only regression test proposals."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from pydantic import ValidationError

from app.ai.openrouter import OpenRouterClient
from app.ai.schemas import ModelRegressionTestProposal
from app.ai.service import AnalysisValidationError
from app.evidence.extractor import EvidenceRecord, redact_for_display
from app.investigations.repository import Hypothesis, PatchProposal
from app.settings import Settings

MAX_TEST_PROMPT_CHARACTERS = 10_000
MAX_TEST_LINES = 200
_TEST_FUNCTION = re.compile(r"(?m)^\s*def\s+test_[A-Za-z0-9_]+\s*\(")
_FORBIDDEN = re.compile(
    r"(?i)(subprocess|os\.system|os\.popen|eval\s*\(|exec\s*\(|__import__|importlib|\.\./|/etc/|\\\\)"
)


class RegressionTestValidationError(AnalysisValidationError):
    """Safe failure for invalid or unavailable generated regression tests."""


@dataclass(frozen=True)
class ValidatedTestProposal:
    purpose: str
    expected_behavior: str
    framework: str
    evidence_ids: list[str]
    test_code: str


def build_test_prompt(
    hypothesis: Hypothesis,
    patch: PatchProposal,
    evidence: list[EvidenceRecord],
) -> str:
    records = [
        {
            "id": item.id,
            "file": item.file_reference,
            "start_line": item.start_line,
            "end_line": item.end_line,
            "content": item.content[:900],
        }
        for item in evidence
    ]
    hypothesis_payload = json.dumps(
        {"claim": hypothesis.claim, "rationale": hypothesis.rationale}, ensure_ascii=False
    )
    patch_payload = json.dumps(
        {"id": patch.id, "artifact_id": patch.artifact_id, "diff": patch.unified_diff[:900]},
        ensure_ascii=False,
    )
    prompt = (
        "Produce one focused regression test proposal for the supplied unverified patch. Return "
        "exactly purpose, expected_behavior, framework, evidence_ids, and test_code. framework "
        "must be pytest. The test is review-only and must not execute during this request. Cite "
        "only supplied evidence IDs. Do not include markdown fences, subprocesses, shell commands, "
        "network access, or filesystem traversal.\n\n"
        f"Hypothesis: {hypothesis_payload}\n"
        f"Patch proposal: {patch_payload}\n"
        f"Observed evidence: {json.dumps(records, ensure_ascii=False)}"
    )
    return prompt[:MAX_TEST_PROMPT_CHARACTERS]


def _validate_test_code(code: str) -> None:
    if len(code) > 8_000 or "\x00" in code or "```" in code or _FORBIDDEN.search(code):
        raise RegressionTestValidationError(
            "invalid_test_proposal",
            502,
            "The provider returned an unsafe regression test proposal.",
        )
    if len(code.splitlines()) > MAX_TEST_LINES or not _TEST_FUNCTION.search(code):
        raise RegressionTestValidationError(
            "invalid_test_proposal",
            502,
            "The provider returned an invalid regression test proposal.",
        )


class RegressionTestProposalService:
    def __init__(self, client: OpenRouterClient) -> None:
        self.client = client

    def propose(
        self,
        hypothesis: Hypothesis,
        patch: PatchProposal,
        evidence: list[EvidenceRecord],
    ) -> ValidatedTestProposal:
        if not evidence:
            raise RegressionTestValidationError(
                "insufficient_evidence",
                422,
                "No observed evidence is available for a regression test.",
            )
        try:
            proposal = ModelRegressionTestProposal.model_validate(
                self.client.complete_json(build_test_prompt(hypothesis, patch, evidence))
            )
        except ValidationError as error:
            raise RegressionTestValidationError(
                "invalid_model_response",
                502,
                "The provider returned an invalid structured test proposal.",
            ) from error
        valid_ids = {item.id for item in evidence}
        if not set(proposal.evidence_ids).issubset(valid_ids):
            raise RegressionTestValidationError(
                "invalid_evidence_reference", 502, "The provider referenced unavailable evidence."
            )
        _validate_test_code(proposal.test_code)
        return ValidatedTestProposal(
            purpose=redact_for_display(proposal.purpose),
            expected_behavior=redact_for_display(proposal.expected_behavior),
            framework=proposal.framework,
            evidence_ids=proposal.evidence_ids,
            test_code=proposal.test_code,
        )


def create_test_proposal_service(settings: Settings) -> RegressionTestProposalService:
    if not settings.openrouter_api_key:
        raise RegressionTestValidationError(
            "analysis_unavailable", 503, "AI analysis is not configured for this server."
        )
    return RegressionTestProposalService(
        OpenRouterClient(
            settings.openrouter_api_key,
            settings.openrouter_model,
            settings.openrouter_timeout_seconds,
        )
    )
