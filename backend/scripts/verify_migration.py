"""Verify a migration bundle against PostgreSQL and private S3 objects."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.artifacts.intake import S3ArtifactStore  # noqa: E402
from app.settings import get_settings  # noqa: E402
from scripts.migration_common import (  # noqa: E402
    TABLE_COLUMNS,
    TABLE_DEFINITIONS,
    artifact_key,
    json_report,
    load_manifest,
    sha256,
)


def _verify_database(connection, manifest: dict) -> list[dict]:
    results = []
    with connection.cursor() as cursor:
        for table_name, primary_key in TABLE_DEFINITIONS:
            columns = TABLE_COLUMNS[table_name]
            expected_rows = manifest["rows"].get(table_name)
            if not isinstance(expected_rows, list):
                raise RuntimeError("Migration manifest rows are invalid.")
            column_sql = ", ".join(columns)
            order_sql = ", ".join(primary_key)
            actual_rows = cursor.execute(
                f"SELECT {column_sql} FROM {table_name} ORDER BY {order_sql}"
            ).fetchall()
            actual_map = {
                tuple(row[columns.index(key)] for key in primary_key): tuple(row)
                for row in actual_rows
            }
            expected_map = {
                tuple(row[key] for key in primary_key): tuple(row[column] for column in columns)
                for row in expected_rows
            }
            if len(expected_map) != len(expected_rows):
                raise RuntimeError(f"Migration table {table_name} has duplicate bundle keys.")
            for key, expected in expected_map.items():
                actual = actual_map.get(key)
                if actual is None:
                    raise RuntimeError(f"Migration table {table_name} is missing bundle row.")
                if actual != expected:
                    raise RuntimeError(f"Migration table {table_name} has a mismatched bundle row.")
            results.append(
                {
                    "name": table_name,
                    "bundle_count": len(expected_rows),
                    "matched_count": len(expected_map),
                    "extra_existing_count": len(actual_map) - len(expected_map),
                }
            )
    return results


def _verify_artifacts(bundle: Path, manifest: dict, store: S3ArtifactStore) -> int:
    for entry in manifest["artifacts"]:
        content = (bundle / entry["bundle_path"]).read_bytes()
        if len(content) != int(entry["size_bytes"]) or sha256(content) != entry["sha256"]:
            raise RuntimeError("Migration bundle artifact checksum mismatch.")
        key = artifact_key(store, entry["investigation_id"], entry["artifact_id"], entry["name"])
        response = store._client.get_object(Bucket=store._bucket, Key=key)
        body = response["Body"]
        try:
            remote = body.read(len(content) + 1)
        finally:
            close = getattr(body, "close", None)
            if close is not None:
                close()
        if remote != content or sha256(remote) != entry["sha256"]:
            raise RuntimeError("Migrated artifact checksum mismatch.")
    return len(manifest["artifacts"])


def verify(bundle: Path, database_url: str, settings, report_path: Path) -> dict:
    manifest = load_manifest(bundle / "manifest.json")
    if settings.artifact_backend != "s3":
        raise RuntimeError("S3 artifact backend must be explicitly enabled for verification.")
    store = S3ArtifactStore(
        settings.s3_endpoint_url,
        settings.s3_bucket,
        settings.s3_region,
        settings.s3_access_key_id,
        settings.s3_secret_access_key,
    )
    import psycopg

    with psycopg.connect(
        database_url, options="-c default_transaction_read_only=on"
    ) as connection:
        connection.read_only = True
        table_results = _verify_database(connection, manifest)
    artifact_count = _verify_artifacts(bundle, manifest, store)
    report = {
        "status": "verified",
        "schema_version": manifest["schema_version"],
        "tables": table_results,
        "artifact_count": artifact_count,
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
        print("MIGRATION_VERIFY_FAILED error=database_url_missing")
        return 1
    report_path = args.report or args.bundle / "verification_report.json"
    try:
        report = verify(args.bundle, database_url, settings, report_path)
    except Exception as error:
        print(f"MIGRATION_VERIFY_FAILED error={type(error).__name__}")
        return 1
    print(f"MIGRATION_VERIFY_OK artifacts={report['artifact_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
