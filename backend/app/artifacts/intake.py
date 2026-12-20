"""Bounded validation and private storage for investigation intake files."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile

from app.evidence.extractor import redact_for_display

MAX_FILES = 20
MAX_FILE_BYTES = 1 * 1024 * 1024
MAX_TOTAL_INPUT_BYTES = 5 * 1024 * 1024
MAX_ERROR_LOG_BYTES = 64 * 1024
MAX_PREVIEW_CHARACTERS = 1_200

ALLOWED_EXTENSIONS = frozenset({".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".txt"})
ALLOWED_CONTENT_TYPES = frozenset(
    {
        "application/javascript",
        "application/json",
        "application/octet-stream",
        "text/javascript",
        "text/jsx",
        "text/plain",
        "text/typescript",
        "text/x-python",
    }
)

_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_SAFE_STORAGE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class IntakeValidationError(Exception):
    """A safe, user-facing validation failure without source-content disclosure."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class ValidatedArtifact:
    """Validated input held as data only; it is never executed or imported."""

    original_name: str
    extension: str
    content: bytes
    text: str


@dataclass(frozen=True)
class StoredArtifact:
    """Non-sensitive metadata returned to the browser after private storage."""

    id: str
    name: str
    size_bytes: int
    preview: str
    truncated: bool
    sha256: str


def validate_error_log(error_log: str) -> str:
    """Require a bounded, non-blank UTF-8 error log."""

    if not error_log.strip():
        raise IntakeValidationError("An error log is required.")
    if len(error_log.encode("utf-8")) > MAX_ERROR_LOG_BYTES:
        raise IntakeValidationError(
            f"The error log exceeds the {MAX_ERROR_LOG_BYTES // 1024} KiB limit.", 413
        )
    return error_log


def validate_filename(filename: str | None) -> tuple[str, str]:
    """Allow a simple filename only; paths are never accepted from clients."""

    if not filename:
        raise IntakeValidationError("Each uploaded file must have a filename.")
    if len(filename) > 255 or _UNSAFE_FILENAME.search(filename):
        raise IntakeValidationError("File names must not contain paths or control characters.")
    path = Path(filename)
    extension = path.suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise IntakeValidationError(f"Unsupported file type. Allowed extensions: {allowed}.")
    return filename, extension


def _safe_preview(text: str) -> tuple[str, bool]:
    """Bound display text and replace non-printing controls before returning it."""

    truncated = len(text) > MAX_PREVIEW_CHARACTERS
    preview = text[:MAX_PREVIEW_CHARACTERS]
    sanitized = "".join(
        character if character in {"\n", "\r", "\t"} or character.isprintable() else "�"
        for character in preview
    )
    return redact_for_display(sanitized), truncated


async def validate_upload(upload: UploadFile) -> ValidatedArtifact:
    """Read one bounded text artifact and validate its bytes without executing it."""

    filename, extension = validate_filename(upload.filename)
    content_type = (upload.content_type or "application/octet-stream").lower()
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise IntakeValidationError(f"{filename} has an unsupported content type.", 415)

    content = await upload.read(MAX_FILE_BYTES + 1)
    if not content:
        raise IntakeValidationError(f"{filename} is empty.")
    if len(content) > MAX_FILE_BYTES:
        raise IntakeValidationError(f"{filename} exceeds the 1 MiB file limit.", 413)
    if b"\x00" in content:
        raise IntakeValidationError(f"{filename} is not a text file.", 415)

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise IntakeValidationError(f"{filename} must be valid UTF-8 text.", 415) from error

    if extension == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as error:
            raise IntakeValidationError(f"{filename} must contain valid JSON.") from error

    return ValidatedArtifact(
        original_name=filename,
        extension=extension,
        content=content,
        text=text,
    )


class PrivateArtifactStore:
    """Store validated text using generated paths outside public frontend assets."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def store(self, artifacts: list[ValidatedArtifact]) -> tuple[str, list[StoredArtifact]]:
        """Persist a fully validated batch without using client file names as paths."""

        self.root.mkdir(parents=True, exist_ok=True)
        intake_id = uuid4().hex
        intake_directory = self.root / intake_id
        intake_directory.mkdir(parents=True, exist_ok=False)

        stored_artifacts: list[StoredArtifact] = []
        for artifact in artifacts:
            artifact_id = uuid4().hex
            destination = intake_directory / f"{artifact_id}{artifact.extension}"
            destination.write_bytes(artifact.content)
            preview, truncated = _safe_preview(artifact.text)
            stored_artifacts.append(
                StoredArtifact(
                    id=artifact_id,
                    name=artifact.original_name,
                    size_bytes=len(artifact.content),
                    preview=preview,
                    truncated=truncated,
                    sha256=hashlib.sha256(artifact.content).hexdigest(),
                )
            )

        return intake_id, stored_artifacts

    def read_text(self, investigation_id: str, artifact: StoredArtifact) -> str:
        """Read a known private artifact by generated identifiers only, never a client path."""

        extension = Path(artifact.name).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise IntakeValidationError("The requested artifact is not available.", 422)
        candidate = (self.root / investigation_id / f"{artifact.id}{extension}").resolve()
        if self.root not in candidate.parents:
            raise IntakeValidationError("The requested artifact is not available.", 422)
        try:
            content = candidate.read_bytes()
        except OSError as error:
            raise IntakeValidationError("The requested artifact is not available.", 422) from error
        if (
            len(content) > MAX_FILE_BYTES
            or b"\x00" in content
            or hashlib.sha256(content).hexdigest() != artifact.sha256
        ):
            raise IntakeValidationError("The requested artifact is not available.", 422)
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise IntakeValidationError("The requested artifact is not available.", 422) from error

    def delete(self, investigation_id: str, artifacts: list[StoredArtifact]) -> None:
        """Remove a failed intake using only generated, validated storage paths."""

        if not _SAFE_STORAGE_ID.fullmatch(investigation_id):
            raise IntakeValidationError("The artifact cleanup request is invalid.", 500)
        intake_directory = (self.root / investigation_id).resolve()
        if self.root not in intake_directory.parents:
            raise IntakeValidationError("The artifact cleanup request is invalid.", 500)
        for artifact in artifacts:
            _, extension = validate_filename(artifact.name)
            if not _SAFE_STORAGE_ID.fullmatch(artifact.id):
                raise IntakeValidationError("The artifact cleanup request is invalid.", 500)
            candidate = (intake_directory / f"{artifact.id}{extension}").resolve()
            if self.root not in candidate.parents:
                raise IntakeValidationError("The artifact cleanup request is invalid.", 500)
        try:
            shutil.rmtree(intake_directory)
        except FileNotFoundError:
            return
        except OSError as error:
            raise IntakeValidationError("Artifact cleanup failed.", 503) from error


class S3ArtifactStore:
    """Private S3-compatible storage for validated artifacts."""

    def __init__(
        self,
        endpoint_url: str | None,
        bucket: str | None,
        region: str | None,
        access_key_id: str | None,
        secret_access_key: str | None,
        *,
        client=None,
    ) -> None:
        if not all((endpoint_url, bucket, region, access_key_id, secret_access_key)):
            raise RuntimeError("S3 artifact storage is not fully configured.")
        if client is None:
            try:
                import boto3
            except ImportError as error:  # pragma: no cover - deployment dependency
                raise RuntimeError("boto3 is required for S3 artifact storage.") from error
            client = boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                region_name=region,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
            )
        self._client = client
        self._bucket = bucket

    @staticmethod
    def _key(investigation_id: str, artifact_id: str, extension: str) -> str:
        if not _SAFE_STORAGE_ID.fullmatch(investigation_id) or not _SAFE_STORAGE_ID.fullmatch(
            artifact_id
        ):
            raise IntakeValidationError("The artifact storage key is invalid.", 500)
        if extension not in ALLOWED_EXTENSIONS or "/" in extension or "\\" in extension:
            raise IntakeValidationError("The artifact storage key is invalid.", 500)
        return f"investigations/{investigation_id}/artifacts/{artifact_id}{extension}"

    def store(self, artifacts: list[ValidatedArtifact]) -> tuple[str, list[StoredArtifact]]:
        """Upload a validated batch and remove partial uploads on failure."""

        investigation_id = uuid4().hex
        stored_artifacts: list[StoredArtifact] = []
        uploaded_keys: list[str] = []
        try:
            for artifact in artifacts:
                artifact_id = uuid4().hex
                key = self._key(investigation_id, artifact_id, artifact.extension)
                self._client.put_object(
                    Bucket=self._bucket,
                    Key=key,
                    Body=artifact.content,
                    ContentType="text/plain; charset=utf-8",
                )
                uploaded_keys.append(key)
                preview, truncated = _safe_preview(artifact.text)
                stored_artifacts.append(
                    StoredArtifact(
                        id=artifact_id,
                        name=artifact.original_name,
                        size_bytes=len(artifact.content),
                        preview=preview,
                        truncated=truncated,
                        sha256=hashlib.sha256(artifact.content).hexdigest(),
                    )
                )
            return investigation_id, stored_artifacts
        except Exception as error:
            for key in uploaded_keys:
                try:
                    self._client.delete_object(Bucket=self._bucket, Key=key)
                except Exception:
                    pass
            if isinstance(error, IntakeValidationError):
                raise
            raise IntakeValidationError("Artifact storage is unavailable.", 503) from error

    def read_text(self, investigation_id: str, artifact: StoredArtifact) -> str:
        """Read and checksum-verify one private object."""

        try:
            _, extension = validate_filename(artifact.name)
            key = self._key(investigation_id, artifact.id, extension)
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            body = response["Body"]
            try:
                content = body.read(MAX_FILE_BYTES + 1)
            finally:
                close = getattr(body, "close", None)
                if close is not None:
                    close()
            if (
                len(content) > MAX_FILE_BYTES
                or b"\x00" in content
                or hashlib.sha256(content).hexdigest() != artifact.sha256
            ):
                raise IntakeValidationError("The requested artifact is not available.", 422)
            return content.decode("utf-8")
        except IntakeValidationError:
            raise
        except Exception as error:
            raise IntakeValidationError("The requested artifact is not available.", 422) from error

    def delete(self, investigation_id: str, artifacts: list[StoredArtifact]) -> None:
        """Delete only generated object keys during intake rollback."""

        try:
            for artifact in artifacts:
                _, extension = validate_filename(artifact.name)
                key = self._key(investigation_id, artifact.id, extension)
                self._client.delete_object(Bucket=self._bucket, Key=key)
        except IntakeValidationError:
            raise
        except Exception as error:
            raise IntakeValidationError("Artifact cleanup failed.", 503) from error


def create_artifact_store(settings):
    """Select private artifact storage from backend-only configuration."""

    if settings.artifact_backend == "s3":
        return S3ArtifactStore(
            settings.s3_endpoint_url,
            settings.s3_bucket,
            settings.s3_region,
            settings.s3_access_key_id,
            settings.s3_secret_access_key,
        )
    if settings.artifact_backend in {"", "filesystem"}:
        return PrivateArtifactStore(settings.artifacts_path)
    raise RuntimeError("Unsupported artifact storage backend.")


async def validate_intake(
    error_log: str, uploads: list[UploadFile]
) -> tuple[str, list[ValidatedArtifact]]:
    """Validate all inputs before any artifact is persisted."""

    validated_log = validate_error_log(error_log)
    if not uploads:
        raise IntakeValidationError("At least one source file is required.")
    if len(uploads) > MAX_FILES:
        raise IntakeValidationError(f"No more than {MAX_FILES} source files may be uploaded.")

    artifacts: list[ValidatedArtifact] = []
    total_bytes = len(validated_log.encode("utf-8"))
    for upload in uploads:
        artifact = await validate_upload(upload)
        total_bytes += len(artifact.content)
        if total_bytes > MAX_TOTAL_INPUT_BYTES:
            raise IntakeValidationError("The total intake size exceeds the 5 MiB limit.", 413)
        artifacts.append(artifact)

    return validated_log, artifacts
