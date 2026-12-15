"""Parameterized SQLite persistence for investigations and observed evidence."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.artifacts.intake import StoredArtifact
from app.evidence.extractor import EvidenceRecord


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


class InvestigationRepository:
    """Repository that never reads or returns private artifact filesystem paths."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def create(
        self,
        investigation_id: str,
        artifacts: list[StoredArtifact],
        evidence: list[EvidenceRecord],
        *,
        created_at: str | None = None,
    ) -> InvestigationSummary:
        """Persist one complete intake in a transaction or roll all rows back."""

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
                "INSERT INTO investigations (id, created_at, status, file_count) "
                "VALUES (?, ?, ?, ?)",
                (summary.id, summary.created_at, summary.status, summary.file_count),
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

    def list(self) -> list[InvestigationSummary]:
        """Return newest-first summaries without evidence or private artifact data."""

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, created_at, status, file_count FROM investigations "
                "ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [InvestigationSummary(**dict(row)) for row in rows]

    def get(self, investigation_id: str) -> InvestigationDetail | None:
        """Return persisted metadata and observed evidence for one opaque identifier."""

        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, created_at, status, file_count FROM investigations WHERE id = ?",
                (investigation_id,),
            ).fetchone()
            if row is None:
                return None
            artifact_rows = connection.execute(
                "SELECT id, original_name, size_bytes, sha256 FROM artifacts "
                "WHERE investigation_id = ? ORDER BY original_name ASC, id ASC",
                (investigation_id,),
            ).fetchall()
            evidence_rows = connection.execute(
                """
                SELECT id, type, source_artifact_id, file_reference, start_line, end_line,
                       content, extraction_method, occurrence_count
                FROM evidence_items WHERE investigation_id = ? ORDER BY rowid ASC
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
        )
