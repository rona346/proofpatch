# ProofPatch — Codex Evidence Pack

**Project:** ProofPatch — Find the Cause. Prove the Fix.
**Repository:** [rona346/proofpatch](https://github.com/rona346/proofpatch)
**Live frontend:** [proofpatch-alpha.vercel.app](https://proofpatch-alpha.vercel.app)
**Backend:** [proofpatch-rgi1.onrender.com](https://proofpatch-rgi1.onrender.com)

## Evidence standard

This pack separates evidence observed in the repository from claims reported by the project owner. Repository claims cite source files, tests, configuration, or Git history. Deployment and browser results are explicitly marked **user-reported** because they were not re-executed while preparing this document. No secrets, credentials, private URLs, tokens, or database contents are included.

Complete Codex telemetry is not present in the repository. Model names, prompts, token counts, effort settings, usage statistics, and individual conversation timestamps cannot be independently verified and are not asserted here.

## Executive summary

ProofPatch is an evidence-first debugging workflow. It accepts a bounded error log and allow-listed text artifacts, extracts deterministic observed evidence, requests evidence-linked AI hypotheses through a backend-only OpenRouter integration, generates reviewable patch and regression-test proposals, and records verification outcomes only through an isolated runner boundary.

The repository contains a React/Vite frontend, a modular FastAPI backend, SQLite and PostgreSQL persistence paths, private filesystem/S3-compatible artifact stores, an OpenRouter client, and a separate E2B runner service. Authentication is single-owner email plus Argon2id password with database-backed opaque sessions, CSRF protection, rate limiting, and owner-scoped investigation access.

The code and local automated validation support a strong MVP submission candidate. The remaining release evidence is deployment-specific: a complete production journey, Neon/B2 application round-trip, OpenRouter call, and E2B verification should be documented from controlled runs rather than inferred from configuration.

## Architecture and technology evidence

### Frontend

- React and React Router are used in `frontend/src/` (`App.tsx`, `AuthProvider.tsx`, and the page components).
- TypeScript and Vite are configured by `frontend/package.json` and `frontend/vite.config.ts`.
- Tailwind CSS is integrated through `@tailwindcss/vite`; semantic theme tokens and responsive styles are in `frontend/src/styles.css`.
- `frontend/vercel.json` rewrites `/api/:path*` to the Render backend before the SPA fallback to `/index.html`.
- The frontend API client uses relative `/api` paths in production and includes browser credentials in `frontend/src/lib/auth.ts`.

### Backend

- FastAPI application entry point: `backend/app/main.py`.
- Routes: `backend/app/api/routes/auth.py`, `health.py`, and `investigations.py`.
- Configuration is server-side in `backend/app/settings.py`; dotenv loading targets the repository root `.env` outside pytest.
- SQLite schema initialization and migrations are in `backend/app/db/sqlite.py`.
- PostgreSQL initialization is in `backend/app/db/postgres.py`; repository operations are in `backend/app/investigations/repository.py`.
- Python dependencies include FastAPI, `psycopg`, `boto3`, `python-dotenv`, `argon2-cffi`, and multipart handling in `backend/requirements.txt`.

### AI, artifacts, and runner

- Deterministic extraction: `backend/app/evidence/extractor.py`.
- OpenRouter client and structured analysis: `backend/app/ai/openrouter.py`, `schemas.py`, and `service.py`.
- Private artifact validation/storage: `backend/app/artifacts/intake.py`.
- Patch and regression-test validation: `backend/app/proposals/service.py` and `test_service.py`.
- Verification boundary and provenance: `backend/app/verification/runner.py` and `remote.py`.
- Standalone E2B service: `runner_service/http_service.py`, `e2b_lifecycle.py`, `patch_application.py`, and `regression_execution.py`.
- Runner dependency is pinned to `e2b==2.68.0` in `runner_service/requirements.txt`.

The intended trust boundary is documented in `AGENTS.md`, `PRODUCT_SPEC.md`, and `ARCHITECTURE.md`: uploaded code is data, not host-executable code; AI hypotheses are not facts; patches remain proposals; and only an isolated passing regression test can produce a verified result.

## Implemented user workflow

### 1. Owner login and session restoration

**Repository evidence:**

- `frontend/src/pages/LoginPage.tsx` collects email and password and preserves loading/error states.
- `frontend/src/lib/auth.ts` posts credentials to `/api/auth/login`, stores only the CSRF token in memory, uses `credentials: "include"`, and restores `/api/auth/session`.
- `backend/app/auth/service.py` verifies normalized email and Argon2id password, hashes opaque session tokens before persistence, rotates an existing session, enforces expiry, and validates CSRF.
- `backend/app/api/routes/auth.py` exposes login, session, and logout endpoints.
- `backend/tests/test_auth.py` covers authentication, rotation, expiry deletion, cookie settings, CORS validation, owner mutation, and rate limiting.

**Status:** Local authentication and session restoration were tested during development. Production Vercel login and production session restoration after browser refresh were successfully completed, but those production results are **user-reported** and were not independently re-executed during documentation preparation.

### 2. Investigation creation and upload validation

`frontend/src/pages/InvestigationIntakePage.tsx` builds multipart form data and prevents duplicate submission while pending. `backend/app/api/routes/investigations.py` calls `validate_intake`, stores artifacts privately, extracts evidence, and persists the investigation under the authenticated owner.

`backend/app/artifacts/intake.py` enforces allow-listed extensions, content types, filename safety, UTF-8 decoding, NUL-byte rejection, JSON parsing, 20-file maximum, 1 MiB per-file limit, 5 MiB total input limit, and 64 KiB error-log limit.

Relevant tests: `test_investigation_intake.py`, `test_artifact_storage.py`, and `test_day11_end_to_end.py`.

**Status:** Repository and local-test evidence support this workflow.

### 3. Deterministic evidence extraction

`backend/app/evidence/extractor.py` extracts exception lines, stack frames, timestamps, severity markers, repeated patterns, and bounded source snippets around referenced lines. Evidence records preserve IDs, artifact references, line ranges, content, and extraction method.

Relevant tests: `test_evidence_extraction.py` and persistence tests covering investigation-scoped evidence identity.

**Status:** Implemented and locally tested as deterministic extraction. It does not itself establish a root cause.

### 4. Artifact storage and integrity

The filesystem store is the local default. `S3ArtifactStore` creates generated object keys, keeps the bucket private, retrieves only known generated keys, and verifies size, UTF-8, NUL-byte absence, and SHA-256 before returning text. Database failure cleanup is implemented in the intake route.

Relevant files: `backend/app/artifacts/intake.py`, `backend/tests/test_artifact_storage.py`, `backend/tests/test_storage_smoke.py`, and `backend/scripts/storage_smoke_test.py`.

**Status:** Adapter behavior is locally mocked/tested. Backblaze round-trip is not marked repository-verified in this pack; any live smoke result remains external evidence.

### 5. Analysis and hypotheses

`POST /api/investigations/{id}/analyze` is owner- and CSRF-protected. `backend/app/ai/service.py` bounds the evidence prompt, validates structured model output, rejects unknown evidence IDs, redacts display text, and persists hypotheses with status `unverified`.

Relevant tests: `backend/tests/test_ai_analysis.py` (mocked provider; no API credits required).

**Status:** Implemented and mocked-tested. A live OpenRouter request is not claimed here.

### 6. Patch and regression-test proposals

The patch route selects a hypothesis and artifact, filters evidence to that artifact, reads and checksums the private source, and sends bounded source context to the proposal service. Strict unified-diff validation rejects malformed headers/hunks, out-of-bounds ranges, source mismatches, and invalid evidence references. The regression-test route creates a linked, unverified pytest proposal without executing it.

Relevant files: `backend/app/proposals/service.py`, `backend/app/proposals/test_service.py`, `backend/app/api/routes/investigations.py`, and `backend/tests/test_patch_proposals.py` / `test_regression_test_proposals.py`.

**Status:** Implemented and mocked-tested. Existing proposal records remain review-only until verification.

### 7. Verification and provenance

The backend constructs a `VerificationRequest` from one selected artifact, one validated patch, and one linked test. It sends the request only to the configured remote runner; there is no host execution fallback. The backend and runner independently compute SHA-256 hashes of exact patch/test strings, reject mismatched provenance, require a matching job ID and cleanup confirmation, and persist safe result summaries.

The standalone runner uses E2B with the trusted template, network-disabled sandbox creation, bounded commands/output, and cleanup in `finally` paths. It accepts no host paths, arbitrary commands, custom templates, or caller-provided verdicts.

Relevant files: `backend/app/verification/runner.py`, `remote.py`, `runner_service/http_service.py`, `e2b_lifecycle.py`, `patch_application.py`, `regression_execution.py`, and their test suites.

**Status:** Fail-closed architecture and mocked result handling are repository-supported. No new E2B execution is claimed in this pack. A `PASSED`/`verified` result must be supported by an actual isolated run record, not by proposal generation.

### 8. History, detail, errors, and logout

`InvestigationHistoryPage.tsx` renders loading, empty, error, retry, and owner-filtered history states. `InvestigationDetailPage.tsx` renders observed evidence, hypotheses, patch proposals, regression-test proposals, verification history, and private artifact metadata with explicit status labels. `AuthProvider.tsx` clears session state after 401 events. Logout deletes the persisted session and clears cookies.

Relevant tests: `test_auth.py`, `test_investigation_persistence.py`, and `test_day11_end_to_end.py`.

**Status:** Implemented; automated backend coverage exists. Browser-level accessibility and production navigation are not independently re-run in this pack.

## Security evidence

- Backend-only secrets: `backend/app/settings.py`; no `VITE_*` provider secret is defined.
- Owner authentication: Argon2id hash verification, opaque hashed sessions, bounded expiry, rotation, CSRF token, Origin validation, and database-backed login rate limiting in `backend/app/auth/service.py` and `auth.py`.
- Owner isolation: investigation reads and mutations pass the authenticated owner ID through routes and repository methods.
- Input safety: bounded UTF-8 text intake, extension/content-type allow-list, path traversal rejection, NUL-byte rejection, and JSON validation in `backend/app/artifacts/intake.py`.
- Execution safety: no host execution, no dependency installation from uploads, strict remote-runner schema, no network by default in the E2B lifecycle, bounded output/time, and fail-closed runner status in `backend/app/verification` and `runner_service/`.
- UI safety: user/model text is rendered as text; source and diff panels are not HTML execution surfaces.

These controls are implementation evidence, not proof that every production deployment setting is correct. Production secrets and private object URLs are intentionally not reproduced here.

## Codex contribution evidence

The repository does not contain complete Codex telemetry, so this section does not claim model identity, token usage, effort settings, or exact conversation history. The following is a source-control-based contribution map: it identifies work represented by commits and files, not an independently attributable transcript.

| Git evidence | Repository-supported contribution area |
| --- | --- |
| `c7ebde1` — 2026-12-15 — initial project setup | Frontend/backend foundation and initial project structure. |
| `0880c51` — 2026-12-16 — complete AI investigation workflow | OpenRouter client/schema/service, investigation routes, persistence, and proposal foundations. |
| `5ca08e2` — 2026-12-16 — Vercel SPA rewrite | Direct Vercel route fallback configuration. |
| `4848807` — 2026-12-18 — frontend workspace redesign | App shell, theme system, intake/history/detail presentation, and styles. |
| `6b83768` — 2026-12-18 — evidence-linked proposal validation | Strict evidence/diff validation and regression tests for proposal generation. |
| `5a4ef0f` — 2026-12-18 — isolated E2B runner and immutable provenance | Remote runner adapter, provenance fields, runner documentation, and tests. |
| `6fed414` — 2026-12-18 — deployment settings documentation | Environment and deployment documentation updates. |
| `334b679` — 2026-12-20 — authentication and production infrastructure | Owner authentication, PostgreSQL path, storage integration, migrations, and security hardening. |
| `681002d` — 2026-12-20 — owner email login and login UI | Email-plus-password contract, configuration, tests, and login polish. |
| `18f11ca` — 2026-12-21 — password visibility toggle | Accessible show/hide password control and semantic styling. |
| `8e4799e` — 2026-12-21 — docs: finalize Codex challenge evidence pack | Updated README, Product Spec and finalized Codex Evidence Pack documentation; corrected implementation scope and deployment evidence classifications. |

The commit sequence supports planning, implementation, debugging/hardening, testing, documentation, and deployment preparation as engineering activities. It does not prove who or what authored each line beyond Git authorship metadata.

## Validation evidence

### Reported validation results

The following results were supplied as project validation evidence and are recorded here as **user-reported**, not re-executed for this documentation-only task:

- Backend: **116 tests passed**.
- Ruff: **passed**.
- Frontend ESLint: **zero errors, one existing Fast Refresh warning**.
- TypeScript production build: **passed**.
- Vite production build: **passed**.
- `git diff --check`: **passed**.

The repository contains backend test modules for authentication, intake, evidence extraction, AI analysis, persistence, proposals, remote runner behavior, storage, migration tooling, and end-to-end orchestration. PostgreSQL integration tests are present in `backend/tests/test_postgres_repository.py` and require an explicitly isolated test database; they must not be treated as production evidence without a recorded isolated run.

### What is not claimed

- No live OpenRouter call is claimed here.
- No Neon connection or production data mutation is claimed here.
- No Backblaze B2 upload/read/delete operation is claimed here.
- No new E2B job is claimed here.
- No private artifact URL or credential is included.

## Deployment status

The deployment shape is represented by:

- `frontend/vercel.json` — `/api/:path*` proxy to the Render backend followed by SPA fallback.
- `backend/app/settings.py` — production CORS, secure-cookie, database, storage, OpenRouter, runner, and owner-auth configuration.
- `README.md` and `runner_service/README.md` — local startup and runner configuration guidance.

The following deployment facts are **user-reported** and were not re-run while creating this pack:

- Render backend health returned `{"status":"ok"}`.
- Vercel frontend login succeeded.
- Session restoration after browser refresh succeeded.
- Deployment environment configuration was updated.

These reports are consistent with the health route and frontend/backend configuration, but configuration presence alone does not prove Neon persistence, B2 round-trip, OpenRouter availability, or E2B execution.

## Timeline

The timeline below uses only Git commit dates available in the repository:

- **2026-12-15:** Initial project setup (`c7ebde1`).
- **2026-12-16:** AI investigation workflow (`0880c51`) and Vercel SPA rewrite (`5ca08e2`).
- **2026-12-18:** Frontend redesign (`4848807`), evidence-linked proposal hardening (`6b83768`), E2B runner/provenance (`5a4ef0f`), and deployment documentation (`6fed414`).
- **2026-12-20:** Authentication/production infrastructure (`334b679`) and owner email login/UI (`681002d`).
- **2026-12-21:** Password visibility UX (`18f11ca`) and finalized evidence documentation (`8e4799e`).

No undocumented Codex session times or model telemetry are inferred from these dates.

## Known limitations and evidence gaps

1. Live Neon, Backblaze B2, OpenRouter, and E2B evidence is not embedded in this repository artifact. Attach sanitized logs or screenshots only if they genuinely exist and contain no secrets or private URLs.
2. Browser screenshots are not included because no accessible screenshot files were found in the repository during this audit.
3. The E2B runner is deliberately fail-closed. A missing or uncertain runner must display `RUNNER_UNAVAILABLE`/`not_verified`; it must never be represented as a successful fix.

## Final submission checklist

- [ ] Record a sanitized production smoke-test result for login, refresh, intake, history, detail, and logout.
- [ ] Record isolated Neon persistence evidence without exposing the connection string or data.
- [ ] Record a sanitized private B2 artifact round-trip result.
- [ ] Record a mocked or live OpenRouter validation result as appropriate, without exposing the key or prompt-sensitive source.
- [ ] Record an actual E2B runner result only when a genuine isolated job ran; otherwise record runner unavailable.
- [ ] Re-run backend tests, Ruff, frontend lint/build, and `git diff --check` from the release candidate.
- [ ] Confirm no `.env`, database, cache, virtual environment, credentials, or private migration bundle is included in the submission.

**Evidence-pack conclusion:** ProofPatch has repository evidence for its core safety-first debugging architecture and local automated validation. It is submission-ready only with the deployment-specific evidence gaps explicitly closed or clearly labeled as limitations.
