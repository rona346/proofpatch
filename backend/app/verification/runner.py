"""Security boundary for verification execution.

This module intentionally has no host execution fallback. The default runner is unavailable
unless a separately reviewed isolation backend is detected and injected.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

MAX_WALL_SECONDS = 30
MAX_OUTPUT_BYTES = 32_000
MAX_MEMORY_BYTES = 256 * 1024 * 1024
MAX_PROCESSES = 16
MAX_DISK_BYTES = 64 * 1024 * 1024


class RunnerUnavailable(Exception):
    """Isolation could not be established; execution must not proceed."""


class UnsafeRunnerInput(Exception):
    """A verification request failed boundary validation."""


@dataclass(frozen=True)
class VerificationRequest:
    investigation_id: str
    patch_proposal_id: int
    test_proposal_id: int
    artifact_names: tuple[str, ...]
    unified_diff: str
    test_code: str
    artifact_contents: tuple[tuple[str, bytes], ...] = ()


@dataclass(frozen=True)
class VerificationResult:
    status: str
    outcome: str
    exit_code: int | None
    output_summary: str
    runner_version: str
    started_at: str
    finished_at: str
    patch_sha256: str | None = None
    test_sha256: str | None = None


def verification_hashes(request: VerificationRequest) -> tuple[str, str]:
    """Hash the exact UTF-8 strings that are sent to the isolated runner."""

    return (
        hashlib.sha256(request.unified_diff.encode("utf-8")).hexdigest(),
        hashlib.sha256(request.test_code.encode("utf-8")).hexdigest(),
    )


def validate_result(result: VerificationResult) -> None:
    """Reject impossible verdict combinations before persistence or display."""

    allowed = {
        "passed": ("verified",),
        "failed": ("not_verified",),
        "timeout": ("not_verified",),
        "runner_unavailable": ("not_verified", "inconclusive"),
        "patch_failed": ("not_verified",),
    }
    if result.outcome not in allowed or result.status not in allowed[result.outcome]:
        raise UnsafeRunnerInput("The runner returned an invalid verification status.")
    if result.outcome == "passed" and result.exit_code != 0:
        raise UnsafeRunnerInput("A passed verification requires exit code zero.")
    if len(result.output_summary) > 1_000 or len(result.runner_version) > 120:
        raise UnsafeRunnerInput("The runner returned an oversized summary.")


def validate_request(request: VerificationRequest) -> None:
    """Validate data before any future runner receives it."""

    if (
        not request.investigation_id
        or request.patch_proposal_id < 1
        or request.test_proposal_id < 1
    ):
        raise UnsafeRunnerInput("Invalid verification identifiers.")
    if not request.artifact_names or any(
        not name or Path(name).name != name or name in {".", ".."}
        for name in request.artifact_names
    ):
        raise UnsafeRunnerInput("Artifact names must be simple relative names.")
    if len(request.unified_diff) > 12_000 or len(request.test_code) > 8_000:
        raise UnsafeRunnerInput("Verification inputs exceed the configured limits.")
    if "\x00" in request.unified_diff or "\x00" in request.test_code:
        raise UnsafeRunnerInput("Verification inputs contain invalid characters.")
    if request.artifact_contents:
        if len(request.artifact_contents) != len(request.artifact_names):
            raise UnsafeRunnerInput("Artifact metadata and content do not match.")
        content_names = {name for name, _ in request.artifact_contents}
        if content_names != set(request.artifact_names):
            raise UnsafeRunnerInput("Artifact metadata and content do not match.")
        if any(
            not content or len(content) > 1 * 1024 * 1024
            for _, content in request.artifact_contents
        ):
            raise UnsafeRunnerInput("Artifact content exceeds the configured limit.")
        if any(b"\x00" in content for _, content in request.artifact_contents):
            raise UnsafeRunnerInput("Artifact content is not valid text.")


class IsolationBackend:
    """Interface for a reviewed isolated implementation; no default host implementation exists."""

    version = "unknown"

    def run(self, request: VerificationRequest) -> VerificationResult:
        raise NotImplementedError


class UnavailableRunner(IsolationBackend):
    version = "unavailable"

    def run(self, request: VerificationRequest) -> VerificationResult:
        del request
        raise RunnerUnavailable("No verified isolated runner is available on this server.")


class DockerCapabilityProbe:
    """Conservative capability probe; it never starts a container or runs user content."""

    def detect(self) -> bool:
        executable = shutil.which("docker")
        if executable is None:
            return False
        try:
            completed = subprocess.run(
                [executable, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                env={},
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return completed.returncode == 0 and bool(completed.stdout.strip())


class SecureVerificationRunner:
    """Facade that fails closed unless an explicitly supplied isolation backend exists."""

    def __init__(self, backend: IsolationBackend | None = None) -> None:
        self.backend = backend or UnavailableRunner()

    def run(self, request: VerificationRequest) -> VerificationResult:
        validate_request(request)
        result = self.backend.run(request)
        validate_result(result)
        expected_patch_hash, expected_test_hash = verification_hashes(request)
        if result.outcome != "runner_unavailable" and (
            result.patch_sha256 != expected_patch_hash
            or result.test_sha256 != expected_test_hash
        ):
            raise RunnerUnavailable("The runner returned mismatched provenance.")
        return result


class EphemeralWorkspace:
    """Temporary workspace primitive; it is not an execution permission or runner."""

    def __init__(self) -> None:
        self._temporary: tempfile.TemporaryDirectory[str] | None = None
        self.path: Path | None = None

    def __enter__(self) -> Path:
        self._temporary = tempfile.TemporaryDirectory(prefix="proofpatch-run-")
        self.path = Path(self._temporary.name)
        return self.path

    def __exit__(self, *_: object) -> None:
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
            self.path = None


def unavailable_result(message: str) -> VerificationResult:
    now = datetime.now(timezone.utc).isoformat()
    return VerificationResult(
        status="not_verified",
        outcome="runner_unavailable",
        exit_code=None,
        output_summary=message[:1_000],
        runner_version="unavailable",
        started_at=now,
        finished_at=now,
    )
