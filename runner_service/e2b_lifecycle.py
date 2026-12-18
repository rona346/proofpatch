"""Fail-closed proof of one fixed pytest execution in an E2B sandbox.

This module deliberately has no inputs for uploaded artifacts, patches, or model
generated tests. It is a lifecycle proof and is not the ProofPatch production
verification backend.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

FIXED_FIXTURE = """def test_proofpatch_fixed_fixture():
    assert 2 + 2 == 4
"""
FIXED_COMMAND = "python -m pytest -q /tmp/proofpatch_fixed_fixture.py"
TRUSTED_TEMPLATE = "proofpatch-pytest"
MAX_OUTPUT_BYTES = 8_000


class LifecycleUnavailable(RuntimeError):
    """The sandbox lifecycle could not be established or cleaned up safely."""


class LifecycleTimeout(RuntimeError):
    """The fixed sandbox command exceeded its configured timeout."""


def destroy_sandbox(sandbox: Any) -> None:
    """Kill and independently confirm that the E2B sandbox is no longer running."""

    if sandbox.kill() is False:
        raise LifecycleUnavailable("E2B sandbox destruction was not confirmed.")
    is_running = getattr(sandbox, "is_running", None)
    if not callable(is_running) or is_running():
        raise LifecycleUnavailable("E2B sandbox destruction was not confirmed.")


@dataclass(frozen=True)
class E2BConfig:
    api_key: str
    template: str = TRUSTED_TEMPLATE
    sandbox_timeout: int = 30
    command_timeout: int = 10

    @classmethod
    def from_environment(cls) -> "E2BConfig":
        api_key = os.getenv("E2B_API_KEY", "")
        if not api_key:
            raise LifecycleUnavailable("E2B_API_KEY is not configured.")
        try:
            sandbox_timeout = int(os.getenv("PROOFPATCH_E2B_SANDBOX_TIMEOUT", "30"))
            command_timeout = int(os.getenv("PROOFPATCH_E2B_COMMAND_TIMEOUT", "10"))
        except ValueError as error:
            raise LifecycleUnavailable("E2B timeout configuration is invalid.") from error
        if sandbox_timeout < 1 or command_timeout < 1:
            raise LifecycleUnavailable("E2B lifecycle configuration is unsafe.")
        return cls(api_key, TRUSTED_TEMPLATE, sandbox_timeout, command_timeout)


@dataclass(frozen=True)
class LifecycleResult:
    outcome: str
    exit_code: int | None
    output: str
    runner_version: str
    started_at: str
    finished_at: str


def _bounded_output(stdout: Any, stderr: Any) -> str:
    combined = "\n".join(value for value in (stdout, stderr) if isinstance(value, str))
    return combined[:MAX_OUTPUT_BYTES]


def _create_sandbox(config: E2BConfig) -> Any:
    """Create a private, network-disabled sandbox using the pinned SDK API."""

    try:
        from e2b import Sandbox

        return Sandbox.create(
            template=config.template,
            timeout=config.sandbox_timeout,
            allow_internet_access=False,
            network={"allow_public_traffic": False},
        )
    except Exception as error:  # SDK errors must become a safe unavailable result.
        raise LifecycleUnavailable("E2B sandbox creation failed.") from error


def run_fixed_fixture(
    sandbox_factory: Callable[[E2BConfig], Any] | None = None,
    config: E2BConfig | None = None,
) -> LifecycleResult:
    """Run only the fixed fixture and destroy exactly one sandbox."""

    lifecycle_config = config or E2BConfig.from_environment()
    factory = sandbox_factory or _create_sandbox
    started_at = datetime.now(timezone.utc).isoformat()
    sandbox = factory(lifecycle_config)
    if sandbox is None:
        raise LifecycleUnavailable("E2B did not return a sandbox.")

    cleanup_error: Exception | None = None
    try:
        sandbox.files.write("/tmp/proofpatch_fixed_fixture.py", FIXED_FIXTURE)
        execution = sandbox.commands.run(FIXED_COMMAND, timeout=lifecycle_config.command_timeout)
        exit_code = getattr(execution, "exit_code", None)
        if not isinstance(exit_code, int):
            raise LifecycleUnavailable("E2B returned no execution exit status.")
        output = _bounded_output(getattr(execution, "stdout", ""), getattr(execution, "stderr", ""))
        outcome = "passed" if exit_code == 0 else "failed"
    except TimeoutError as error:
        raise LifecycleTimeout("The fixed E2B fixture timed out.") from error
    except LifecycleUnavailable:
        raise
    except Exception as error:
        raise LifecycleUnavailable("E2B fixture execution failed.") from error
    finally:
        try:
            destroy_sandbox(sandbox)
        except Exception as error:
            cleanup_error = error

    if cleanup_error is not None:
        raise LifecycleUnavailable("E2B sandbox destruction failed.") from cleanup_error
    finished_at = datetime.now(timezone.utc).isoformat()
    return LifecycleResult(outcome, exit_code, output, "e2b-2.68.0", started_at, finished_at)
