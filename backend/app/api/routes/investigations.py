"""Investigation intake endpoints. Analysis and execution are intentionally absent."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.ai.openrouter import OpenRouterError
from app.ai.service import AnalysisValidationError, create_analysis_service
from app.artifacts.intake import (
    IntakeValidationError,
    PrivateArtifactStore,
    StoredArtifact,
    validate_intake,
)
from app.evidence.extractor import EvidenceRecord, SourceArtifact, extract_evidence
from app.investigations.repository import (
    Hypothesis,
    InvestigationDetail,
    InvestigationRepository,
    InvestigationSummary,
    PatchProposal,
    RegressionTestProposal,
    VerificationRun,
)
from app.proposals.service import ProposalValidationError, create_patch_proposal_service
from app.proposals.test_service import (
    RegressionTestValidationError,
    create_test_proposal_service,
)
from app.settings import get_settings
from app.verification.remote import create_remote_runner
from app.verification.runner import (
    RunnerUnavailable,
    SecureVerificationRunner,
    UnsafeRunnerInput,
    VerificationRequest,
    unavailable_result,
    verification_hashes,
)

router = APIRouter(prefix="/api/investigations", tags=["investigations"])


class ArtifactResponse(BaseModel):
    """Metadata and bounded safe preview for one accepted artifact."""

    id: str
    name: str
    size_bytes: int
    preview: str
    truncated: bool
    sha256: str

    @classmethod
    def from_stored(cls, artifact: StoredArtifact) -> ArtifactResponse:
        return cls(**artifact.__dict__)


class EvidenceResponse(BaseModel):
    """Observed, deterministic evidence only; it contains no hypothesis or verdict."""

    id: str
    type: str
    source_artifact_id: str | None
    file_reference: str | None
    start_line: int | None
    end_line: int | None
    content: str
    extraction_method: str
    occurrence_count: int

    @classmethod
    def from_record(cls, record: EvidenceRecord) -> EvidenceResponse:
        return cls(**record.__dict__)


class IntakeResponse(BaseModel):
    """Result of intake only; it deliberately contains no AI findings or verdict."""

    intake_id: str
    status: str = Field(examples=["received"])
    files: list[ArtifactResponse]
    evidence: list[EvidenceResponse]


class InvestigationSummaryResponse(BaseModel):
    id: str
    created_at: str
    status: str
    file_count: int

    @classmethod
    def from_summary(cls, summary: InvestigationSummary) -> InvestigationSummaryResponse:
        return cls(**summary.__dict__)


class HypothesisResponse(BaseModel):
    """AI-generated possibility; never a verified fact or fix."""

    id: int
    claim: str
    rationale: str
    evidence_ids: list[str]
    confidence: str
    status: str = "unverified"

    @classmethod
    def from_hypothesis(cls, hypothesis: Hypothesis) -> HypothesisResponse:
        return cls(**hypothesis.__dict__)


class PatchProposalRequest(BaseModel):
    """The artifact selection must be an opaque artifact ID from this investigation."""

    artifact_id: str = Field(min_length=1, max_length=80)


class VerifyProposalRequest(BaseModel):
    test_proposal_id: int = Field(ge=1)


class PatchProposalResponse(BaseModel):
    """AI-generated proposal metadata only; no patch application or verification occurs here."""

    id: int
    hypothesis_id: int
    artifact_id: str
    evidence_ids: list[str]
    start_line: int
    end_line: int
    rationale: str
    unified_diff: str
    status: str = "unverified"
    created_at: str

    @classmethod
    def from_proposal(cls, proposal: PatchProposal) -> PatchProposalResponse:
        return cls(**proposal.__dict__)


class RegressionTestProposalResponse(BaseModel):
    id: int
    patch_proposal_id: int
    hypothesis_id: int
    evidence_ids: list[str]
    purpose: str
    expected_behavior: str
    framework: str
    test_code: str
    status: str = "unverified"
    created_at: str

    @classmethod
    def from_proposal(cls, proposal: RegressionTestProposal) -> RegressionTestProposalResponse:
        return cls(**proposal.__dict__)


class VerificationRunResponse(BaseModel):
    id: int
    patch_proposal_id: int
    test_proposal_id: int
    status: str
    outcome: str
    exit_code: int | None
    output_summary: str
    runner_version: str
    started_at: str
    finished_at: str
    patch_sha256: str | None = None
    test_sha256: str | None = None
    provenance_available: bool = False

    @classmethod
    def from_run(cls, run: VerificationRun) -> VerificationRunResponse:
        return cls(
            **run.__dict__,
            provenance_available=(
                run.patch_snapshot is not None
                and run.test_snapshot is not None
                and run.patch_sha256 is not None
                and run.test_sha256 is not None
            ),
        )


class InvestigationDetailResponse(InvestigationSummaryResponse):
    files: list[ArtifactResponse]
    evidence: list[EvidenceResponse]
    hypotheses: list[HypothesisResponse]
    proposals: list[PatchProposalResponse]
    test_proposals: list[RegressionTestProposalResponse]
    verification_runs: list[VerificationRunResponse]

    @classmethod
    def from_detail(cls, detail: InvestigationDetail) -> InvestigationDetailResponse:
        return cls(
            **detail.summary.__dict__,
            files=[ArtifactResponse.from_stored(artifact) for artifact in detail.artifacts],
            evidence=[EvidenceResponse.from_record(record) for record in detail.evidence],
            hypotheses=[HypothesisResponse.from_hypothesis(item) for item in detail.hypotheses],
            proposals=[PatchProposalResponse.from_proposal(item) for item in detail.proposals],
            test_proposals=[
                RegressionTestProposalResponse.from_proposal(item) for item in detail.test_proposals
            ],
            verification_runs=[
                VerificationRunResponse.from_run(item) for item in detail.verification_runs
            ],
        )


@router.post("", response_model=IntakeResponse, status_code=status.HTTP_201_CREATED)
async def create_investigation_intake(
    error_log: Annotated[str, Form(...)],
    source_files: Annotated[list[UploadFile], File(...)],
) -> IntakeResponse:
    """Validate and privately store untrusted text input without executing it."""

    validated_log, artifacts = await validate_intake(error_log, source_files)
    settings = get_settings()
    intake_id, stored_artifacts = PrivateArtifactStore(settings.artifacts_path).store(artifacts)
    evidence = extract_evidence(
        validated_log,
        [
            SourceArtifact(id=stored.id, name=stored.name, text=validated.text)
            for stored, validated in zip(stored_artifacts, artifacts, strict=True)
        ],
    )
    InvestigationRepository(settings.database_path).create(intake_id, stored_artifacts, evidence)
    return IntakeResponse(
        intake_id=intake_id,
        status="received",
        files=[ArtifactResponse.from_stored(artifact) for artifact in stored_artifacts],
        evidence=[EvidenceResponse.from_record(record) for record in evidence],
    )


@router.get("", response_model=list[InvestigationSummaryResponse])
def list_investigations() -> list[InvestigationSummaryResponse]:
    """List persisted investigation metadata, newest first."""

    summaries = InvestigationRepository(get_settings().database_path).list()
    return [InvestigationSummaryResponse.from_summary(summary) for summary in summaries]


@router.get("/{investigation_id}", response_model=InvestigationDetailResponse)
def get_investigation(investigation_id: str) -> InvestigationDetailResponse:
    """Return one persisted intake and its observed evidence, or a safe 404."""

    detail = InvestigationRepository(get_settings().database_path).get(investigation_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    return InvestigationDetailResponse.from_detail(detail)


@router.post("/{investigation_id}/analyze", response_model=list[HypothesisResponse])
def analyze_investigation(investigation_id: str) -> list[HypothesisResponse]:
    """Generate and persist unverified hypotheses from persisted observed evidence only."""

    settings = get_settings()
    repository = InvestigationRepository(settings.database_path)
    detail = repository.get(investigation_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    try:
        generated = create_analysis_service(settings).analyze(detail.evidence)
        hypotheses = repository.replace_hypotheses(
            investigation_id,
            [
                (item.claim, item.rationale, item.evidence_ids, item.confidence)
                for item in generated
            ],
        )
    except (AnalysisValidationError, OpenRouterError) as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    return [HypothesisResponse.from_hypothesis(item) for item in hypotheses]


@router.post(
    "/{investigation_id}/hypotheses/{hypothesis_id}/proposals",
    response_model=PatchProposalResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_patch_proposal(
    investigation_id: str, hypothesis_id: int, request: PatchProposalRequest
) -> PatchProposalResponse:
    """Generate, validate, and persist an unverified diff without changing source artifacts."""

    settings = get_settings()
    repository = InvestigationRepository(settings.database_path)
    detail = repository.get(investigation_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    hypothesis = next((item for item in detail.hypotheses if item.id == hypothesis_id), None)
    if hypothesis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hypothesis not found.")
    artifact = next((item for item in detail.artifacts if item.id == request.artifact_id), None)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Artifact not found."
        )
    cited_evidence = [item for item in detail.evidence if item.id in hypothesis.evidence_ids]
    relevant_evidence = [item for item in cited_evidence if item.source_artifact_id == artifact.id]
    if not relevant_evidence:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected artifact is not supported by this hypothesis's observed evidence.",
        )
    try:
        source_text = PrivateArtifactStore(settings.artifacts_path).read_text(
            investigation_id, artifact
        )
        proposal = create_patch_proposal_service(settings).propose(
            hypothesis, artifact, relevant_evidence, source_text
        )
        stored = repository.add_proposal(
            investigation_id,
            hypothesis_id,
            proposal.artifact_id,
            proposal.evidence_ids,
            proposal.start_line,
            proposal.end_line,
            proposal.rationale,
            proposal.unified_diff,
        )
    except (ProposalValidationError, OpenRouterError, IntakeValidationError) as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    return PatchProposalResponse.from_proposal(stored)


@router.post(
    "/{investigation_id}/proposals/{proposal_id}/test",
    response_model=RegressionTestProposalResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_regression_test_proposal(
    investigation_id: str, proposal_id: int
) -> RegressionTestProposalResponse:
    """Generate and persist a review-only test proposal; it is never executed here."""

    settings = get_settings()
    repository = InvestigationRepository(settings.database_path)
    detail = repository.get(investigation_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    patch = next((item for item in detail.proposals if item.id == proposal_id), None)
    if patch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Patch proposal not found."
        )
    hypothesis = next((item for item in detail.hypotheses if item.id == patch.hypothesis_id), None)
    if hypothesis is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Hypothesis unavailable."
        )
    evidence = [item for item in detail.evidence if item.id in patch.evidence_ids]
    try:
        generated = create_test_proposal_service(settings).propose(hypothesis, patch, evidence)
        stored = repository.add_test_proposal(
            investigation_id,
            patch.id,
            hypothesis.id,
            generated.evidence_ids,
            generated.purpose,
            generated.expected_behavior,
            generated.framework,
            generated.test_code,
        )
    except (RegressionTestValidationError, OpenRouterError) as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    return RegressionTestProposalResponse.from_proposal(stored)


@router.post(
    "/{investigation_id}/proposals/{proposal_id}/verify",
    response_model=VerificationRunResponse,
)
def verify_proposal(
    investigation_id: str, proposal_id: int, request: VerifyProposalRequest
) -> VerificationRunResponse:
    """Attempt verification through isolation only; never fall back to host execution."""

    settings = get_settings()
    repository = InvestigationRepository(settings.database_path)
    detail = repository.get(investigation_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    patch = next((item for item in detail.proposals if item.id == proposal_id), None)
    if patch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Patch proposal not found."
        )
    test = next(
        (
            item
            for item in detail.test_proposals
            if item.id == request.test_proposal_id and item.patch_proposal_id == proposal_id
        ),
        None,
    )
    if test is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A generated regression test proposal is required before verification.",
        )
    artifact = next((item for item in detail.artifacts if item.id == patch.artifact_id), None)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The patch artifact is unavailable.",
        )
    try:
        source_text = PrivateArtifactStore(settings.artifacts_path).read_text(
            investigation_id, artifact
        )
    except IntakeValidationError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    verification_request = VerificationRequest(
        investigation_id=investigation_id,
        patch_proposal_id=patch.id,
        test_proposal_id=test.id,
        artifact_names=(artifact.name,),
        unified_diff=patch.unified_diff,
        test_code=test.test_code,
        artifact_contents=((artifact.name, source_text.encode("utf-8")),),
    )
    patch_sha256, test_sha256 = verification_hashes(verification_request)
    try:
        result = SecureVerificationRunner(
            create_remote_runner(
                settings.runner_url,
                settings.runner_api_key,
                settings.runner_timeout_seconds,
            )
        ).run(verification_request)
    except RunnerUnavailable as error:
        result = unavailable_result(str(error))
    except UnsafeRunnerInput as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    stored = repository.add_verification_run(
        investigation_id,
        patch.id,
        test.id,
        result.status,
        result.outcome,
        result.exit_code,
        result.output_summary,
        result.runner_version,
        result.started_at,
        result.finished_at,
        verification_request.unified_diff,
        verification_request.test_code,
        patch_sha256,
        test_sha256,
    )
    return VerificationRunResponse.from_run(stored)
