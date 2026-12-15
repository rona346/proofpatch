from __future__ import annotations

import sqlite3
from pathlib import Path
from shutil import rmtree

import pytest
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository
from app.main import create_app
from fastapi.testclient import TestClient


def stored_artifact(identifier: str = "artifact-1") -> StoredArtifact:
    return StoredArtifact(
        id=identifier,
        name="service.py",
        size_bytes=12,
        preview="",
        truncated=False,
        sha256="a" * 64,
    )


def evidence(identifier: str = "ev-1", artifact_id: str = "artifact-1") -> EvidenceRecord:
    return EvidenceRecord(
        id=identifier,
        type="exception",
        source_artifact_id=artifact_id,
        file_reference=None,
        start_line=1,
        end_line=1,
        content="ValueError: example",
        extraction_method="exception_line_pattern",
    )


def test_persists_across_reconnections_and_orders_newest_first(tmp_path) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    initialize_database(database_path)
    InvestigationRepository(database_path).create(
        "investigation-old",
        [stored_artifact("artifact-old")],
        [evidence("ev-old", "artifact-old")],
        created_at="2026-12-15T09:00:00+00:00",
    )
    InvestigationRepository(database_path).create(
        "investigation-new",
        [stored_artifact("artifact-new")],
        [evidence("ev-new", "artifact-new")],
        created_at="2026-12-15T10:00:00+00:00",
    )

    reconnected_repository = InvestigationRepository(database_path)
    summaries = reconnected_repository.list()
    detail = reconnected_repository.get("investigation-new")

    assert [summary.id for summary in summaries] == ["investigation-new", "investigation-old"]
    assert detail is not None
    assert detail.summary.file_count == 1
    assert detail.artifacts[0].name == "service.py"
    assert detail.evidence[0].id == "ev-new"


def test_transaction_rolls_back_when_evidence_insert_fails(tmp_path) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    initialize_database(database_path)
    repository = InvestigationRepository(database_path)

    with pytest.raises(sqlite3.IntegrityError):
        repository.create(
            "rollback-case",
            [stored_artifact()],
            [evidence("duplicate"), evidence("duplicate")],
        )

    assert repository.get("rollback-case") is None
    assert repository.list() == []


def test_history_detail_and_unknown_id_endpoints(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "proofpatch.sqlite3"))
    artifact_root = Path(".test-persistence-artifacts").resolve()
    rmtree(artifact_root, ignore_errors=True)
    monkeypatch.setenv("PROOFPATCH_ARTIFACTS_PATH", str(artifact_root))
    try:
        with TestClient(create_app()) as client:
            created = client.post(
                "/api/investigations",
                data={"error_log": "ValueError: persisted sample"},
                files=[("source_files", ("service.py", b"raise ValueError()", "text/x-python"))],
            )
            investigation_id = created.json()["intake_id"]
            history = client.get("/api/investigations")
            detail = client.get(f"/api/investigations/{investigation_id}")
            unknown = client.get("/api/investigations/not-a-real-id")
    finally:
        rmtree(artifact_root, ignore_errors=True)

    assert created.status_code == 201
    assert history.status_code == 200
    assert history.json()[0]["id"] == investigation_id
    assert history.json()[0]["file_count"] == 1
    assert detail.status_code == 200
    assert detail.json()["id"] == investigation_id
    assert detail.json()["evidence"][0]["type"] == "exception"
    assert "stored_path" not in detail.text
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "Investigation not found."
