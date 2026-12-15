"""Small SQLite initialization layer for the Day 1 foundation."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def initialize_database(database_path: Path) -> None:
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
                id TEXT PRIMARY KEY,
                investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
                type TEXT NOT NULL,
                source_artifact_id TEXT REFERENCES artifacts(id) ON DELETE SET NULL,
                file_reference TEXT,
                start_line INTEGER,
                end_line INTEGER,
                content TEXT NOT NULL,
                extraction_method TEXT NOT NULL,
                occurrence_count INTEGER NOT NULL CHECK (occurrence_count >= 1)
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
            """
            INSERT INTO schema_metadata (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            ("schema_version", "2"),
        )
