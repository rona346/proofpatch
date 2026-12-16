"""Evidence-bounded orchestration and validation for unverified hypotheses."""

from __future__ import annotations

import json

from pydantic import ValidationError

from app.ai.openrouter import OpenRouterClient
from app.ai.schemas import ModelAnalysis, ModelHypothesis
from app.evidence.extractor import EvidenceRecord, redact_for_display
from app.settings import Settings

MAX_PROMPT_EVIDENCE = 24
MAX_PROMPT_CONTENT_CHARACTERS = 900
MAX_PROMPT_CHARACTERS = 16_000


class AnalysisValidationError(Exception):
    """Safe failure for absent credentials or invalid model output."""

    def __init__(self, code: str, status_code: int, message: str) -> None:
        self.code = code
        self.status_code = status_code
        self.message = message
        super().__init__(message)


def build_evidence_prompt(evidence: list[EvidenceRecord]) -> str:
    """Serialize a bounded set of deterministic facts and no raw source artifacts."""

    records = [
        {
            "id": item.id,
            "type": item.type,
            "file": item.file_reference,
            "start_line": item.start_line,
            "end_line": item.end_line,
            "content": item.content[:MAX_PROMPT_CONTENT_CHARACTERS],
        }
        for item in evidence[:MAX_PROMPT_EVIDENCE]
    ]
    prompt = (
        'Analyze only the observed evidence JSON below. Return exactly {"hypotheses": [...]}. '
        "Each hypothesis requires claim, rationale, evidence_ids, and confidence "
        "(low, medium, or high). Every evidence_ids entry must be an ID from the input. "
        "These are unverified hypotheses, not facts.\n\n"
        f"Observed evidence:\n{json.dumps(records, ensure_ascii=False)}"
    )
    return prompt[:MAX_PROMPT_CHARACTERS]


class AnalysisService:
    """Generate schema-validated hypotheses that remain distinct from observed facts."""

    def __init__(self, client: OpenRouterClient) -> None:
        self.client = client

    def analyze(self, evidence: list[EvidenceRecord]) -> list[ModelHypothesis]:
        if not evidence:
            raise AnalysisValidationError(
                "insufficient_evidence", 422, "No observed evidence is available for analysis."
            )
        try:
            analysis = ModelAnalysis.model_validate(
                self.client.complete_json(build_evidence_prompt(evidence))
            )
        except ValidationError as error:
            raise AnalysisValidationError(
                "invalid_model_response",
                502,
                "The analysis provider returned an invalid structured response.",
            ) from error
        evidence_ids = {item.id for item in evidence}
        for hypothesis in analysis.hypotheses:
            if not set(hypothesis.evidence_ids).issubset(evidence_ids):
                raise AnalysisValidationError(
                    "invalid_evidence_reference",
                    502,
                    "The analysis provider referenced unavailable evidence.",
                )
        return [
            ModelHypothesis(
                claim=redact_for_display(item.claim),
                rationale=redact_for_display(item.rationale),
                evidence_ids=item.evidence_ids,
                confidence=item.confidence,
            )
            for item in analysis.hypotheses
        ]


def create_analysis_service(settings: Settings) -> AnalysisService:
    """Create a client only when the backend environment contains a provider key."""

    if not settings.openrouter_api_key:
        raise AnalysisValidationError(
            "analysis_unavailable", 503, "AI analysis is not configured for this server."
        )
    return AnalysisService(
        OpenRouterClient(
            settings.openrouter_api_key,
            settings.openrouter_model,
            settings.openrouter_timeout_seconds,
        )
    )
