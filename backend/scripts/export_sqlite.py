"""Export SQLite metadata and verified private artifacts into a migration bundle."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.migration_common import (  # noqa: E402
    SCHEMA_VERSION,
    TABLE_COLUMNS,
    TABLE_DEFINITIONS,
    artifact_extension,
    json_report,
    open_sqlite_readonly,
    sha256,
)


def _copy_verified(source: Path, destination: Path, expected_hash: str, expected_size: int) -> None:
    try:
        content = source.read_bytes()
    except OSError as error:
        raise RuntimeError("A source artifact is unavailable.") from error
    if len(content) != expected_size or sha256(content) != expected_hash:
        raise RuntimeError("A source artifact checksum does not match metadata.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        try:
            existing = destination.read_bytes()
        except OSError as error:
            raise RuntimeError("The migration bundle artifact is unreadable.") from error
        if existing != content:
            raise RuntimeError("The migration bundle already contains different artifact bytes.")
        return
    try:
        with destination.open("xb") as stream:
            stream.write(content)
    except OSError as error:
        raise RuntimeError("The migration bundle artifact could not be written.") from error


def export(sqlite_path: Path, artifacts_root: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.json"
    with open_sqlite_readonly(sqlite_path) as connection:
        version = connection.execute(
            "SELECT value FROM schema_metadata WHERE key = ?", ("schema_version",)
        ).fetchone()
        if version is None or int(version[0]) != SCHEMA_VERSION:
            raise RuntimeError("SQLite schema version is not supported for migration.")

        tables = []
        rows_by_table: dict[str, list[dict]] = {}
        for table_name, _ in TABLE_DEFINITIONS:
            columns = ", ".join(TABLE_COLUMNS[table_name])
            rows = [
                dict(row)
                for row in connection.execute(f"SELECT {columns} FROM {table_name}")
            ]
            rows_by_table[table_name] = rows
            tables.append(
                {"name": table_name, "count": len(rows), "ids": _row_ids(table_name, rows)}
            )

        artifact_entries = []
        for row in rows_by_table["artifacts"]:
            extension = artifact_extension(row["original_name"])
            source = artifacts_root / row["investigation_id"] / f'{row["id"]}{extension}'
            relative = Path("artifacts") / row["investigation_id"] / f'{row["id"]}{extension}'
            destination = output_dir / relative
            _copy_verified(source, destination, row["sha256"], int(row["size_bytes"]))
            artifact_entries.append(
                {
                    "investigation_id": row["investigation_id"],
                    "artifact_id": row["id"],
                    "name": row["original_name"],
                    "size_bytes": row["size_bytes"],
                    "sha256": row["sha256"],
                    "bundle_path": relative.as_posix(),
                }
            )

    manifest = {
        "format": "proofpatch-migration-bundle-v1",
        "schema_version": SCHEMA_VERSION,
        "tables": tables,
        "rows": rows_by_table,
        "artifacts": artifact_entries,
    }
    json_report(manifest_path, manifest)
    return {"status": "exported", "schema_version": SCHEMA_VERSION, "tables": tables}


def _row_ids(table_name: str, rows: list[dict]) -> list[str]:
    if table_name == "schema_metadata":
        return [str(row["key"]) for row in rows]
    if table_name == "evidence_items":
        return [f'{row["investigation_id"]}:{row["id"]}' for row in rows]
    return [str(row["id"]) for row in rows]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = export(args.sqlite, args.artifacts, args.output)
    except Exception as error:
        print(f"MIGRATION_EXPORT_FAILED error={type(error).__name__}")
        return 1
    print(f"MIGRATION_EXPORT_OK tables={len(report['tables'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
