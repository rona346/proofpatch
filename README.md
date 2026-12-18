# ProofPatch

**Find the Cause. Prove the Fix.**

ProofPatch is an evidence-first debugging assistant. This repository currently contains the Day 1–5 foundation: a React intake/history UI and a FastAPI backend with SQLite persistence, deterministic evidence extraction, and a backend-only structured OpenRouter analysis endpoint. It does not generate patches or execute code.

## Prerequisites

- Node.js 20 or newer (Node 26 was used for the initial validation)
- Python 3.10 or newer

## Configuration

Copy the example configuration before running either application:

```powershell
Copy-Item .env.example .env
```

`OPENROUTER_API_KEY` is intentionally a backend-only placeholder for a later milestone. Do not add it to frontend environment variables or source code.

## Run locally on Windows

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Check the service at <http://127.0.0.1:8000/health>.

### Frontend

In a separate PowerShell window:

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (normally <http://127.0.0.1:5173>).

## Validation commands

```powershell
cd frontend
npm run build

cd ..\backend
python -m pytest
python -m ruff check .
```

## Project structure

```text
frontend/   React, TypeScript, Vite, Tailwind UI shell
backend/    FastAPI application, SQLite initialization, health endpoint
```

## Day 2 intake API

`POST /api/investigations` accepts multipart form data with a required `error_log` field and one or more `source_files` fields.

`GET /api/investigations` returns newest-first persisted investigation metadata. `GET /api/investigations/{id}` returns its persisted file metadata and observed evidence; it intentionally omits private artifact paths and raw source contents.

- Allowed extensions: `.py`, `.js`, `.jsx`, `.ts`, `.tsx`, `.json`, `.txt`
- Limits: 20 files, 1 MiB per file, 5 MiB total request/input, 64 KiB error log
- Files must be non-empty UTF-8 text; JSON files must parse as JSON.
- Accepted files are stored under generated names in the private backend artifact path (`./data/artifacts` by default), never in the frontend public directory.
- The endpoint returns bounded, escaped-at-render-time previews. It never executes, imports, installs, or logs submitted source contents.
- On intake it deterministically extracts explicit exception lines, stack frames, timestamps, severity markers, repeated exception patterns, and bounded source snippets for referenced uploaded files. These are labelled as observed evidence, not root-cause claims or verified fixes.
- SQLite stores investigation metadata, file metadata, and already-bounded observed evidence. Raw uploaded source remains only in private artifact storage and is not duplicated in the database.
- `POST /api/investigations/{id}/analyze` is backend-only, requires `PROOFPATCH_OPENROUTER_API_KEY`, sends bounded observed evidence only, and persists strictly validated **unverified** hypotheses with cited evidence IDs.

## Safety boundary

Remote verification remains fail-closed unless PROOFPATCH_RUNNER_URL,
PROOFPATCH_RUNNER_API_KEY, and PROOFPATCH_RUNNER_TIMEOUT_SECONDS are configured.
FastAPI sends only the selected artifact bytes, validated diff, and linked test
proposal to that endpoint; it never executes them locally. Missing or invalid
runner configuration persists runner_unavailable.

The application must not execute uploaded source files on the host. Verification stays behind the fail-closed isolated runner boundary. A passing test will be the only basis for a “Verified fix” status.
