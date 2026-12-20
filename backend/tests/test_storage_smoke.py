from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.investigations.repository import InvestigationRepository
from scripts.storage_smoke_test import (
    CleanupRefused,
    SmokeResource,
    cleanup_database,
    verify_artifact_bytes,
)

FIXTURE = b"proofpatch storage smoke fixture\n"


class _Cursor:
    def __init__(self, cursor) -> None:
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._cursor.close()

    def execute(self, query, parameters=()):
        self._cursor.execute(query.replace("%s", "?"), parameters)
        return self

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    @property
    def rowcount(self):
        return self._cursor.rowcount


class _Connection:
    def __init__(self, connection) -> None:
        self._connection = connection

    def cursor(self):
        return _Cursor(self._connection.cursor())


def _resource(created_at: str = "2026-01-01T00:00:00+00:00") -> SmokeResource:
    artifact = StoredArtifact(
        "artifact-1",
        "smoke.txt",
        len(FIXTURE),
        "",
        False,
        hashlib.sha256(FIXTURE).hexdigest(),
    )
    return SmokeResource("investigation-1", created_at, (artifact,))


def _create_database(path: Path, resource: SmokeResource) -> None:
    initialize_database(path)
    InvestigationRepository(path).create(
        resource.investigation_id,
        list(resource.artifacts),
        [],
        created_at=resource.created_at,
        owner_id="owner",
    )


def test_cleanup_deletes_only_owned_investigation(tmp_path: Path) -> None:
    resource = _resource()
    database = tmp_path / "proofpatch.sqlite3"
    _create_database(database, resource)

    with sqlite3.connect(database) as connection:
        cleanup_database(_Connection(connection), resource)

    assert InvestigationRepository(database).get(resource.investigation_id) is None


def test_cleanup_refuses_unowned_investigation(tmp_path: Path) -> None:
    resource = _resource()
    database = tmp_path / "proofpatch.sqlite3"
    _create_database(database, resource)

    with sqlite3.connect(database) as connection:
        with pytest.raises(CleanupRefused):
            cleanup_database(_Connection(connection), _resource("different-timestamp"))

    assert InvestigationRepository(database).get(resource.investigation_id) is not None


class _Store:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def read_text(self, investigation_id, artifact):
        del investigation_id, artifact
        return self.content.decode("utf-8")


def test_artifact_readback_requires_exact_bytes_and_hash() -> None:
    resource = _resource()
    verify_artifact_bytes(_Store(FIXTURE), resource)
    with pytest.raises(RuntimeError, match="bytes or checksum"):
        verify_artifact_bytes(_Store(b"tampered\n"), resource)
