from __future__ import annotations

from dataclasses import dataclass

import pytest

from runner_service.e2b_lifecycle import (
    E2BConfig,
    FIXED_COMMAND,
    FIXED_FIXTURE,
    LifecycleTimeout,
    LifecycleUnavailable,
    run_fixed_fixture,
)


@dataclass
class FakeExecution:
    exit_code: int
    stdout: str = "passed"
    stderr: str = ""


class FakeSandbox:
    def __init__(self, execution: FakeExecution | Exception, cleanup: object = None) -> None:
        self.execution = execution
        self.cleanup = cleanup
        self.written: tuple[str, str] | None = None
        self.command: tuple[str, int] | None = None

        class Files:
            def __init__(self, owner: FakeSandbox) -> None:
                self.owner = owner

            def write(self, path: str, content: str) -> None:
                self.owner.written = (path, content)

        class Commands:
            def __init__(self, owner: FakeSandbox) -> None:
                self.owner = owner

            def run(self, command: str, timeout: int) -> FakeExecution:
                self.owner.command = (command, timeout)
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


def config() -> E2BConfig:
    return E2BConfig("test-key")


def test_fixed_fixture_executes_with_expected_isolation_inputs() -> None:
    sandbox = FakeSandbox(FakeExecution(0, "1 passed"))
    result = run_fixed_fixture(lambda _: sandbox, config())

    assert result.outcome == "passed"
    assert result.exit_code == 0
    assert sandbox.written == ("/tmp/proofpatch_fixed_fixture.py", FIXED_FIXTURE)
    assert sandbox.command == (FIXED_COMMAND, 10)


def test_nonzero_exit_is_not_pass() -> None:
    result = run_fixed_fixture(lambda _: FakeSandbox(FakeExecution(1, "failed")), config())

    assert result.outcome == "failed"
    assert result.exit_code == 1


def test_creation_failure_is_fail_closed() -> None:
    def factory(_: E2BConfig) -> FakeSandbox:
        raise LifecycleUnavailable("creation failed")

    with pytest.raises(LifecycleUnavailable):
        run_fixed_fixture(factory, config())


def test_timeout_is_fail_closed() -> None:
    with pytest.raises(LifecycleTimeout):
        run_fixed_fixture(lambda _: FakeSandbox(TimeoutError()), config())


def test_cleanup_failure_cannot_return_pass() -> None:
    sandbox = FakeSandbox(FakeExecution(0), cleanup=RuntimeError("cleanup failed"))

    with pytest.raises(LifecycleUnavailable):
        run_fixed_fixture(lambda _: sandbox, config())


def test_cleanup_false_cannot_return_pass() -> None:
    sandbox = FakeSandbox(FakeExecution(0), cleanup=False)

    with pytest.raises(LifecycleUnavailable):
        run_fixed_fixture(lambda _: sandbox, config())


def test_missing_exit_status_is_fail_closed() -> None:
    sandbox = FakeSandbox(object())

    with pytest.raises(LifecycleUnavailable):
        run_fixed_fixture(lambda _: sandbox, config())
