"""Fail-closed transfer and disposable patch application proof.

Only validated artifact bytes and a validated unified diff enter the sandbox.
The trusted helper applies the diff to a disposable copy; it never imports or
executes the artifact and never runs a generated regression test.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from .e2b_lifecycle import E2BConfig, LifecycleTimeout, LifecycleUnavailable, destroy_sandbox

MAX_ARTIFACT_BYTES = 1 * 1024 * 1024
MAX_DIFF_BYTES = 12_000
MAX_OUTPUT_BYTES = 8_000
MAX_METADATA_ITEMS = 8
MAX_METADATA_VALUE = 200
MAX_HUNKS = 12
MAX_CHANGED_LINES = 200
_ALLOWED_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".txt"}
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")

TRUSTED_PATCH_COMMAND = "python /tmp/proofpatch-patch/apply_patch.py"
TRUSTED_PATCH_HELPER = r'''from pathlib import Path

source_path = Path("/tmp/proofpatch-patch/original")
working_path = Path("/tmp/proofpatch-patch/working")
diff_path = Path("/tmp/proofpatch-patch/proposal.diff")
target = source_path.read_text(encoding="utf-8").splitlines()
diff_lines = diff_path.read_text(encoding="utf-8").splitlines()
if len(diff_lines) < 4 or not diff_lines[0].startswith("--- a/") or not diff_lines[1].startswith("+++ b/"):
    raise SystemExit("patch rejected")
index = 2
result = []
source_index = 0
while index < len(diff_lines):
    header = diff_lines[index]
    if not header.startswith("@@ "):
        raise SystemExit("patch rejected")
    match = __import__("re").match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", header)
    if not match:
        raise SystemExit("patch rejected")
    old_start = int(match.group(1))
    old_count = int(match.group(2) or "1")
    new_count = int(match.group(4) or "1")
    hunk_source_index = old_start - 1
    index += 1
    old_lines = []
    replacement = []
    new_line_count = 0
    while index < len(diff_lines) and not diff_lines[index].startswith("@@ "):
        line = diff_lines[index]
        if not line or line[0] not in {" ", "+", "-"}:
            raise SystemExit("patch rejected")
        if line[0] in {" ", "-"}:
            old_lines.append(line[1:])
        if line[0] in {" ", "+"}:
            replacement.append(line[1:])
            new_line_count += 1
        index += 1
    if (
        len(old_lines) != old_count
        or new_line_count != new_count
        or target[hunk_source_index:hunk_source_index + old_count] != old_lines
    ):
        raise SystemExit("patch rejected")
    result.extend(target[source_index:hunk_source_index])
    result.extend(replacement)
    source_index = hunk_source_index + old_count
result.extend(target[source_index:])
working_path.write_text("\n".join(result) + "\n", encoding="utf-8", newline="\n")
print("PATCH_APPLIED")
'''


class PatchInputError(ValueError):
    """A patch job failed strict input validation."""


@dataclass(frozen=True)
class ArtifactInput:
    name: str
    content: bytes


@dataclass(frozen=True)
class PatchApplicationJob:
    artifact: ArtifactInput
    unified_diff: str
    metadata: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class PatchApplicationResult:
    outcome: str
    output_summary: str
    runner_version: str


def _validate_name(name: str) -> None:
    from pathlib import Path, PureWindowsPath

    if (
        not name
        or Path(name).name != name
        or PureWindowsPath(name).name != name
        or name in {".", ".."}
        or any(ord(character) < 32 for character in name)
    ):
        raise PatchInputError("Artifact names must be simple relative names.")
    if Path(name).suffix.lower() not in _ALLOWED_EXTENSIONS:
        raise PatchInputError("Artifact extension is not allowed.")


def _validate_diff(diff: str, artifact_name: str, source_text: str) -> None:
    if not diff or len(diff.encode("utf-8")) > MAX_DIFF_BYTES or "\x00" in diff:
        raise PatchInputError("Patch diff is invalid or oversized.")
    lines = diff.splitlines()
    if len(lines) < 4 or lines[0] != f"--- a/{artifact_name}" or lines[1] != f"+++ b/{artifact_name}":
        raise PatchInputError("Patch diff headers are invalid.")
    source_lines = source_text.splitlines()
    index = 2
    hunk_count = 0
    changed = 0
    while index < len(lines):
        match = _HUNK.match(lines[index])
        if not match:
            raise PatchInputError("Patch hunk header is invalid.")
        if hunk_count >= MAX_HUNKS:
            raise PatchInputError("Patch contains too many hunks.")
        old_start = int(match.group(1))
        old_count = int(match.group(2) or "1")
        new_start = int(match.group(3))
        new_count = int(match.group(4) or "1")
        if old_start < 1 or new_start < 1 or old_count < 0 or new_count < 0:
            raise PatchInputError("Patch hunk range is invalid.")
        if old_count and old_start + old_count - 1 > len(source_lines):
            raise PatchInputError("Patch hunk is outside the artifact.")
        old_lines: list[str] = []
        new_line_count = 0
        index += 1
        while index < len(lines) and not lines[index].startswith("@@ "):
            line = lines[index]
            if not line or line[0] not in {" ", "+", "-"}:
                raise PatchInputError("Patch hunk body is invalid.")
            if line[0] in {" ", "-"}:
                old_lines.append(line[1:])
            if line[0] in {" ", "+"}:
                new_line_count += 1
            if line[0] in {"+", "-"}:
                changed += 1
            index += 1
        if len(old_lines) != old_count or new_line_count != new_count:
            raise PatchInputError("Patch hunk line counts are invalid.")
        if source_lines[old_start - 1 : old_start - 1 + old_count] != old_lines:
            raise PatchInputError("Patch does not match the selected artifact.")
        hunk_count += 1
    if hunk_count == 0 or changed == 0 or changed > MAX_CHANGED_LINES:
        raise PatchInputError("Patch must contain bounded changes.")


def validate_job(job: PatchApplicationJob) -> None:
    _validate_name(job.artifact.name)
    if not job.artifact.content or len(job.artifact.content) > MAX_ARTIFACT_BYTES:
        raise PatchInputError("Artifact is empty or oversized.")
    if b"\x00" in job.artifact.content:
        raise PatchInputError("Artifact is not text.")
    try:
        source_text = job.artifact.content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PatchInputError("Artifact must be UTF-8 text.") from error
    if len(job.metadata) > MAX_METADATA_ITEMS:
        raise PatchInputError("Patch metadata is oversized.")
    for key, value in job.metadata:
        if not key or len(key) > 80 or not key.replace("_", "").isalnum():
            raise PatchInputError("Patch metadata key is invalid.")
        if len(value) > MAX_METADATA_VALUE or "\x00" in value:
            raise PatchInputError("Patch metadata value is invalid.")
    _validate_diff(job.unified_diff, job.artifact.name, source_text)


def _bounded_output(value: Any) -> str:
    return value[:MAX_OUTPUT_BYTES] if isinstance(value, str) else ""


def run_patch_application(
    job: PatchApplicationJob,
    sandbox_factory: Callable[[E2BConfig], Any],
    config: E2BConfig,
) -> PatchApplicationResult:
    """Transfer one artifact and apply one patch in a disposable sandbox only."""

    validate_job(job)
    sandbox = sandbox_factory(config)
    if sandbox is None:
        raise LifecycleUnavailable("E2B did not return a sandbox.")
    cleanup_error: Exception | None = None
    result: PatchApplicationResult | None = None
    try:
        sandbox.files.write("/tmp/proofpatch-patch/original", job.artifact.content.decode("utf-8"))
        sandbox.files.write("/tmp/proofpatch-patch/working", job.artifact.content.decode("utf-8"))
        sandbox.files.write("/tmp/proofpatch-patch/proposal.diff", job.unified_diff)
        sandbox.files.write("/tmp/proofpatch-patch/apply_patch.py", TRUSTED_PATCH_HELPER)
        execution = sandbox.commands.run(TRUSTED_PATCH_COMMAND, timeout=config.command_timeout)
        exit_code = getattr(execution, "exit_code", None)
        output = _bounded_output(
            "\n".join(
                value
                for value in (getattr(execution, "stdout", ""), getattr(execution, "stderr", ""))
                if isinstance(value, str)
            )
        )
        if not isinstance(exit_code, int):
            raise LifecycleUnavailable("E2B returned no patch exit status.")
        result = PatchApplicationResult(
            "patch_applied" if exit_code == 0 else "patch_failed",
            output,
            "e2b-2.68.0",
        )
    except TimeoutError as error:
        raise LifecycleTimeout("E2B patch application timed out.") from error
    finally:
        try:
            destroy_sandbox(sandbox)
        except Exception as error:
            cleanup_error = error
    if cleanup_error is not None:
        raise LifecycleUnavailable("E2B sandbox destruction failed.") from cleanup_error
    if result is None:
        raise LifecycleUnavailable("E2B patch application produced no result.")
    return result
