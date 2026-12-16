"""Bounded validation and private storage for investigation intake files."""

from __future__ import annotations

import hashlib
import json
import re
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
        if len(content) > MAX_FILE_BYTES or b"\x00" in content:
            raise IntakeValidationError("The requested artifact is not available.", 422)
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise IntakeValidationError("The requested artifact is not available.", 422) from error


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
