from __future__ import annotations

from dataclasses import dataclass

import pytest

from runner_service.e2b_lifecycle import E2BConfig, LifecycleTimeout, LifecycleUnavailable
from runner_service.patch_application import (
    ArtifactInput,
    PatchApplicationJob,
    PatchInputError,
    run_patch_application,
)


DIFF = """--- a/source.py
+++ b/source.py
@@ -1,2 +1,2 @@
 def value():
-    return 1
+    return 2
"""


@dataclass
class Execution:
    exit_code: int
    stdout: str = "PATCH_APPLIED"
    stderr: str = ""


class Sandbox:
    def __init__(self, execution: object, cleanup: object = None) -> None:
        self.execution = execution
        self.cleanup = cleanup
        self.writes: dict[str, str] = {}

        class Files:
            def __init__(self, owner: Sandbox) -> None:
                self.owner = owner

            def write(self, path: str, content: str) -> None:
                self.owner.writes[path] = content

        class Commands:
            def __init__(self, owner: Sandbox) -> None:
                self.owner = owner

            def run(self, _command: str, timeout: int) -> object:
                del timeout
                if isinstance(self.owner.execution, Exception):
                    raise self.owner.execution
                return self.owner.execution

        self.files = Files(self)
        self.commands = Commands(self)

    def kill(self) -> object:
        if isinstance(self.cleanup, Exception):
            raise self.cleanup
        return self.cleanup

    def is_running(self) -> bool:
        return False


def job(content: bytes = b"def value():\n    return 1\n") -> PatchApplicationJob:
    return PatchApplicationJob(ArtifactInput("source.py", content), DIFF)


def test_valid_transfer_applies_only_in_sandbox_copy() -> None:
    sandbox = Sandbox(Execution(0))
    result = run_patch_application(job(), lambda _: sandbox, E2BConfig("test-key"))

    assert result.outcome == "patch_applied"
    assert sandbox.writes["/tmp/proofpatch-patch/original"] == "def value():\n    return 1\n"
    assert sandbox.writes["/tmp/proofpatch-patch/working"] == "def value():\n    return 1\n"
    assert "pytest" not in " ".join(sandbox.writes)


@pytest.mark.parametrize("name", ["../source.py", "C:\\source.py", "folder/source.py", "source.exe"])
def test_invalid_filename_is_rejected(name: str) -> None:
    with pytest.raises(PatchInputError):
        run_patch_application(
            PatchApplicationJob(ArtifactInput(name, b"x"), DIFF),
            lambda _: Sandbox(Execution(0)),
            E2BConfig("test-key"),
        )


def test_oversized_artifact_is_rejected() -> None:
    with pytest.raises(PatchInputError):
        run_patch_application(job(b"x" * (1024 * 1024 + 1)), lambda _: Sandbox(Execution(0)), E2BConfig("test-key"))


def test_malformed_diff_and_source_mismatch_are_rejected() -> None:
    for diff in ("not a diff", DIFF.replace("return 1", "return 9")):
        with pytest.raises(PatchInputError):
            run_patch_application(
                PatchApplicationJob(ArtifactInput("source.py", b"def value():\n    return 1\n"), diff),
                lambda _: Sandbox(Execution(0)),
                E2BConfig("test-key"),
            )


def test_patch_timeout_fails_closed() -> None:
    with pytest.raises(LifecycleTimeout):
        run_patch_application(job(), lambda _: Sandbox(TimeoutError()), E2BConfig("test-key"))


def test_cleanup_failure_fails_closed() -> None:
    with pytest.raises(LifecycleUnavailable):
        run_patch_application(
            job(), lambda _: Sandbox(Execution(0), cleanup=RuntimeError("cleanup")), E2BConfig("test-key")
        )


def test_nonzero_patch_status_never_reports_pass() -> None:
    result = run_patch_application(job(), lambda _: Sandbox(Execution(1, "patch rejected")), E2BConfig("test-key"))
    assert result.outcome == "patch_failed"
