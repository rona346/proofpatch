"""Strict schemas for unverified model output."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ModelHypothesis(BaseModel):
    """One model-generated, explicitly unverified explanatory possibility."""

    model_config = ConfigDict(extra="forbid", strict=True)

    claim: str = Field(min_length=1, max_length=600)
    rationale: str = Field(min_length=1, max_length=1_200)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)
    confidence: Literal["low", "medium", "high"]


class ModelAnalysis(BaseModel):
    """The sole accepted model response shape; patches and executable content are excluded."""

    model_config = ConfigDict(extra="forbid", strict=True)

    hypotheses: list[ModelHypothesis] = Field(max_length=5)


class ModelPatchProposal(BaseModel):
    """A non-executable, single-file proposal returned by the model."""

    model_config = ConfigDict(extra="forbid", strict=True)

    artifact_id: str = Field(min_length=1, max_length=80)
    file_reference: str = Field(min_length=1, max_length=255)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)
    rationale: str = Field(min_length=1, max_length=1_200)
    unified_diff: str = Field(min_length=1, max_length=12_000)


class ModelRegressionTestProposal(BaseModel):
    """A bounded, review-only regression test returned by the model."""

    model_config = ConfigDict(extra="forbid", strict=True)

    purpose: str = Field(min_length=1, max_length=600)
    expected_behavior: str = Field(min_length=1, max_length=800)
    framework: Literal["pytest"]
    evidence_ids: list[str] = Field(min_length=1, max_length=8)
    test_code: str = Field(min_length=1, max_length=8_000)
