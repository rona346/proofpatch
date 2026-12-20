"""Small SQLite initialization layer for the Day 1 foundation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 8
AUTH_SCHEMA_VERSION = 1


def _has_investigation_scoped_evidence_key(connection: sqlite3.Connection) -> bool:
    columns = connection.execute("PRAGMA table_info(evidence_items)").fetchall()
    primary_key = [(row[1], row[5]) for row in columns if row[5]]
    return primary_key == [("investigation_id", 1), ("id", 2)]


def _migrate_evidence_primary_key(connection: sqlite3.Connection) -> None:
    """Rebuild legacy evidence storage with investigation-scoped identity atomically."""

    if _has_investigation_scoped_evidence_key(connection):
        return
    connection.execute("BEGIN")
    connection.execute("DROP INDEX IF EXISTS idx_evidence_investigation")
    connection.execute("ALTER TABLE evidence_items RENAME TO evidence_items_legacy")
    connection.execute(
        """
        CREATE TABLE evidence_items (
            investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
            id TEXT NOT NULL,
            type TEXT NOT NULL,
            source_artifact_id TEXT REFERENCES artifacts(id) ON DELETE SET NULL,
            file_reference TEXT,
            start_line INTEGER,
            end_line INTEGER,
            content TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            occurrence_count INTEGER NOT NULL CHECK (occurrence_count >= 1),
            PRIMARY KEY (investigation_id, id)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO evidence_items (
            investigation_id, id, type, source_artifact_id, file_reference,
            start_line, end_line, content, extraction_method, occurrence_count
        )
        SELECT investigation_id, id, type, source_artifact_id, file_reference,
               start_line, end_line, content, extraction_method, occurrence_count
        FROM evidence_items_legacy
        """
    )
    connection.execute("DROP TABLE evidence_items_legacy")
    connection.execute(
        "CREATE INDEX idx_evidence_investigation ON evidence_items(investigation_id)"
    )


def _stored_schema_version(connection: sqlite3.Connection) -> int:
    row = connection.execute(
        "SELECT value FROM schema_metadata WHERE key = ?", ("schema_version",)
    ).fetchone()
    if row is None:
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return 0


def _migrate_verification_provenance(connection: sqlite3.Connection) -> None:
    """Add nullable provenance columns while preserving historical runs."""

    columns = {row[1] for row in connection.execute("PRAGMA table_info(verification_runs)")}
    additions = (
        ("patch_snapshot", "TEXT"),
        ("test_snapshot", "TEXT"),
        ("patch_sha256", "TEXT"),
        ("test_sha256", "TEXT"),
    )
    missing = [(name, kind) for name, kind in additions if name not in columns]
    if not missing:
        return
    connection.execute("BEGIN")
    for name, kind in missing:
        connection.execute(f"ALTER TABLE verification_runs ADD COLUMN {name} {kind}")


def _migrate_authentication(connection: sqlite3.Connection, owner_id: str = "owner") -> None:
    """Add single-owner ownership and server-side auth state without touching data."""

    columns = {row[1] for row in connection.execute("PRAGMA table_info(investigations)")}
    if "owner_id" not in columns:
        connection.execute(
            "ALTER TABLE investigations ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'owner'"
        )
    if owner_id != "owner":
        connection.execute(
            "UPDATE investigations SET owner_id = ? WHERE owner_id = 'owner'", (owner_id,)
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            token_hash TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            csrf_token_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_login_attempts (
            subject TEXT PRIMARY KEY,
            window_started_at TEXT NOT NULL,
            attempt_count INTEGER NOT NULL,
            blocked_until TEXT
        )
        """
    )
    connection.execute(
        """
        INSERT INTO schema_metadata (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        ("auth_schema_version", str(AUTH_SCHEMA_VERSION)),
    )


def initialize_database(database_path: Path, owner_id: str = "owner") -> None:
    """Create the SQLite file and apply the small, versioned MVP schema."""

    database_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS investigations (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                file_count INTEGER NOT NULL CHECK (file_count >= 0)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS artifacts (
                id TEXT PRIMARY KEY,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                original_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
                sha256 TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS evidence_items (
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                id TEXT NOT NULL,
                type TEXT NOT NULL,
                source_artifact_id TEXT REFERENCES artifacts(id) ON DELETE SET NULL,
                file_reference TEXT,
                start_line INTEGER,
                end_line INTEGER,
                content TEXT NOT NULL,
                extraction_method TEXT NOT NULL,
                occurrence_count INTEGER NOT NULL CHECK (occurrence_count >= 1),
                PRIMARY KEY (investigation_id, id)
            )
            """
        )
        needs_migration = (
            _stored_schema_version(connection) < SCHEMA_VERSION
            or not _has_investigation_scoped_evidence_key(connection)
        )
        if needs_migration:
            _migrate_evidence_primary_key(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hypotheses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                claim TEXT NOT NULL,
                rationale TEXT NOT NULL,
                evidence_ids_json TEXT NOT NULL,
                confidence TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status = 'unverified')
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS patch_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id) ON DELETE CASCADE,
                artifact_id TEXT NOT NULL REFERENCES artifacts(id) ON DELETE CASCADE,
                evidence_ids_json TEXT NOT NULL,
                start_line INTEGER NOT NULL CHECK (start_line >= 1),
                end_line INTEGER NOT NULL CHECK (end_line >= start_line),
                rationale TEXT NOT NULL,
                unified_diff TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status = 'unverified'),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS regression_test_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                patch_proposal_id INTEGER NOT NULL REFERENCES patch_proposals(id) ON DELETE CASCADE,
                hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id) ON DELETE CASCADE,
                evidence_ids_json TEXT NOT NULL,
                purpose TEXT NOT NULL,
                expected_behavior TEXT NOT NULL,
                framework TEXT NOT NULL CHECK (framework = 'pytest'),
                test_code TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status = 'unverified'),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS verification_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                patch_proposal_id INTEGER NOT NULL REFERENCES patch_proposals(id) ON DELETE CASCADE,
                test_proposal_id INTEGER NOT NULL REFERENCES regression_test_proposals(id)
                    ON DELETE CASCADE,
                status TEXT NOT NULL CHECK (status IN ('not_verified', 'verified', 'inconclusive')),
                outcome TEXT NOT NULL,
                exit_code INTEGER,
                output_summary TEXT NOT NULL,
                runner_version TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                patch_snapshot TEXT,
                test_snapshot TEXT,
                patch_sha256 TEXT,
                test_sha256 TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_investigations_created_at "
            "ON investigations(created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_evidence_investigation "
            "ON evidence_items(investigation_id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_patch_proposals_investigation "
            "ON patch_proposals(investigation_id, id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_regression_tests_investigation "
            "ON regression_test_proposals(investigation_id, id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_verification_runs_investigation "
            "ON verification_runs(investigation_id, id)"
        )
        provenance_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(verification_runs)")
        }
        if _stored_schema_version(connection) < SCHEMA_VERSION or not {
            "patch_snapshot",
            "test_snapshot",
            "patch_sha256",
            "test_sha256",
        }.issubset(provenance_columns):
            _migrate_verification_provenance(connection)
        auth_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        investigation_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(investigations)")
        }
        auth_version = connection.execute(
            "SELECT value FROM schema_metadata WHERE key = ?", ("auth_schema_version",)
        ).fetchone()
        if (
            "owner_id" not in investigation_columns
            or "auth_sessions" not in auth_tables
            or "auth_login_attempts" not in auth_tables
            or auth_version is None
            or int(auth_version[0]) != AUTH_SCHEMA_VERSION
        ):
            _migrate_authentication(connection, owner_id)
        connection.execute(
            """
            INSERT INTO schema_metadata (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            ("schema_version", str(SCHEMA_VERSION)),
        )
