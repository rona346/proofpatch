# ProofPatch Product Specification

## Product statement

ProofPatch is an evidence-first AI debugging assistant for developers: **Find the Cause. Prove the Fix.** It accepts an error log and a small set of relevant source files, builds an investigation from observable evidence, proposes a minimal repair and regression test, and reports a fix as verified only when that test passes in an isolated runner.

## Problem

Developers often receive plausible AI debugging advice without a clear connection to their code or proof that the suggested change works. This wastes review time and can turn untested guesses into production changes. ProofPatch makes the boundary between evidence, hypothesis, and test-backed conclusion explicit.

## Primary user

A developer diagnosing a reproducible Python application or library error, especially one who can provide a traceback and the source files most likely involved.

## MVP goal

Within one browser session, a developer can submit a bounded Python debugging case, inspect evidence and hypotheses, review a proposed patch, run a generated Pytest regression test against an isolated copy, and receive an unambiguous verification result.

## Exact MVP scope

### Supported inputs

- Error log or traceback pasted as text (required).
- Up to 20 uploaded UTF-8 text source files with these extensions: `.py`, `.js`, `.jsx`, `.ts`, `.tsx`, `.json`, and `.txt`; 1 MiB per file and 5 MiB per investigation total.
- No uploaded test suite or project dependencies are installed. ProofPatch generates one bounded regression-test proposal for review.
- Python-oriented verification only. Other allow-listed text files may provide context but are never executed.

### Core workflow

1. Create an investigation from the log and uploaded source bundle.
2. Extract deterministic evidence from the input: traceback locations, matching source lines, file metadata, and quoted code snippets with line numbers.
3. Request an AI analysis through the backend OpenRouter integration.
4. Present each item under one of these labels:
   - **Observed evidence**: directly extracted from the submitted log or files.
   - **AI hypothesis**: a possible causal explanation, never stated as fact without test evidence.
   - **Proposed change**: a minimal patch preview, not applied to the original upload.
   - **Test result**: a runner-produced pass, fail, timeout, or infrastructure-error result.
5. Let the user select a proposed patch and generated regression test, then run them only in an isolated temporary workspace.
6. Persist the investigation, evidence, proposed patch/test, and run result in SQLite locally or through the PostgreSQL persistence path in deployment.
7. Report one of these final statuses:
   - **Verified fix**: the patch applied cleanly and the generated regression test passed.
   - **Not verified**: no test ran, the test failed, timed out, or the patch did not apply.
   - **Inconclusive**: inputs or AI output were insufficient for a testable claim.

### Required screens

- Investigation creation: paste log, upload files, review limits.
- Investigation detail: status summary, evidence panel, hypotheses panel, patch preview, regression-test preview, and test-run result.
- History: simple list of past investigations with status and timestamp.

### Acceptance criteria

- The frontend never receives or contains an OpenRouter API key.
- Evidence snippets identify their file and line range, or identify the error-log location.
- Hypotheses are visually and semantically distinct from observed evidence.
- Uploaded source files are never imported, executed, or tested directly from their upload location.
- A green “Verified fix” result is impossible unless the isolated regression-test command exits successfully.
- Failed, timed-out, or unavailable runs clearly say “Not verified,” with captured sanitized output where available.
- The application can be demonstrated locally with SQLite and a configured backend OpenRouter key.

## Non-goals and exclusions

The 12-day MVP explicitly excludes:

- Languages other than Python as executable targets.
- Repository cloning, GitHub/GitLab integration, pull requests, CI integration, deployment, or issue tracker integration.
- User accounts, teams, sharing, roles, billing, or multi-tenancy.
- Editing a user’s repository or writing patch changes outside an isolated job directory.
- Automatic dependency installation from uploaded projects or arbitrary package indexes.
- Running full uploaded test suites, Docker-in-Docker, background job queues, or distributed workers.
- Static-analysis coverage beyond lightweight traceback/source extraction.
- Live collaborative editing, streaming chat, vector search, long-term memory, or agent loops.
- Claims that a patch fixes broader behavior beyond the exact regression test that passed.

## Product rules

- The UI must use cautious language. “Likely cause” and “AI hypothesis” are acceptable; “root cause confirmed” requires test-backed evidence and must name the exact test run.
- AI output is structured and validated before display. Invalid or incomplete output becomes an inconclusive analysis, not a fabricated result.
- Patch and test text remain reviewable before execution.
- The runner is deny-by-default: no network, bounded wall time, bounded output, constrained CPU/memory, and an ephemeral working directory.
- Logs and source snippets are treated as untrusted, potentially sensitive input. Do not send more context to the model than is required for the investigation.

## Success measure for the MVP

For a prepared Python bug example, a developer can trace every displayed claim to either uploaded evidence, an explicitly labelled AI hypothesis, or a recorded Pytest result, and can see why the final status is verified, not verified, or inconclusive.
