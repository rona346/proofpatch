"""Internal Neon+B2 smoke test; never expose this as an API route."""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.artifacts.intake import (  # noqa: E402
    IntakeValidationError,
    S3ArtifactStore,
    StoredArtifact,
    ValidatedArtifact,
    create_artifact_store,
)
from app.investigations.repository import create_repository  # noqa: E402
from app.settings import get_settings  # noqa: E402

FIXTURE_BYTES = b"proofpatch storage smoke fixture\n"


@dataclass(frozen=True)
class SmokeResource:
    investigation_id: str
    created_at: str
    artifacts: tuple[StoredArtifact, ...]


class CleanupRefused(RuntimeError):
    """Raised when ownership cannot be established exactly."""


def verify_artifact_bytes(store: S3ArtifactStore, resource: SmokeResource) -> None:
    if len(resource.artifacts) != 1:
        raise CleanupRefused("Smoke resource artifact count is not one.")
    artifact = resource.artifacts[0]
    text = store.read_text(resource.investigation_id, artifact)
    content = text.encode("utf-8")
    if content != FIXTURE_BYTES or hashlib.sha256(content).hexdigest() != artifact.sha256:
        raise RuntimeError("Smoke artifact bytes or checksum did not match.")


def cleanup_database(connection, resource: SmokeResource) -> None:
    """Delete only an ownership-verified smoke investigation in one transaction."""

    assert_database_ownership(connection, resource)
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM evidence_items WHERE investigation_id = %s",
            (resource.investigation_id,),
        )
        for artifact in resource.artifacts:
            deleted = cursor.execute(
                "DELETE FROM artifacts WHERE investigation_id = %s AND id = %s",
                (resource.investigation_id, artifact.id),
            ).rowcount
            if deleted != 1:
                raise CleanupRefused("Smoke artifact cleanup was incomplete.")
        deleted = cursor.execute(
            "DELETE FROM investigations "
            "WHERE id = %s AND created_at = %s AND status = %s AND file_count = %s",
            (resource.investigation_id, resource.created_at, "received", len(resource.artifacts)),
        ).rowcount
        if deleted != 1:
            raise CleanupRefused("Smoke investigation cleanup was incomplete.")


def assert_database_ownership(connection, resource: SmokeResource) -> None:
    """Refuse cleanup unless the database still exactly owns this smoke resource."""

    with connection.cursor() as cursor:
        row = cursor.execute(
            "SELECT created_at, status, file_count FROM investigations WHERE id = %s",
            (resource.investigation_id,),
        ).fetchone()
        expected_summary = (resource.created_at, "received", len(resource.artifacts))
        if row is None or tuple(row) != expected_summary:
            raise CleanupRefused("Smoke investigation ownership could not be established.")

        actual_artifacts = cursor.execute(
            "SELECT id, size_bytes, sha256 FROM artifacts "
            "WHERE investigation_id = %s ORDER BY id",
            (resource.investigation_id,),
        ).fetchall()
        expected_artifacts = sorted(
            (artifact.id, artifact.size_bytes, artifact.sha256)
            for artifact in resource.artifacts
        )
        if [tuple(item) for item in actual_artifacts] != expected_artifacts:
            raise CleanupRefused("Smoke artifact ownership could not be established.")


def cleanup_resource(
    store: S3ArtifactStore,
    database_url: str,
    resource: SmokeResource,
    database_created: bool,
) -> None:
    """Delete the exact B2 object and ownership-verified Neon rows."""

    if database_created:
        import psycopg

        with psycopg.connect(database_url) as connection:
            connection.read_only = True
            with connection.transaction():
                assert_database_ownership(connection, resource)

    store.delete(resource.investigation_id, list(resource.artifacts))
    try:
        store.read_text(resource.investigation_id, resource.artifacts[0])
    except IntakeValidationError:
        pass
    else:
        raise CleanupRefused("Smoke artifact remained readable after deletion.")

    if database_created:
        import psycopg

        with psycopg.connect(database_url) as connection:
            connection.execute("BEGIN")
            cleanup_database(connection, resource)


def run() -> int:
    settings = get_settings()
    if not settings.database_url or settings.artifact_backend != "s3":
        print("SMOKE_FAILED stage=config error=neon_and_s3_required")
        return 1

    store = create_artifact_store(settings)
    resource: SmokeResource | None = None
    database_created = False
    failed = False
    try:
        print("SMOKE stage=upload")
        fixture = ValidatedArtifact(
            "proofpatch_internal_smoke.txt",
            ".txt",
            FIXTURE_BYTES,
            FIXTURE_BYTES.decode("utf-8"),
        )
        investigation_id, artifacts = store.store([fixture])
        created_at = datetime.now(timezone.utc).isoformat()
        resource = SmokeResource(investigation_id, created_at, tuple(artifacts))

        print("SMOKE stage=artifact_read")
        verify_artifact_bytes(store, resource)

        print("SMOKE stage=database_insert")
        create_repository(settings).create(
            resource.investigation_id,
            list(resource.artifacts),
            [],
            created_at=resource.created_at,
        )
        database_created = True
        print("SMOKE stage=database_readback result=ok")
    except Exception as error:
        print(f"SMOKE_FAILED stage=execution error={type(error).__name__}")
        failed = True
    finally:
        if resource is not None:
            try:
                print("SMOKE stage=cleanup")
                cleanup_resource(store, settings.database_url, resource, database_created)
                print("SMOKE stage=cleanup result=confirmed")
            except Exception as error:
                print(f"SMOKE_FAILED stage=cleanup error={type(error).__name__}")
                failed = True

    if failed or not database_created:
        return 1
    print("PROOFPATCH_STORAGE_SMOKE_OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
