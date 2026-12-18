# ProofPatch E2B lifecycle proof

This standalone Python 3.11+ service is a P0 lifecycle proof only. It runs one
fixed, harmless pytest fixture in a new E2B sandbox. It does not accept or
execute uploaded artifacts, patches, or generated tests, and it is not wired
into the FastAPI verification route.

The P2 `patch_application` module is also review-only: it accepts one selected
UTF-8 artifact and a strictly validated unified diff, transfers both to a new
sandbox, and runs only a trusted patch helper against a disposable copy. It
does not run the generated regression test and its result is never a
verification pass.

The P3 regression_execution module adds an explicitly approved pytest proposal.
It repeats artifact and diff validation, applies the patch to a disposable copy,
writes one bounded test file, and invokes only the fixed pytest command. It
derives passed, failed, timeout, or inconclusive from the isolated command
result and always destroys the sandbox. It is not connected to the FastAPI
route or verification database.

## Configuration

Set `E2B_API_KEY` in the runner process environment. The key is read by the
E2B SDK and is never printed, returned, or copied into the sandbox. The fixed
trusted template is `proofpatch-pytest`. Optional settings are
`PROOFPATCH_E2B_SANDBOX_TIMEOUT` (default `30` seconds) and
`PROOFPATCH_E2B_COMMAND_TIMEOUT` (default `10` seconds).

The trusted template must contain Python and pytest. Network access is
explicitly disabled when the sandbox is created. The job always calls `kill()`
in a `finally` block; cleanup failure is fail-closed and cannot produce a pass.

## Tests and manual live check

Mocked tests do not contact E2B:

```text
python -m pytest runner_service/tests
```

After installing the pinned requirements in a Python 3.11+ environment and
configuring a test E2B project, a live check may be run manually:

```text
python -c "from runner_service.e2b_lifecycle import run_fixed_fixture; print(run_fixed_fixture().outcome)"
```

Do not run this command automatically in CI. It consumes a cloud sandbox and
must be performed only with a non-production E2B project.

## HTTP service

Required environment variables are RUNNER_SERVICE_TOKEN and E2B_API_KEY.
Optional limits are PROOFPATCH_E2B_SANDBOX_TIMEOUT and
PROOFPATCH_E2B_COMMAND_TIMEOUT. Start locally with:

    python -m uvicorn runner_service.http_service:app --host 127.0.0.1 --port 8787

The authenticated endpoint is POST /v1/verify; /health is unauthenticated and
/ready reports configuration readiness without exposing secrets. The service
accepts no host paths, commands, templates, or caller-provided verdicts.
