"""Opt-in PostgreSQL integration coverage; no credentials are stored in the repository."""

from __future__ import annotations

import importlib.util
import os

import pytest
from app.artifacts.intake import StoredArtifact
from app.db.postgres import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository

DATABASE_URL = os.getenv("PROOFPATCH_TEST_DATABASE_URL")


pytestmark = pytest.mark.skipif(
    not DATABASE_URL or importlib.util.find_spec("psycopg") is None,
    reason="Set PROOFPATCH_TEST_DATABASE_URL with psycopg installed for PostgreSQL tests.",
)


def test_postgres_schema_and_repository_round_trip() -> None:
    assert DATABASE_URL is not None
    initialize_database(DATABASE_URL)
    repository = InvestigationRepository(DATABASE_URL)
    artifact = StoredArtifact("artifact-1", "service.py", 12, "", False, "a" * 64)
    observed = EvidenceRecord(
        "same-evidence", "exception", "artifact-1", None, 1, 1, "ValueError", "test"
    )
    repository.create("postgres-investigation", [artifact], [observed], owner_id="owner")
    detail = repository.get("postgres-investigation")
    assert detail is not None
    assert detail.evidence[0].id == "same-evidence"


def test_postgres_evidence_identity_is_investigation_scoped() -> None:
    assert DATABASE_URL is not None
    repository = InvestigationRepository(DATABASE_URL)
    artifact_one = StoredArtifact("artifact-one", "one.py", 1, "", False, "a" * 64)
    artifact_two = StoredArtifact("artifact-two", "two.py", 1, "", False, "b" * 64)
    observed = EvidenceRecord("repeat", "exception", None, None, 1, 1, "ValueError", "test")
    repository.create("postgres-one", [artifact_one], [observed], owner_id="owner")
    repository.create("postgres-two", [artifact_two], [observed], owner_id="owner")
    assert repository.get("postgres-one") is not None
    assert repository.get("postgres-two") is not None
