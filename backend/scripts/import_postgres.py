"""Import a migration bundle into PostgreSQL and private S3-compatible storage."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.artifacts.intake import S3ArtifactStore  # noqa: E402
from app.db.postgres import initialize_database  # noqa: E402
from app.settings import get_settings  # noqa: E402
from scripts.migration_common import (  # noqa: E402
    TABLE_COLUMNS,
    TABLE_DEFINITIONS,
    artifact_key,
    json_report,
    load_manifest,
    sha256,
)


def _client_error_code(error: Exception) -> str | None:
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return None
    details = response.get("Error")
    if not isinstance(details, dict):
        return None
    return str(details.get("Code"))


def _delete_uploaded(store: S3ArtifactStore, keys: list[str]) -> None:
    for key in keys:
        try:
            store._client.delete_object(Bucket=store._bucket, Key=key)
        except Exception as error:
            raise RuntimeError("Object-store cleanup failed.") from error


def _upload_artifacts(bundle: Path, manifest: dict, store: S3ArtifactStore) -> list[str]:
    newly_uploaded: list[str] = []
    try:
        for entry in manifest["artifacts"]:
            content_path = bundle / entry["bundle_path"]
            content = content_path.read_bytes()
            if len(content) != int(entry["size_bytes"]) or sha256(content) != entry["sha256"]:
                raise RuntimeError("Migration bundle artifact checksum mismatch.")
            key = artifact_key(
                store, entry["investigation_id"], entry["artifact_id"], entry["name"]
            )
            try:
                store._client.head_object(Bucket=store._bucket, Key=key)
            except Exception as error:
                if _client_error_code(error) not in {"404", "NoSuchKey", "NotFound"}:
                    raise RuntimeError("Object-store lookup failed.") from error
                store._client.put_object(
                    Bucket=store._bucket,
                    Key=key,
                    Body=content,
                    ContentType="text/plain; charset=utf-8",
                )
                newly_uploaded.append(key)

            response = store._client.get_object(Bucket=store._bucket, Key=key)
            body = response["Body"]
            try:
                existing = body.read(len(content) + 1)
            finally:
                close = getattr(body, "close", None)
                if close is not None:
                    close()
            if existing != content:
                raise RuntimeError("Existing object content differs from the migration bundle.")
    except Exception:
        _delete_uploaded(store, newly_uploaded)
        raise
    return newly_uploaded


def _validate_artifact_entries(manifest: dict) -> None:
    rows = manifest["rows"].get("artifacts")
    entries = manifest.get("artifacts")
    if not isinstance(rows, list) or not isinstance(entries, list):
        raise RuntimeError("Migration artifact metadata is invalid.")
    expected = {
        row["id"]: (
            row["investigation_id"],
            row["original_name"],
            row["size_bytes"],
            row["sha256"],
        )
        for row in rows
    }
    actual = {
        entry["artifact_id"]: (
            entry["investigation_id"],
            entry["name"],
            entry["size_bytes"],
            entry["sha256"],
        )
        for entry in entries
    }
    if actual != expected:
        raise RuntimeError("Migration artifact metadata does not match the database rows.")


def _insert_rows(connection, manifest: dict) -> None:
    with connection.cursor() as cursor:
        for table_name, primary_key in TABLE_DEFINITIONS:
            columns = TABLE_COLUMNS[table_name]
            expected_rows = manifest["rows"].get(table_name)
            if not isinstance(expected_rows, list):
                raise RuntimeError("Migration manifest rows are invalid.")
            placeholders = ", ".join("%s" for _ in columns)
            column_sql = ", ".join(columns)
            where_sql = " AND ".join(f"{column} = %s" for column in primary_key)
            select_sql = f"SELECT {column_sql} FROM {table_name} WHERE {where_sql}"
            insert_sql = f"INSERT INTO {table_name} ({column_sql}) VALUES ({placeholders})"
            for row in expected_rows:
                if set(row) != set(columns):
                    raise RuntimeError("Migration manifest columns are invalid.")
                values = tuple(row[column] for column in columns)
                existing = cursor.execute(
                    select_sql, tuple(row[column] for column in primary_key)
                ).fetchone()
                if existing is not None:
                    if tuple(existing) != values:
                        raise RuntimeError(f"Existing {table_name} row differs from the bundle.")
                    continue
                cursor.execute(insert_sql, values)
        for table_name in (
            "hypotheses",
            "patch_proposals",
            "regression_test_proposals",
            "verification_runs",
        ):
            cursor.execute(
                "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM " + table_name,
                (table_name,),
            )


def import_bundle(bundle: Path, database_url: str, settings, report_path: Path) -> dict:
    manifest = load_manifest(bundle / "manifest.json")
    _validate_artifact_entries(manifest)
    if settings.artifact_backend != "s3":
        raise RuntimeError("S3 artifact backend must be explicitly enabled for migration.")
    store = S3ArtifactStore(
        settings.s3_endpoint_url,
        settings.s3_bucket,
        settings.s3_region,
        settings.s3_access_key_id,
        settings.s3_secret_access_key,
    )
    newly_uploaded = []
    try:
        newly_uploaded = _upload_artifacts(bundle, manifest, store)
        initialize_database(database_url)
        import psycopg

        with psycopg.connect(database_url) as connection:
            _insert_rows(connection, manifest)
    except Exception:
        _delete_uploaded(store, newly_uploaded)
        raise

    report = {
        "status": "imported",
        "schema_version": manifest["schema_version"],
        "tables": manifest["tables"],
        "artifact_count": len(manifest["artifacts"]),
    }
    json_report(report_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    settings = get_settings()
    database_url = settings.database_url
    if not database_url:
        print("MIGRATION_IMPORT_FAILED error=database_url_missing")
        return 1
    report_path = args.report or args.bundle / "import_report.json"
    try:
        report = import_bundle(args.bundle, database_url, settings, report_path)
    except Exception as error:
        print(f"MIGRATION_IMPORT_FAILED error={type(error).__name__}")
        return 1
    print(f"MIGRATION_IMPORT_OK artifacts={report['artifact_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
