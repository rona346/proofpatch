# Internal Neon + B2 storage smoke test

`storage_smoke_test.py` is an operator-run script, not a FastAPI route. It requires
the backend-only Neon and S3 settings, creates one UUID-scoped fixture investigation,
verifies the exact artifact bytes and SHA-256 through `S3ArtifactStore`, then removes
only the returned artifact IDs and the investigation whose timestamp/status/file count
still match the values created by that run. Cleanup refuses to proceed when ownership
cannot be established and reports cleanup failures explicitly.

The script must not be run against a production target until the operator has confirmed
the target and backup. It performs no OpenRouter or E2B calls.

## Production security blocker

The current investigation API routes are unauthenticated, including intake and
investigation detail. The internal harness does not add authentication and must not be
exposed through the API. Authentication and authorization remain required before
production exposure.
