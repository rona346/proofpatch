from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from shutil import rmtree

import pytest
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository
from fastapi.testclient import TestClient

from conftest import create_test_app


def stored_artifact(identifier: str = "artifact-1") -> StoredArtifact:
    return StoredArtifact(
        id=identifier,
        name="service.py",
        size_bytes=12,
        preview="",
        truncated=False,
        sha256="a" * 64,
    )


def evidence(identifier: str = "ev-1", artifact_id: str | None = "artifact-1") -> EvidenceRecord:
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
        owner_id="owner",
    )
    InvestigationRepository(database_path).create(
        "investigation-new",
        [stored_artifact("artifact-new")],
        [evidence("ev-new", "artifact-new")],
        created_at="2026-12-15T10:00:00+00:00",
        owner_id="owner",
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
            owner_id="owner",
        )

    assert repository.get("rollback-case") is None
    assert repository.list() == []


def test_identical_evidence_ids_are_scoped_to_different_investigations(tmp_path) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    initialize_database(database_path)
    repository = InvestigationRepository(database_path)
    first_evidence = evidence("same-evidence", None)
    second_evidence = evidence("same-evidence", None)

    repository.create(
        "investigation-one", [stored_artifact("artifact-one")], [first_evidence], owner_id="owner"
    )
    repository.create(
        "investigation-two", [stored_artifact("artifact-two")], [second_evidence], owner_id="owner"
    )

    first = repository.get("investigation-one")
    second = repository.get("investigation-two")
    assert first is not None and second is not None
    assert [item.id for item in first.evidence] == ["same-evidence"]
    assert [item.id for item in second.evidence] == ["same-evidence"]


def test_migration_preserves_legacy_evidence_rows(tmp_path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            PRAGMA foreign_keys = ON;
            CREATE TABLE schema_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE investigations (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                file_count INTEGER NOT NULL
            );
            CREATE TABLE artifacts (
                id TEXT PRIMARY KEY, investigation_id TEXT NOT NULL REFERENCES investigations(id),
                original_name TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL
            );
            CREATE TABLE evidence_items (
                id TEXT PRIMARY KEY,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                type TEXT NOT NULL,
                source_artifact_id TEXT REFERENCES artifacts(id) ON DELETE SET NULL,
                file_reference TEXT, start_line INTEGER, end_line INTEGER, content TEXT NOT NULL,
                extraction_method TEXT NOT NULL, occurrence_count INTEGER NOT NULL
            );
            INSERT INTO schema_metadata VALUES ('schema_version', '6');
            INSERT INTO investigations VALUES (
                'legacy-investigation', '2026-12-18T00:00:00+00:00', 'received', 1
            );
            INSERT INTO artifacts VALUES (
                'legacy-artifact', 'legacy-investigation', 'service.py', 1, 'a'
            );
            INSERT INTO evidence_items VALUES (
                'legacy-evidence', 'legacy-investigation', 'exception', 'legacy-artifact',
                'service.py', 1, 1, 'ValueError: legacy', 'test', 1
            );
            CREATE INDEX idx_evidence_investigation ON evidence_items(investigation_id);
            """
        )

    initialize_database(database_path)
    initialize_database(database_path)
    detail = InvestigationRepository(database_path).get("legacy-investigation")
    assert detail is not None
    assert detail.evidence[0].id == "legacy-evidence"
    assert detail.evidence[0].content == "ValueError: legacy"


def test_history_detail_and_unknown_id_endpoints(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "proofpatch.sqlite3"))
    artifact_root = Path(".test-persistence-artifacts").resolve()
    rmtree(artifact_root, ignore_errors=True)
    monkeypatch.setenv("PROOFPATCH_ARTIFACTS_PATH", str(artifact_root))
    try:
        with TestClient(create_test_app()) as client:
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


def test_verification_provenance_hashes_and_snapshots_are_persisted(tmp_path) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    initialize_database(database_path)
    repository = InvestigationRepository(database_path)
    repository.create("inv", [stored_artifact()], [evidence()], owner_id="owner")
    hypothesis = repository.replace_hypotheses(
        "inv", [("claim", "reason", ["ev-1"], "low")], owner_id="owner"
    )[0]
    patch = repository.add_proposal(
        "inv", hypothesis.id, "artifact-1", ["ev-1"], 1, 1, "reason", "--- diff\n",
        owner_id="owner",
    )
    test = repository.add_test_proposal(
        "inv",
        patch.id,
        hypothesis.id,
        ["ev-1"],
        "purpose",
        "expected",
        "pytest",
        "def test_x(): pass\n",
        owner_id="owner",
    )
    patch_snapshot = "--- diff\n"
    test_snapshot = "def test_x(): pass\n"
    run = repository.add_verification_run(
        "inv",
        patch.id,
        test.id,
        "not_verified",
        "failed",
        1,
        "failed",
        "runner",
        "start",
        "finish",
        patch_snapshot, test_snapshot,
        hashlib.sha256(patch_snapshot.encode()).hexdigest(),
        hashlib.sha256(test_snapshot.encode()).hexdigest(),
        owner_id="owner",
    )
    assert run.patch_sha256 == hashlib.sha256(patch_snapshot.encode()).hexdigest()
    detail = repository.get("inv")
    assert detail is not None
    assert detail.verification_runs[0].test_snapshot == test_snapshot


def test_verification_provenance_mismatch_is_rejected(tmp_path) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    initialize_database(database_path)
    repository = InvestigationRepository(database_path)
    repository.create("inv", [stored_artifact()], [evidence()], owner_id="owner")
    hypothesis = repository.replace_hypotheses(
        "inv", [("claim", "reason", ["ev-1"], "low")], owner_id="owner"
    )[0]
    patch = repository.add_proposal(
        "inv", hypothesis.id, "artifact-1", ["ev-1"], 1, 1, "reason", "diff",
        owner_id="owner",
    )
    test = repository.add_test_proposal(
        "inv", patch.id, hypothesis.id, ["ev-1"], "purpose", "expected", "pytest", "test code",
        owner_id="owner",
    )
    with pytest.raises(ValueError, match="hash"):
        repository.add_verification_run(
            "inv",
            patch.id,
            test.id,
            "verified",
            "passed",
            0,
            "passed",
            "runner",
            "start",
            "finish",
            "patch", "test", "0" * 64, hashlib.sha256(b"test").hexdigest(),
            owner_id="owner",
        )


def test_provenance_migration_preserves_historical_rows_without_hashes(tmp_path) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    initialize_database(database_path)
    repository = InvestigationRepository(database_path)
    repository.create("inv", [stored_artifact()], [evidence()], owner_id="owner")
    hypothesis = repository.replace_hypotheses(
        "inv", [("claim", "reason", ["ev-1"], "low")], owner_id="owner"
    )[0]
    patch = repository.add_proposal(
        "inv", hypothesis.id, "artifact-1", ["ev-1"], 1, 1, "reason", "diff",
        owner_id="owner",
    )
    test = repository.add_test_proposal(
        "inv", patch.id, hypothesis.id, ["ev-1"], "purpose", "expected", "pytest", "test code",
        owner_id="owner",
    )
    repository.add_verification_run(
        "inv", patch.id, test.id, "not_verified", "runner_unavailable", None,
        "unavailable", "unavailable", "start", "finish", "diff", "test",
        hashlib.sha256(b"diff").hexdigest(), hashlib.sha256(b"test").hexdigest(),
        owner_id="owner",
    )
    with sqlite3.connect(database_path) as connection:
        connection.execute("DROP INDEX idx_verification_runs_investigation")
        connection.execute("ALTER TABLE verification_runs RENAME TO verification_runs_legacy")
        connection.execute(
            """
            CREATE TABLE verification_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                patch_proposal_id INTEGER NOT NULL REFERENCES patch_proposals(id) ON DELETE CASCADE,
                test_proposal_id INTEGER NOT NULL REFERENCES regression_test_proposals(id)
                    ON DELETE CASCADE,
                status TEXT NOT NULL,
                outcome TEXT NOT NULL,
                exit_code INTEGER,
                output_summary TEXT NOT NULL,
                runner_version TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO verification_runs (
                id, investigation_id, patch_proposal_id, test_proposal_id, status, outcome,
                exit_code, output_summary, runner_version, started_at, finished_at
            )
            SELECT id, investigation_id, patch_proposal_id, test_proposal_id, status, outcome,
                   exit_code, output_summary, runner_version, started_at, finished_at
            FROM verification_runs_legacy
            """
        )
        connection.execute("DROP TABLE verification_runs_legacy")
        connection.execute(
            "UPDATE schema_metadata SET value = '7' WHERE key = 'schema_version'"
        )
    initialize_database(database_path)
    detail = repository.get("inv")
    assert detail is not None
    assert detail.verification_runs[0].patch_sha256 is None
    assert detail.verification_runs[0].test_sha256 is None
