"""Investigation intake endpoints. Analysis and execution are intentionally absent."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.artifacts.intake import PrivateArtifactStore, StoredArtifact, validate_intake
from app.evidence.extractor import EvidenceRecord, SourceArtifact, extract_evidence
from app.investigations.repository import (
    InvestigationDetail,
    InvestigationRepository,
    InvestigationSummary,
)
from app.settings import get_settings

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


class InvestigationDetailResponse(InvestigationSummaryResponse):
    files: list[ArtifactResponse]
    evidence: list[EvidenceResponse]

    @classmethod
    def from_detail(cls, detail: InvestigationDetail) -> InvestigationDetailResponse:
        return cls(
            **detail.summary.__dict__,
            files=[ArtifactResponse.from_stored(artifact) for artifact in detail.artifacts],
            evidence=[EvidenceResponse.from_record(record) for record in detail.evidence],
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
