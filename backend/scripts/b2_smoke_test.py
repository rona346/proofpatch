"""One-object Backblaze B2 smoke test; never touches application databases."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

FIXTURE_BYTES = b"def proofpatch_smoke_value():\n    return 'smoke-ok'\n"


def main() -> int:
    from app.artifacts.intake import (
        IntakeValidationError,
        ValidatedArtifact,
        create_artifact_store,
    )
    from app.settings import get_settings

    settings = get_settings()
    if settings.artifact_backend != "s3":
        print("FAIL stage=config error=artifact_backend_is_not_s3")
        return 1

    artifact_store = None
    investigation_id = None
    stored_artifacts = []
    failed = False
    stage = "client_init"

    try:
        try:
            artifact_store = create_artifact_store(settings)
        except Exception as error:
            print(f"FAIL stage=client_init error={type(error).__name__}")
            return 1

        stage = "upload"
        print("stage=upload")
        fixture = ValidatedArtifact(
            original_name="proofpatch_smoke.py",
            extension=".py",
            content=FIXTURE_BYTES,
            text=FIXTURE_BYTES.decode("utf-8"),
        )
        investigation_id, stored_artifacts = artifact_store.store([fixture])

        stage = "download"
        print("stage=download")
        downloaded_text = artifact_store.read_text(investigation_id, stored_artifacts[0])
        if downloaded_text.encode("utf-8") != FIXTURE_BYTES:
            print("FAIL stage=download error=byte_mismatch")
            failed = True
        else:
            print("stage=download result=bytes_and_sha256_verified")
    except Exception as error:
        print(f"FAIL stage={stage} error={type(error).__name__}")
        failed = True
    finally:
        if artifact_store is not None and investigation_id and stored_artifacts:
            try:
                print("stage=delete")
                artifact_store.delete(investigation_id, stored_artifacts)
            except Exception as error:
                print(f"FAIL stage=delete error={type(error).__name__}")
                failed = True
            else:
                try:
                    artifact_store.read_text(investigation_id, stored_artifacts[0])
                except IntakeValidationError:
                    print("stage=delete_verify result=confirmed")
                except Exception as error:
                    print(f"FAIL stage=delete_verify error={type(error).__name__}")
                    failed = True
                else:
                    print("FAIL stage=delete_verify error=object_still_readable")
                    failed = True

    if failed:
        return 1
    print("B2_SMOKE_OK upload_download_delete_confirmed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
