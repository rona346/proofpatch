"""Shared constants and validation for the offline migration tooling."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from app.artifacts.intake import ALLOWED_EXTENSIONS, S3ArtifactStore, validate_filename

SCHEMA_VERSION = 8
TABLE_DEFINITIONS = (
    ("schema_metadata", ("key",)),
    ("investigations", ("id",)),
    ("artifacts", ("id",)),
    ("evidence_items", ("investigation_id", "id")),
    ("hypotheses", ("id",)),
    ("patch_proposals", ("id",)),
    ("regression_test_proposals", ("id",)),
    ("verification_runs", ("id",)),
)
TABLE_COLUMNS = {
    "schema_metadata": ("key", "value"),
    "investigations": ("id", "created_at", "status", "file_count"),
    "artifacts": ("id", "investigation_id", "original_name", "size_bytes", "sha256"),
    "evidence_items": (
        "investigation_id",
        "id",
        "type",
        "source_artifact_id",
        "file_reference",
        "start_line",
        "end_line",
        "content",
        "extraction_method",
        "occurrence_count",
    ),
    "hypotheses": (
        "id",
        "investigation_id",
        "claim",
        "rationale",
        "evidence_ids_json",
        "confidence",
        "status",
    ),
    "patch_proposals": (
        "id",
        "investigation_id",
        "hypothesis_id",
        "artifact_id",
        "evidence_ids_json",
        "start_line",
        "end_line",
        "rationale",
        "unified_diff",
        "status",
        "created_at",
    ),
    "regression_test_proposals": (
        "id",
        "investigation_id",
        "patch_proposal_id",
        "hypothesis_id",
        "evidence_ids_json",
        "purpose",
        "expected_behavior",
        "framework",
        "test_code",
        "status",
        "created_at",
    ),
    "verification_runs": (
        "id",
        "investigation_id",
        "patch_proposal_id",
        "test_proposal_id",
        "status",
        "outcome",
        "exit_code",
        "output_summary",
        "runner_version",
        "started_at",
        "finished_at",
        "patch_snapshot",
        "test_snapshot",
        "patch_sha256",
        "test_sha256",
    ),
}


def open_sqlite_readonly(path: Path) -> sqlite3.Connection:
    """Open SQLite with the engine's read-only URI mode."""

    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def load_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Migration manifest is unreadable.") from error
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise RuntimeError("Migration manifest schema version is unsupported.")
    if tuple(item.get("name") for item in manifest.get("tables", ())) != tuple(
        name for name, _ in TABLE_DEFINITIONS
    ):
        raise RuntimeError("Migration manifest table order is invalid.")
    return manifest


def artifact_extension(name: str) -> str:
    _, extension = validate_filename(name)
    if extension not in ALLOWED_EXTENSIONS:
        raise RuntimeError("Migration artifact extension is unsupported.")
    return extension


def artifact_key(store: S3ArtifactStore, investigation_id: str, artifact_id: str, name: str) -> str:
    return store._key(investigation_id, artifact_id, artifact_extension(name))


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def json_report(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)
