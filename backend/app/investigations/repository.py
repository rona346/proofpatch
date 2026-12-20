"""Parameterized SQLite persistence for investigations and observed evidence."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.artifacts.intake import StoredArtifact
from app.evidence.extractor import EvidenceRecord


class _PostgresConnection:
    """Small compatibility wrapper for the repository's parameterized SQL."""

    def __init__(self, connection) -> None:
        self._connection = connection

    def execute(self, query: str, parameters=()):
        return self._connection.execute(query.replace("?", "%s"), parameters)

    def executemany(self, query: str, parameters):
        with self._connection.cursor() as cursor:
            cursor.executemany(query.replace("?", "%s"), parameters)

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, *args):
        return self._connection.__exit__(*args)


@dataclass(frozen=True)
class Hypothesis:
    id: int
    claim: str
    rationale: str
    evidence_ids: list[str]
    confidence: str
    status: str = "unverified"


@dataclass(frozen=True)
class PatchProposal:
    id: int
    hypothesis_id: int
    artifact_id: str
    evidence_ids: list[str]
    start_line: int
    end_line: int
    rationale: str
    unified_diff: str
    status: str
    created_at: str


@dataclass(frozen=True)
class RegressionTestProposal:
    id: int
    patch_proposal_id: int
    hypothesis_id: int
    evidence_ids: list[str]
    purpose: str
    expected_behavior: str
    framework: str
    test_code: str
    status: str
    created_at: str


@dataclass(frozen=True)
class VerificationRun:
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
    patch_snapshot: str | None = None
    test_snapshot: str | None = None
    patch_sha256: str | None = None
    test_sha256: str | None = None


@dataclass(frozen=True)
class InvestigationSummary:
    id: str
    created_at: str
    status: str
    file_count: int


@dataclass(frozen=True)
class InvestigationDetail:
    summary: InvestigationSummary
    artifacts: list[StoredArtifact]
    evidence: list[EvidenceRecord]
    hypotheses: list[Hypothesis]
    proposals: list[PatchProposal]
    test_proposals: list[RegressionTestProposal]
    verification_runs: list[VerificationRun]


class InvestigationRepository:
    """Repository that never reads or returns private artifact filesystem paths."""

    def __init__(self, database_path: Path | str) -> None:
        self.database_path = database_path
        self._is_postgres = isinstance(database_path, str) and database_path.startswith(
            ("postgres://", "postgresql://")
        )

    @staticmethod
    def _require_owner_id(owner_id: str) -> str:
        """Require an explicit, non-blank owner for every write operation."""

        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("owner_id is required for repository mutations.")
        return owner_id

    def _connect(self) -> sqlite3.Connection:
        if self._is_postgres:
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as error:  # pragma: no cover - deployment dependency
                raise RuntimeError("psycopg is required for PostgreSQL persistence.") from error
            try:
                connection = psycopg.connect(self.database_path, row_factory=dict_row)
            except Exception:
                raise RuntimeError("PostgreSQL storage is unavailable.") from None
            return _PostgresConnection(connection)
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _last_insert_id(self, connection, cursor, table: str) -> int | None:
        if not self._is_postgres:
            return cursor.lastrowid
        row = connection.execute(
            "SELECT currval(pg_get_serial_sequence(?, 'id')) AS id", (table,)
        ).fetchone()
        return int(row["id"] if isinstance(row, dict) else row[0]) if row else None

    def create(
        self,
        investigation_id: str,
        artifacts: list[StoredArtifact],
        evidence: list[EvidenceRecord],
        *,
        created_at: str | None = None,
        owner_id: str,
    ) -> InvestigationSummary:
        """Persist one complete intake in a transaction or roll all rows back."""

        owner_id = self._require_owner_id(owner_id)
        created_at = created_at or datetime.now(timezone.utc).isoformat()
        summary = InvestigationSummary(
            id=investigation_id,
            created_at=created_at,
            status="received",
            file_count=len(artifacts),
        )
        with self._connect() as connection:
            connection.execute("BEGIN")
            connection.execute(
                "INSERT INTO investigations (id, created_at, status, file_count, owner_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (summary.id, summary.created_at, summary.status, summary.file_count, owner_id),
            )
            connection.executemany(
                """
                INSERT INTO artifacts (id, investigation_id, original_name, size_bytes, sha256)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (artifact.id, summary.id, artifact.name, artifact.size_bytes, artifact.sha256)
                    for artifact in artifacts
                ],
            )
            connection.executemany(
                """
                INSERT INTO evidence_items (
                    id, investigation_id, type, source_artifact_id, file_reference,
                    start_line, end_line, content, extraction_method, occurrence_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        item.id,
                        summary.id,
                        item.type,
                        item.source_artifact_id,
                        item.file_reference,
                        item.start_line,
                        item.end_line,
                        item.content,
                        item.extraction_method,
                        item.occurrence_count,
                    )
                    for item in evidence
                ],
            )
        return summary

    def list(self, owner_id: str = "owner") -> list[InvestigationSummary]:
        """Return newest-first summaries without evidence or private artifact data."""

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, created_at, status, file_count FROM investigations "
                "WHERE owner_id = ? ORDER BY created_at DESC, id DESC",
                (owner_id,),
            ).fetchall()
        return [InvestigationSummary(**dict(row)) for row in rows]

    def get(self, investigation_id: str, owner_id: str = "owner") -> InvestigationDetail | None:
        """Return persisted metadata and observed evidence for one opaque identifier."""

        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, created_at, status, file_count FROM investigations "
                "WHERE id = ? AND owner_id = ?",
                (investigation_id, owner_id),
            ).fetchone()
            if row is None:
                return None
            artifact_rows = connection.execute(
                "SELECT id, original_name, size_bytes, sha256 FROM artifacts "
                "WHERE investigation_id = ? ORDER BY original_name ASC, id ASC",
                (investigation_id,),
            ).fetchall()
            evidence_order = "id ASC" if self._is_postgres else "rowid ASC"
            evidence_rows = connection.execute(
                """
                SELECT id, type, source_artifact_id, file_reference, start_line, end_line,
                       content, extraction_method, occurrence_count
                FROM evidence_items WHERE investigation_id = ? ORDER BY """
                + evidence_order,
                (investigation_id,),
            ).fetchall()
            hypothesis_rows = connection.execute(
                """
                SELECT id, claim, rationale, evidence_ids_json, confidence, status
                FROM hypotheses WHERE investigation_id = ? ORDER BY id ASC
                """,
                (investigation_id,),
            ).fetchall()
            proposal_rows = connection.execute(
                """
                SELECT id, hypothesis_id, artifact_id, evidence_ids_json, start_line, end_line,
                       rationale, unified_diff, status, created_at
                FROM patch_proposals WHERE investigation_id = ? ORDER BY id ASC
                """,
                (investigation_id,),
            ).fetchall()
            test_rows = connection.execute(
                """
                SELECT id, patch_proposal_id, hypothesis_id, evidence_ids_json, purpose,
                       expected_behavior, framework, test_code, status, created_at
                FROM regression_test_proposals WHERE investigation_id = ? ORDER BY id ASC
                """,
                (investigation_id,),
            ).fetchall()
            run_rows = connection.execute(
                """
                SELECT id, patch_proposal_id, test_proposal_id, status, outcome, exit_code,
                       output_summary, runner_version, started_at, finished_at,
                       patch_snapshot, test_snapshot, patch_sha256, test_sha256
                FROM verification_runs WHERE investigation_id = ? ORDER BY id ASC
                """,
                (investigation_id,),
            ).fetchall()
        return InvestigationDetail(
            summary=InvestigationSummary(**dict(row)),
            artifacts=[
                StoredArtifact(
                    id=artifact["id"],
                    name=artifact["original_name"],
                    size_bytes=artifact["size_bytes"],
                    preview="",
                    truncated=False,
                    sha256=artifact["sha256"],
                )
                for artifact in artifact_rows
            ],
            evidence=[EvidenceRecord(**dict(item)) for item in evidence_rows],
            hypotheses=[
                Hypothesis(
                    id=item["id"],
                    claim=item["claim"],
                    rationale=item["rationale"],
                    evidence_ids=json.loads(item["evidence_ids_json"]),
                    confidence=item["confidence"],
                    status=item["status"],
                )
                for item in hypothesis_rows
            ],
            proposals=[
                PatchProposal(
                    id=item["id"],
                    hypothesis_id=item["hypothesis_id"],
                    artifact_id=item["artifact_id"],
                    evidence_ids=json.loads(item["evidence_ids_json"]),
                    start_line=item["start_line"],
                    end_line=item["end_line"],
                    rationale=item["rationale"],
                    unified_diff=item["unified_diff"],
                    status=item["status"],
                    created_at=item["created_at"],
                )
                for item in proposal_rows
            ],
            test_proposals=[
                RegressionTestProposal(
                    id=item["id"],
                    patch_proposal_id=item["patch_proposal_id"],
                    hypothesis_id=item["hypothesis_id"],
                    evidence_ids=json.loads(item["evidence_ids_json"]),
                    purpose=item["purpose"],
                    expected_behavior=item["expected_behavior"],
                    framework=item["framework"],
                    test_code=item["test_code"],
                    status=item["status"],
                    created_at=item["created_at"],
                )
                for item in test_rows
            ],
            verification_runs=[VerificationRun(**dict(item)) for item in run_rows],
        )

    def replace_hypotheses(
        self,
        investigation_id: str,
        hypotheses: list[tuple[str, str, list[str], str]],
        *,
        owner_id: str,
    ) -> list[Hypothesis]:
        """Atomically replace only unverified provider hypotheses for one investigation."""

        owner_id = self._require_owner_id(owner_id)
        with self._connect() as connection:
            connection.execute("BEGIN")
            if (
                connection.execute(
                    "SELECT 1 FROM investigations WHERE id = ? AND owner_id = ?",
                    (investigation_id, owner_id),
                ).fetchone()
                is None
            ):
                raise KeyError(investigation_id)
            connection.execute(
                """
                DELETE FROM hypotheses
                WHERE investigation_id = ?
                  AND EXISTS (
                      SELECT 1 FROM investigations
                      WHERE investigations.id = hypotheses.investigation_id
                        AND investigations.owner_id = ?
                  )
                """,
                (investigation_id, owner_id),
            )
            connection.executemany(
                """
                INSERT INTO hypotheses (
                    investigation_id, claim, rationale, evidence_ids_json, confidence, status
                )
                VALUES (?, ?, ?, ?, ?, 'unverified')
                """,
                [
                    (investigation_id, claim, rationale, json.dumps(evidence_ids), confidence)
                    for claim, rationale, evidence_ids, confidence in hypotheses
                ],
            )
        detail = self.get(investigation_id, owner_id)
        if detail is None:
            raise KeyError(investigation_id)
        return detail.hypotheses

    def add_proposal(
        self,
        investigation_id: str,
        hypothesis_id: int,
        artifact_id: str,
        evidence_ids: list[str],
        start_line: int,
        end_line: int,
        rationale: str,
        unified_diff: str,
        *,
        owner_id: str,
    ) -> PatchProposal:
        """Persist an already validated, unverified proposal without touching its artifact."""

        owner_id = self._require_owner_id(owner_id)
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN")
            cursor = connection.execute(
                """
                INSERT INTO patch_proposals (
                    investigation_id, hypothesis_id, artifact_id, evidence_ids_json,
                    start_line, end_line, rationale, unified_diff, status, created_at
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, 'unverified', ?
                WHERE EXISTS (
                    SELECT 1 FROM investigations
                    WHERE id = ? AND owner_id = ?
                ) AND EXISTS (
                    SELECT 1 FROM hypotheses WHERE id = ? AND investigation_id = ?
                ) AND EXISTS (
                    SELECT 1 FROM artifacts WHERE id = ? AND investigation_id = ?
                )
                """,
                (
                    investigation_id,
                    hypothesis_id,
                    artifact_id,
                    json.dumps(evidence_ids),
                    start_line,
                    end_line,
                    rationale,
                    unified_diff,
                    created_at,
                    investigation_id,
                    owner_id,
                    hypothesis_id,
                    investigation_id,
                    artifact_id,
                    investigation_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(investigation_id)
            proposal_id = self._last_insert_id(connection, cursor, "patch_proposals")
        detail = self.get(investigation_id, owner_id)
        if detail is None or proposal_id is None:
            raise KeyError(investigation_id)
        return next(item for item in detail.proposals if item.id == proposal_id)

    def add_test_proposal(
        self,
        investigation_id: str,
        patch_proposal_id: int,
        hypothesis_id: int,
        evidence_ids: list[str],
        purpose: str,
        expected_behavior: str,
        framework: str,
        test_code: str,
        *,
        owner_id: str,
    ) -> RegressionTestProposal:
        """Persist a review-only test proposal linked to one existing patch proposal."""

        owner_id = self._require_owner_id(owner_id)
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN")
            cursor = connection.execute(
                """
                INSERT INTO regression_test_proposals (
                    investigation_id, patch_proposal_id, hypothesis_id, evidence_ids_json,
                    purpose, expected_behavior, framework, test_code, status, created_at
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, 'unverified', ?
                WHERE EXISTS (
                    SELECT 1 FROM investigations
                    WHERE id = ? AND owner_id = ?
                ) AND EXISTS (
                    SELECT 1 FROM patch_proposals
                    WHERE id = ? AND investigation_id = ? AND hypothesis_id = ?
                )
                """,
                (
                    investigation_id,
                    patch_proposal_id,
                    hypothesis_id,
                    json.dumps(evidence_ids),
                    purpose,
                    expected_behavior,
                    framework,
                    test_code,
                    created_at,
                    investigation_id,
                    owner_id,
                    patch_proposal_id,
                    investigation_id,
                    hypothesis_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(investigation_id)
            test_id = self._last_insert_id(connection, cursor, "regression_test_proposals")
        detail = self.get(investigation_id, owner_id)
        if detail is None or test_id is None:
            raise KeyError(investigation_id)
        return next(item for item in detail.test_proposals if item.id == test_id)

    def add_verification_run(
        self,
        investigation_id: str,
        patch_proposal_id: int,
        test_proposal_id: int,
        status: str,
        outcome: str,
        exit_code: int | None,
        output_summary: str,
        runner_version: str,
        started_at: str,
        finished_at: str,
        patch_snapshot: str | None = None,
        test_snapshot: str | None = None,
        patch_sha256: str | None = None,
        test_sha256: str | None = None,
        *,
        owner_id: str,
    ) -> VerificationRun:
        """Persist only bounded, secret-free runner metadata."""

        owner_id = self._require_owner_id(owner_id)
        if (
            patch_snapshot is None
            or test_snapshot is None
            or patch_sha256 is None
            or test_sha256 is None
        ):
            raise ValueError("Verification provenance is incomplete.")
        if len(patch_snapshot) > 12_000 or len(test_snapshot) > 8_000:
            raise ValueError("Verification provenance is oversized.")
        if hashlib.sha256(patch_snapshot.encode("utf-8")).hexdigest() != patch_sha256:
            raise ValueError("Patch provenance hash does not match its snapshot.")
        if hashlib.sha256(test_snapshot.encode("utf-8")).hexdigest() != test_sha256:
            raise ValueError("Test provenance hash does not match its snapshot.")

        with self._connect() as connection:
            connection.execute("BEGIN")
            cursor = connection.execute(
                """
                INSERT INTO verification_runs (
                    investigation_id, patch_proposal_id, test_proposal_id, status, outcome,
                    exit_code, output_summary, runner_version, started_at, finished_at,
                    patch_snapshot, test_snapshot, patch_sha256, test_sha256
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                WHERE EXISTS (
                    SELECT 1 FROM investigations
                    WHERE id = ? AND owner_id = ?
                ) AND EXISTS (
                    SELECT 1 FROM regression_test_proposals
                    WHERE id = ? AND investigation_id = ? AND patch_proposal_id = ?
                )
                """,
                (
                    investigation_id,
                    patch_proposal_id,
                    test_proposal_id,
                    status,
                    outcome,
                    exit_code,
                    output_summary[:1_000],
                    runner_version[:120],
                    started_at,
                    finished_at,
                    patch_snapshot,
                    test_snapshot,
                    patch_sha256,
                    test_sha256,
                    investigation_id,
                    owner_id,
                    test_proposal_id,
                    investigation_id,
                    patch_proposal_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(investigation_id)
            run_id = self._last_insert_id(connection, cursor, "verification_runs")
        detail = self.get(investigation_id, owner_id)
        if detail is None or run_id is None:
            raise KeyError(investigation_id)
        return next(item for item in detail.verification_runs if item.id == run_id)


def create_repository(settings) -> InvestigationRepository:
    """Select PostgreSQL only when explicitly configured; SQLite remains local default."""

    return InvestigationRepository(settings.database_url or settings.database_path)
