"""Fail-closed execution of an approved regression test in E2B."""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import Any, Callable

from .e2b_lifecycle import E2BConfig, LifecycleUnavailable, _create_sandbox, destroy_sandbox
from .patch_application import (
    ArtifactInput,
    MAX_OUTPUT_BYTES,
    PatchApplicationJob,
    PatchInputError,
    validate_job,
)

MAX_TEST_BYTES = 8_000
MAX_TEST_LINES = 200
REGRESSION_TEST_PATH = "/tmp/proofpatch-regression/regression_test.py"
REGRESSION_TEST_COMMAND = f"python -m pytest -q {REGRESSION_TEST_PATH}"
_FORBIDDEN_CALLS = {"open", "eval", "exec", "compile", "__import__", "system", "popen"}
_ALLOWED_IMPORTS = {"pytest"}
TRUSTED_REGRESSION_PREPARE = "mkdir -p /tmp/proofpatch-regression/original"
TRUSTED_REGRESSION_PATCH_COMMAND = "python /tmp/proofpatch-regression/apply_patch.py"
TRUSTED_REGRESSION_HELPER = r'''from pathlib import Path
import re

root = Path("/tmp/proofpatch-regression")
name = (root / "artifact.name").read_text(encoding="utf-8")
if not name or Path(name).name != name:
    raise SystemExit("patch rejected")
original = (root / "original" / name).read_text(encoding="utf-8").splitlines()
diff_lines = (root / "proposal.diff").read_text(encoding="utf-8").splitlines()
if len(diff_lines) < 4 or diff_lines[0] != f"--- a/{name}" or diff_lines[1] != f"+++ b/{name}":
    raise SystemExit("patch rejected")
index = 2
result = []
source_index = 0
while index < len(diff_lines):
    match = re.match(
        r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$", diff_lines[index]
    )
    if not match:
        raise SystemExit("patch rejected")
    old_start = int(match.group(1))
    old_count = int(match.group(2) or "1")
    new_count = int(match.group(4) or "1")
    hunk_start = old_start - 1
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
        or original[hunk_start:hunk_start + old_count] != old_lines
    ):
        raise SystemExit("patch rejected")
    result.extend(original[source_index:hunk_start])
    result.extend(replacement)
    source_index = hunk_start + old_count
result.extend(original[source_index:])
(root / name).write_text("\n".join(result) + "\n", encoding="utf-8", newline="\n")
print("PATCH_APPLIED")
'''
_FORBIDDEN_TEXT = re.compile(
    r"(?i)(subprocess|os\.system|os\.popen|socket|requests|urllib|shutil|"
    r"eval\s*\(|exec\s*\(|__import__|importlib|pytest\.main|pip\s+install|\.\./|/etc/)"
)

@dataclass(frozen=True)
class RegressionExecutionJob:
    artifact: ArtifactInput
    unified_diff: str
    test_code: str
    metadata: tuple[tuple[str, str], ...] = ()

@dataclass(frozen=True)
class RegressionExecutionResult:
    outcome: str
    exit_code: int | None
    output_summary: str
    runner_version: str
    cleanup_confirmed: bool = False
    patch_sha256: str | None = None
    test_sha256: str | None = None


def _validate_test_code(test_code: str, artifact_name: str) -> None:
    if not test_code:
        raise PatchInputError("Regression test code is unsafe or oversized.")
    if len(test_code.encode("utf-8")) > MAX_TEST_BYTES:
        raise PatchInputError("Regression test code is unsafe or oversized.")
    if len(test_code.splitlines()) > MAX_TEST_LINES:
        raise PatchInputError("Regression test code is unsafe or oversized.")
    if chr(0) in test_code or chr(96) * 3 in test_code or _FORBIDDEN_TEXT.search(test_code):
        raise PatchInputError("Regression test code is unsafe or oversized.")
    try:
        tree = ast.parse(test_code)
    except SyntaxError as error:
        raise PatchInputError("Regression test code is not valid Python.") from error
    module_name = PurePath(artifact_name).stem
    if not any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
        for node in tree.body
    ):
        raise PatchInputError("Regression test must define a pytest test function.")
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef)):
            raise PatchInputError("Regression test may not run top-level setup code.")
    allowed_imports = _ALLOWED_IMPORTS | {module_name}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            alias.name.split(".")[0] not in allowed_imports for alias in node.names
        ):
            raise PatchInputError("Regression test imports an unapproved module.")
        if isinstance(node, ast.ImportFrom) and (
            node.module is None or node.module.split(".")[0] not in allowed_imports
        ):
            raise PatchInputError("Regression test imports an unapproved module.")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                raise PatchInputError("Regression test contains a forbidden call.")
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_CALLS:
                raise PatchInputError("Regression test contains a forbidden call.")


def validate_execution_job(job: RegressionExecutionJob) -> None:
    if not job.artifact.name.lower().endswith(".py"):
        raise PatchInputError("Regression execution requires a Python artifact.")
    validate_job(PatchApplicationJob(job.artifact, job.unified_diff, job.metadata))
    _validate_test_code(job.test_code, job.artifact.name)


def _bounded_output(execution: Any) -> str:
    values = [getattr(execution, "stdout", ""), getattr(execution, "stderr", "")]
    return "\n".join(value for value in values if isinstance(value, str))[:MAX_OUTPUT_BYTES]


def run_regression_test(
    job: RegressionExecutionJob,
    config: E2BConfig,
    sandbox_factory: Callable[[E2BConfig], Any] | None = None,
) -> RegressionExecutionResult:
    """Run one approved test in one fresh sandbox and always destroy it."""

    validate_execution_job(job)
    sandbox = (sandbox_factory or _create_sandbox)(config)
    if sandbox is None:
        raise LifecycleUnavailable("E2B did not return a sandbox.")
    result: RegressionExecutionResult | None = None
    cleanup_error: Exception | None = None
    source_text = job.artifact.content.decode("utf-8")
    try:
        prepared = sandbox.commands.run(TRUSTED_REGRESSION_PREPARE, timeout=5)
        if getattr(prepared, "exit_code", None) != 0:
            result = RegressionExecutionResult(
                "inconclusive", None, "workspace unavailable", "e2b-2.68.0"
            )
        else:
            sandbox.files.write("/tmp/proofpatch-regression/artifact.name", job.artifact.name)
            sandbox.files.write(
                f"/tmp/proofpatch-regression/original/{job.artifact.name}", source_text
            )
            sandbox.files.write(f"/tmp/proofpatch-regression/{job.artifact.name}", source_text)
            sandbox.files.write("/tmp/proofpatch-regression/proposal.diff", job.unified_diff)
            sandbox.files.write(
                "/tmp/proofpatch-regression/apply_patch.py", TRUSTED_REGRESSION_HELPER
            )
            sandbox.files.write(REGRESSION_TEST_PATH, job.test_code)
            try:
                patch_result = sandbox.commands.run(
                    TRUSTED_REGRESSION_PATCH_COMMAND, timeout=config.command_timeout
                )
                patch_exit = getattr(patch_result, "exit_code", None)
                if not isinstance(patch_exit, int) or patch_exit != 0:
                    result = RegressionExecutionResult(
                        "inconclusive",
                        patch_exit if isinstance(patch_exit, int) else None,
                        _bounded_output(patch_result),
                        "e2b-2.68.0",
                    )
                else:
                    test_result = sandbox.commands.run(
                        REGRESSION_TEST_COMMAND, timeout=config.command_timeout
                    )
                    test_exit = getattr(test_result, "exit_code", None)
                    if not isinstance(test_exit, int):
                        result = RegressionExecutionResult(
                            "inconclusive", None, "missing pytest exit status", "e2b-2.68.0"
                        )
                    else:
                        result = RegressionExecutionResult(
                            "passed" if test_exit == 0 else "failed",
                            test_exit,
                            _bounded_output(test_result),
                            "e2b-2.68.0",
                        )
            except TimeoutError:
                result = RegressionExecutionResult(
                    "timeout", None, "execution timed out", "e2b-2.68.0"
                )
    finally:
        try:
            destroy_sandbox(sandbox)
        except Exception as error:
            cleanup_error = error
    if cleanup_error is not None:
        raise LifecycleUnavailable("E2B sandbox destruction failed.") from cleanup_error
    if result is None:
        raise LifecycleUnavailable("Regression execution produced no result.")
    return replace(
        result,
        cleanup_confirmed=True,
        patch_sha256=hashlib.sha256(job.unified_diff.encode("utf-8")).hexdigest(),
        test_sha256=hashlib.sha256(job.test_code.encode("utf-8")).hexdigest(),
    )
