# ProofPatch Architecture

## Design principles

- One deployable frontend and one modular FastAPI backend; no microservices.
- SQLite is the source of truth for metadata and investigation state.
- Uploaded files are untrusted data, never application code.
- The verification runner is the only component permitted to execute a submitted artifact, and it does so in an isolated ephemeral workspace.
- Verification is a narrow, test-backed assertion, never a general guarantee.

## System overview

```text
React + TypeScript + Vite + Tailwind
              |
              | HTTPS/JSON
              v
FastAPI API ----------------------------------- SQLite
  |  investigation service                         |
  |  evidence extractor                            | investigations, artifacts,
  |  AI analysis service ---- OpenRouter API       | findings, proposals, test runs
  |  safe artifact store                            |
  |  verification orchestrator
  v
Isolated runner (ephemeral directory/container)
  patch application -> generated test -> pytest
  no network, resource/time/output limits
```

## Frontend

The React single-page app calls only the FastAPI API. It owns form validation, upload progress, readable status rendering, and patch/test previews. It does not call OpenRouter and does not execute or parse uploaded code.

Key UI rules:

- Evidence, hypotheses, proposals, and test results use separate components and labels.
- “Verified fix” is rendered only from a backend `verified` status, never inferred client-side.
- Source and patch previews are escaped text, not rendered HTML.

## Backend modules

The FastAPI application starts as a single package with clear module boundaries:

| Module | Responsibility |
| --- | --- |
| `api` | Request validation, response schemas, error handling, routes. |
| `investigations` | Lifecycle/state transitions and orchestration. |
| `artifacts` | Validate, store, retrieve, and line-index uploaded text artifacts. |
| `evidence` | Deterministically extract traceback frames, referenced files, and bounded source snippets. |
| `ai` | Build minimized prompts, call OpenRouter, validate structured analysis output. |
| `proposals` | Store patch/test candidates and review metadata. |
| `verification` | Create isolated jobs, apply patch, invoke runner, normalize outcomes. |
| `db` | SQLite connection, schema migrations, repositories. |
| `settings` | Server-side environment configuration, including `OPENROUTER_API_KEY`. |

Keeping these modules in one backend package makes MVP delivery fast without entangling policy, execution, and presentation code.

## Data model

SQLite records metadata and structured results; raw artifacts live in an application-controlled storage directory outside static/public paths.

| Entity | Essential fields |
| --- | --- |
| `investigation` | id, created_at, status, error_log, language, final_verdict |
| `artifact` | id, investigation_id, original_name, normalized_path, media_type, content_hash, stored_path, size_bytes |
| `evidence_item` | id, investigation_id, kind, artifact_id nullable, start_line, end_line, excerpt, provenance |
| `finding` | id, investigation_id, kind (`hypothesis` or `fact`), claim, confidence nullable, evidence_ids |
| `proposal` | id, investigation_id, unified_diff, regression_test, rationale, status |
| `test_run` | id, proposal_id, started_at, finished_at, outcome, exit_code, duration_ms, stdout_excerpt, stderr_excerpt, runner_version |

`final_verdict` is derived by the service from the latest selected proposal and test run; it is not editable by the client.

## API surface (MVP)

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/investigations` | Create investigation with log and validated artifact upload. |
| `GET` | `/api/investigations` | List investigation summaries. |
| `GET` | `/api/investigations/{id}` | Fetch evidence, analysis, proposal, and runs. |
| `POST` | `/api/investigations/{id}/analyze` | Extract evidence and obtain validated AI hypotheses/proposal. |
| `POST` | `/api/proposals/{id}/verify` | Run selected patch and generated test in the isolated runner. |

The API returns explicit states such as `draft`, `analyzing`, `ready_for_review`, `verifying`, `verified`, `not_verified`, and `inconclusive`.

## AI integration

The backend passes a tightly bounded prompt containing the error log, deterministic evidence, and selected source excerpts. It requests strict JSON with hypotheses, evidence references, a unified diff, a Pytest test file, and caveats. The response is schema-validated.

AI safeguards:

- API key is read only from backend environment/configuration and never logged.
- Prompt size and excerpts are capped.
- Model output is data, never executable instructions.
- References must resolve to existing evidence IDs; otherwise the claim is discarded or shown as unsupported.
- A model response cannot mark a fix verified.

## Verification execution boundary

For the MVP, provide one local runner adapter designed to be replaceable by a container runner later. The adapter must:

1. Copy validated text artifacts into a newly created job directory.
2. Reject traversal paths, symlinks, binaries, oversized inputs, and unsupported file types.
3. Apply only a validated unified diff whose changed paths are within that job directory.
4. Write the generated test under a dedicated test path in the job directory.
5. Invoke a fixed Pytest command against that generated test only.
6. Enforce wall-clock timeout, output cap, no inherited secrets, restricted working directory, no network, and CPU/memory/process limits where supported by the host.
7. Delete the job directory after collecting bounded result data.

Production-grade isolation needs a container/VM sandbox. During the 12-day MVP, if the local environment cannot enforce the stated restrictions, verification must be disabled and reported as unavailable rather than falling back to host execution.

## Trust/status model

| Display label | Source of truth | Meaning |
| --- | --- | --- |
| Observed evidence | Extractor + uploaded input | Directly observed submitted data. |
| AI hypothesis | Validated OpenRouter response | A suggested explanation, not fact. |
| Proposed change | Validated AI response + user review | A candidate patch, not yet proven. |
| Test passed | Runner record | The generated test passed in one isolated run. |
| Verified fix | Derived service state | Patch applied and its regression test passed. |
| Not verified | Derived service state | Patch/test did not complete successfully. |

## Deployment shape

For local MVP development: Vite development server, FastAPI process, SQLite file, private artifact directory, and a pre-provisioned runner image/environment. Environment variables configure backend origin, storage location, runner configuration, and the OpenRouter key. No secrets belong in source control or frontend build variables.
