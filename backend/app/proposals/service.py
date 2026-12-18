"""Generate and validate single-file, evidence-linked proposed changes without applying them."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

from pydantic import ValidationError

from app.ai.openrouter import OpenRouterClient
from app.ai.schemas import ModelPatchProposal
from app.ai.service import AnalysisValidationError
from app.artifacts.intake import StoredArtifact
from app.evidence.extractor import EvidenceRecord, redact_for_display
from app.investigations.repository import Hypothesis
from app.settings import Settings

MAX_PROMPT_CONTENT = 900
MAX_SOURCE_CONTEXT = 7_000
MAX_PROMPT_CHARACTERS = 12_000
MAX_HUNKS = 12
MAX_CHANGED_LINES = 200
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")
_INVALID_DIFF_MESSAGE = "The provider returned an invalid patch proposal."
logger = logging.getLogger(__name__)


class ProposalValidationError(AnalysisValidationError):
    """A safe failure caused by unavailable or invalid patch-proposal data."""


@dataclass(frozen=True)
class ValidatedProposal:
    artifact_id: str
    evidence_ids: list[str]
    start_line: int
    end_line: int
    rationale: str
    unified_diff: str


def _build_source_context(
    source_text: str, evidence: list[EvidenceRecord]
) -> tuple[int, int, str]:
    """Provide bounded raw artifact text and its separate source line range."""

    source_lines = source_text.splitlines()
    if not source_lines:
        return 0, 0, ""

    if len(source_text) <= MAX_SOURCE_CONTEXT:
        first_line, last_line = 1, len(source_lines)
    else:
        referenced = [
            (item.start_line, item.end_line)
            for item in evidence
            if item.start_line >= 1 and item.end_line >= item.start_line
        ]
        first_line = max(1, min((start for start, _ in referenced), default=1) - 3)
        last_line = min(
            len(source_lines),
            max((end for _, end in referenced), default=min(len(source_lines), 80)) + 3,
        )

    context_lines: list[str] = []
    context_length = 0
    for line_number in range(first_line, last_line + 1):
        context_line = source_lines[line_number - 1]
        added_length = len(context_line) + (1 if context_lines else 0)
        if context_length + added_length > MAX_SOURCE_CONTEXT:
            break
        context_lines.append(context_line)
        context_length += added_length
    return first_line, first_line + len(context_lines) - 1, "\n".join(context_lines)


def build_patch_prompt(
    hypothesis: Hypothesis,
    artifact: StoredArtifact,
    evidence: list[EvidenceRecord],
    source_text: str,
) -> str:
    """Bound model context to one source artifact and its cited observed evidence."""

    records = [
        {
            "id": item.id,
            "file": item.file_reference,
            "start_line": item.start_line,
            "end_line": item.end_line,
            "content": item.content[:MAX_PROMPT_CONTENT],
        }
        for item in evidence
    ]
    source_start, source_end, source_context = _build_source_context(source_text, evidence)
    hypothesis_payload = json.dumps(
        {
            "claim": hypothesis.claim,
            "rationale": hypothesis.rationale,
            "evidence_ids": [item.id for item in evidence],
        },
        ensure_ascii=False,
    )
    artifact_payload = json.dumps({"id": artifact.id, "name": artifact.name}, ensure_ascii=False)
    prompt = (
        "Produce one minimal, unverified, single-file patch proposal. Return JSON with exactly "
        "artifact_id, file_reference, start_line, end_line, evidence_ids, rationale, unified_diff. "
        "Use only the supplied artifact and evidence IDs. unified_diff must have --- a/<filename>, "
        "+++ b/<filename>, and a single-file unified diff. The observed evidence section is "
        "non-authoritative metadata; never copy its display prefixes into the diff. The fenced "
        "source block is the authoritative raw artifact text. Never include line-number prefixes "
        "in diff lines. Copy every removed or context line exactly from that block, preserving "
        "all indentation, tabs, and whitespace. Make each @@ hunk count exactly match its body, "
        "keep hunk ranges within the artifact and requested line range, and do not infer missing "
        "lines. Do not claim verification.\n\n"
        f"Hypothesis: {hypothesis_payload}\n"
        f"Target artifact: {artifact_payload}\n"
        f"Observed evidence (non-authoritative): {json.dumps(records, ensure_ascii=False)}\n"
        f"Authoritative source context for {artifact.name} (lines {source_start}-{source_end}):\n"
        f"```text\n{source_context}\n```"
    )
    return prompt[:MAX_PROMPT_CHARACTERS]


def _validate_diff(
    diff: str, filename: str, source_text: str, start_line: int, end_line: int
) -> None:
    def reject(code: str) -> None:
        logger.warning("patch_proposal_validation_failed code=%s", code)
        raise ProposalValidationError(code, 502, _INVALID_DIFF_MESSAGE)

    if "\x00" in diff or len(diff) > 12_000 or redact_for_display(diff) != diff:
        reject("invalid_patch")
    lines = diff.splitlines()
    if len(lines) < 4 or lines[0] != f"--- a/{filename}" or lines[1] != f"+++ b/{filename}":
        reject("invalid_diff_headers")
    source_lines = source_text.splitlines()
    if start_line > end_line or end_line > len(source_lines):
        reject("diff_hunk_out_of_bounds")
    index = 2
    hunks = 0
    changed = 0
    while index < len(lines):
        match = _HUNK.match(lines[index])
        if not match:
            reject("invalid_hunk_header")
        if hunks >= MAX_HUNKS:
            reject("invalid_hunk_limit")
        old_start, old_count = int(match.group(1)), int(match.group(2) or "1")
        new_start = int(match.group(3))
        new_count = int(match.group(4) or "1")
        if old_start < 1 or new_start < 1 or old_count < 0 or new_count < 0:
            reject("invalid_hunk_range")
        old_end = old_start + old_count - 1
        if (old_count and old_end > len(source_lines)) or (
            not old_count and old_start > len(source_lines) + 1
        ):
            reject("diff_hunk_out_of_bounds")
        if old_count and (old_start < start_line or old_end > end_line):
            reject("diff_hunk_out_of_bounds")
        if not old_count and not (start_line <= old_start <= end_line + 1):
            reject("diff_hunk_out_of_bounds")
        old_lines: list[str] = []
        hunk_new_count = 0
        index += 1
        while index < len(lines) and not lines[index].startswith("@@ "):
            line = lines[index]
            if not line or line[0] not in {" ", "+", "-"}:
                reject("invalid_hunk_body_prefix")
            if line[0] in {" ", "-"}:
                old_lines.append(line[1:])
            if line[0] in {" ", "+"}:
                hunk_new_count += 1
            if line[0] in {"+", "-"}:
                changed += 1
            index += 1
        if (
            len(old_lines) != old_count
            or hunk_new_count != new_count
            or changed > MAX_CHANGED_LINES
        ):
            reject("diff_line_count_mismatch")
        if source_lines[old_start - 1 : old_start - 1 + old_count] != old_lines:
            reject("diff_source_mismatch")
        hunks += 1
    if hunks == 0 or changed == 0:
        reject("empty_diff")


class PatchProposalService:
    """Ask for and strictly validate a proposal; it never applies or executes a diff."""

    def __init__(self, client: OpenRouterClient) -> None:
        self.client = client

    def propose(
        self,
        hypothesis: Hypothesis,
        artifact: StoredArtifact,
        evidence: list[EvidenceRecord],
        source_text: str,
    ) -> ValidatedProposal:
        if not evidence:
            raise ProposalValidationError(
                "insufficient_evidence", 422, "No relevant observed evidence is available."
            )
        try:
            proposal = ModelPatchProposal.model_validate(
                self.client.complete_json(
                    build_patch_prompt(hypothesis, artifact, evidence, source_text)
                )
            )
        except ValidationError as error:
            raise ProposalValidationError(
                "invalid_model_response",
                502,
                "The provider returned an invalid structured proposal.",
            ) from error
        evidence_ids = {item.id for item in evidence}
        if proposal.artifact_id != artifact.id or proposal.file_reference != artifact.name:
            raise ProposalValidationError(
                "invalid_artifact_reference",
                502,
                "The provider referenced an unavailable artifact.",
            )
        if not set(proposal.evidence_ids).issubset(evidence_ids):
            raise ProposalValidationError(
                "invalid_evidence_reference", 502, "The provider referenced unavailable evidence."
            )
        _validate_diff(
            proposal.unified_diff,
            artifact.name,
            source_text,
            proposal.start_line,
            proposal.end_line,
        )
        return ValidatedProposal(
            artifact_id=proposal.artifact_id,
            evidence_ids=proposal.evidence_ids,
            start_line=proposal.start_line,
            end_line=proposal.end_line,
            rationale=redact_for_display(proposal.rationale),
            unified_diff=proposal.unified_diff,
        )


def create_patch_proposal_service(settings: Settings) -> PatchProposalService:
    if not settings.openrouter_api_key:
        raise ProposalValidationError(
            "analysis_unavailable", 503, "AI analysis is not configured for this server."
        )
    return PatchProposalService(
        OpenRouterClient(
            settings.openrouter_api_key,
            settings.openrouter_model,
            settings.openrouter_timeout_seconds,
        )
    )
