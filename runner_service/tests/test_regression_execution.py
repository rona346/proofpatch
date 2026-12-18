from __future__ import annotations

from dataclasses import dataclass
import hashlib

import pytest

from runner_service.e2b_lifecycle import E2BConfig, LifecycleUnavailable
from runner_service.patch_application import ArtifactInput, PatchInputError
from runner_service.regression_execution import (
    REGRESSION_TEST_COMMAND,
    RegressionExecutionJob,
    run_regression_test,
)

DIFF = """--- a/source.py
+++ b/source.py
@@ -1,2 +1,2 @@
 def value():
-    return 1
+    return 2
"""
TEST = """from source import value

def test_value_changed():
    assert value() == 2
"""


@dataclass
class Execution:
    exit_code: int | None
    stdout: str = "1 passed"
    stderr: str = ""


class Sandbox:
    def __init__(self, executions: list[object], cleanup: object = None) -> None:
        self.executions = executions
        self.cleanup = cleanup
        self.writes: dict[str, str] = {}
        self.command_calls: list[tuple[str, int]] = []

        class Files:
            def __init__(self, owner: Sandbox) -> None:
                self.owner = owner

            def write(self, path: str, content: str) -> None:
                self.owner.writes[path] = content

        class Commands:
            def __init__(self, owner: Sandbox) -> None:
                self.owner = owner

            def run(self, command: str, timeout: int) -> object:
                self.owner.command_calls.append((command, timeout))
                execution = self.owner.executions.pop(0)
                if isinstance(execution, Exception):
                    raise execution
                return execution

        self.files = Files(self)
        self.commands = Commands(self)

    def kill(self) -> object:
        if isinstance(self.cleanup, Exception):
            raise self.cleanup
        return self.cleanup

    def is_running(self) -> bool:
        return False


def job(test_code: str = TEST) -> RegressionExecutionJob:
    return RegressionExecutionJob(
        ArtifactInput("source.py", b"def value():\n    return 1\n"), DIFF, test_code
    )


def test_pass_requires_actual_pytest_exit_zero() -> None:
    sandbox = Sandbox([Execution(0), Execution(0), Execution(0)])
    result = run_regression_test(job(), E2BConfig("test-key"), lambda _: sandbox)

    assert result.outcome == "passed"
    assert result.exit_code == 0
    assert result.patch_sha256 == hashlib.sha256(DIFF.encode()).hexdigest()
    assert result.test_sha256 == hashlib.sha256(TEST.encode()).hexdigest()
    assert sandbox.command_calls[-1][0] == REGRESSION_TEST_COMMAND
    assert "/tmp/proofpatch-regression/original/source.py" in sandbox.writes


def test_pytest_failure_is_distinct() -> None:
    result = run_regression_test(
        job(), E2BConfig("test-key"), lambda _: Sandbox([Execution(0), Execution(0), Execution(1, "failed")])
    )
    assert result.outcome == "failed"
    assert result.exit_code == 1


def test_timeout_is_distinct() -> None:
    result = run_regression_test(
        job(), E2BConfig("test-key"), lambda _: Sandbox([Execution(0), Execution(0), TimeoutError()])
    )
    assert result.outcome == "timeout"


def test_missing_exit_status_is_inconclusive() -> None:
    result = run_regression_test(
        job(), E2BConfig("test-key"), lambda _: Sandbox([Execution(0), Execution(0), Execution(None)])
    )
    assert result.outcome == "inconclusive"


def test_unsafe_test_code_is_rejected_before_sandbox_creation() -> None:
    with pytest.raises(PatchInputError):
        run_regression_test(
            job("import subprocess\ndef test_bad():\n    subprocess.run('x')"),
            E2BConfig("test-key"),
            lambda _: pytest.fail("sandbox created"),
        )


def test_cleanup_failure_cannot_return_pass() -> None:
    with pytest.raises(LifecycleUnavailable):
        run_regression_test(
            job(),
            E2BConfig("test-key"),
            lambda _: Sandbox([Execution(0), Execution(0), Execution(0)], RuntimeError("cleanup")),
        )
