from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from app.artifacts.intake import S3ArtifactStore, StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository
from scripts.export_sqlite import export
from scripts.import_postgres import _delete_uploaded, _insert_rows, _upload_artifacts
from scripts.migration_common import TABLE_COLUMNS, TABLE_DEFINITIONS
from scripts.verify_migration import _verify_database


def _database_with_artifact(tmp_path: Path) -> tuple[Path, Path]:
    database = tmp_path / "source.sqlite3"
    artifacts = tmp_path / "artifacts"
    initialize_database(database)
    content = b"def value():\n    return 1\n"
    artifact = StoredArtifact(
        "a",
        "source.py",
        len(content),
        "def value():\n    return 1\n",
        False,
        hashlib.sha256(content).hexdigest(),
    )
    evidence = EvidenceRecord(
        "e", "source_snippet", artifact.id, "source.py", 1, 2, artifact.preview, "test"
    )
    InvestigationRepository(database).create("i", [artifact], [evidence], owner_id="owner")
    destination = artifacts / "i"
    destination.mkdir(parents=True)
    (destination / "a.py").write_bytes(content)
    return database, artifacts


def test_export_ro(tmp_path: Path) -> None:
    database, artifacts = _database_with_artifact(tmp_path)
    bundle = tmp_path / "bundle"

    report = export(database, artifacts, bundle)

    assert report["status"] == "exported"
    manifest = (bundle / "manifest.json").read_text(encoding="utf-8")
    assert '"schema_version": 8' in manifest
    assert (bundle / "artifacts/i/a.py").read_bytes() == (
        b"def value():\n    return 1\n"
    )
    with pytest.raises(sqlite3.OperationalError):
        with sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True) as connection:
            connection.execute(
                "INSERT INTO investigations VALUES ('blocked', 'now', 'received', 0)"
            )


class _MissingObject(Exception):
    response = {"Error": {"Code": "404"}}


class _Body:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def read(self, limit: int) -> bytes:
        return self.content[:limit]

    def close(self) -> None:
        return None


class _Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_count = 0

    def head_object(self, *, Bucket: str, Key: str):
        del Bucket
        if Key not in self.objects:
            raise _MissingObject()

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str):
        del Bucket, ContentType
        self.objects[Key] = Body
        self.put_count += 1

    def get_object(self, *, Bucket: str, Key: str):
        del Bucket
        return {"Body": _Body(self.objects[Key])}

    def delete_object(self, *, Bucket: str, Key: str):
        del Bucket, Key


def test_upload_idempotent(tmp_path: Path) -> None:
    content = b"safe fixture\n"
    bundle = tmp_path / "bundle"
    artifact_path = bundle / "artifacts/i/a.py"
    artifact_path.parent.mkdir(parents=True)
    artifact_path.write_bytes(content)
    manifest = {
        "artifacts": [
            {
                "investigation_id": "i",
                "artifact_id": "a",
                "name": "a.py",
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "bundle_path": "artifacts/i/a.py",
            }
        ]
    }
    client = _Client()
    store = S3ArtifactStore(
        "https://s3.example.test",
        "private",
        "region",
        "key",
        "secret",
        client=client,
    )

    assert len(_upload_artifacts(bundle, manifest, store)) == 1
    assert _upload_artifacts(bundle, manifest, store) == []
    assert client.put_count == 1

    key = next(iter(client.objects))
    client.objects[key] = b"tampered"
    with pytest.raises(RuntimeError, match="Existing object content differs"):
        _upload_artifacts(bundle, manifest, store)


class _Cursor:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query, parameters=()):
        del parameters
        self.queries.append(query)
        return self

    def fetchone(self):
        return None


class _Connection:
    def __init__(self) -> None:
        self.cursor_instance = _Cursor()

    def cursor(self):
        return self.cursor_instance


def test_import_advances_all_integer_identity_sequences() -> None:
    connection = _Connection()
    _insert_rows(
        connection,
        {"rows": {name: [] for name in (
            "schema_metadata",
            "investigations",
            "artifacts",
            "evidence_items",
            "hypotheses",
            "patch_proposals",
            "regression_test_proposals",
            "verification_runs",
        )}},
    )
    sequence_queries = [query for query in connection.cursor_instance.queries if "setval" in query]
    assert len(sequence_queries) == 4


class _CleanupClient:
    def delete_object(self, *, Bucket: str, Key: str):
        del Bucket, Key
        raise RuntimeError("delete failed")


def test_cleanup_failure_is_reported_fail_closed() -> None:
    store = S3ArtifactStore(
        "https://s3.example.test",
        "private",
        "region",
        "key",
        "secret",
        client=_CleanupClient(),
    )
    with pytest.raises(RuntimeError, match="Object-store cleanup failed"):
        _delete_uploaded(store, ["generated-key"])


class _VerifyCursor:
    def __init__(self, rows: dict[str, list[tuple]]) -> None:
        self.rows = rows
        self.current: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query: str):
        table = query.split(" FROM ", 1)[1].split(" ORDER BY ", 1)[0]
        self.current = self.rows[table]
        return self

    def fetchall(self):
        return self.current


class _VerifyConnection:
    def __init__(self, rows: dict[str, list[tuple]]) -> None:
        self.cursor_instance = _VerifyCursor(rows)

    def cursor(self):
        return self.cursor_instance


def _verification_manifest(verification_row: tuple | None = None) -> dict:
    rows = {name: [] for name, _ in TABLE_DEFINITIONS}
    rows["investigations"] = [{
        "id": "i",
        "created_at": "2026-01-01T00:00:00+00:00",
        "status": "received",
        "file_count": 0,
    }]
    if verification_row is not None:
        rows["verification_runs"] = [
            dict(zip(TABLE_COLUMNS["verification_runs"], verification_row, strict=True))
        ]
    return {"rows": rows}


def _rows_from_manifest(manifest: dict) -> dict[str, list[tuple]]:
    return {
        table: [tuple(row[column] for column in TABLE_COLUMNS[table]) for row in rows]
        for table, rows in manifest["rows"].items()
    }


def test_verification_allows_unrelated_existing_rows() -> None:
    manifest = _verification_manifest()
    actual = _rows_from_manifest(manifest)
    actual["investigations"].append(("unrelated", "now", "received", 0))

    results = _verify_database(_VerifyConnection(actual), manifest)

    investigation_result = next(item for item in results if item["name"] == "investigations")
    assert investigation_result == {
        "name": "investigations",
        "bundle_count": 1,
        "matched_count": 1,
        "extra_existing_count": 1,
    }


def test_verification_fails_for_missing_bundle_row() -> None:
    manifest = _verification_manifest()
    actual = _rows_from_manifest(manifest)
    actual["investigations"] = []

    with pytest.raises(RuntimeError, match="missing bundle row"):
        _verify_database(_VerifyConnection(actual), manifest)


def test_verification_fails_for_mismatched_existing_row() -> None:
    manifest = _verification_manifest()
    actual = _rows_from_manifest(manifest)
    actual["investigations"][0] = ("i", "changed", "received", 0)

    with pytest.raises(RuntimeError, match="mismatched bundle row"):
        _verify_database(_VerifyConnection(actual), manifest)


def test_verification_preserves_historical_null_provenance() -> None:
    verification_row = (
        1,
        "i",
        2,
        3,
        "not_verified",
        "runner_unavailable",
        None,
        "unavailable",
        "runner",
        "2026-01-01T00:00:00+00:00",
        "2026-01-01T00:00:01+00:00",
        None,
        None,
        None,
        None,
    )
    manifest = _verification_manifest(verification_row)
    results = _verify_database(_VerifyConnection(_rows_from_manifest(manifest)), manifest)

    verification_result = next(item for item in results if item["name"] == "verification_runs")
    assert verification_result["matched_count"] == 1
