# ProofPatch Development Instructions

## Project purpose

ProofPatch is an evidence-first debugging assistant. Its core promise is narrow: find supported causes, propose a minimal repair, and state a fix is verified only after the corresponding regression test passes in an isolated environment.

## Scope guardrails

- Build the MVP described in `PRODUCT_SPEC.md`; treat its exclusions as binding unless a user explicitly changes scope.
- Prefer one React/Vite frontend, one FastAPI backend, one SQLite database, and one replaceable isolated-runner adapter.
- Do not add microservices, authentication, repository integrations, background queues, or additional languages without explicit approval.
- Do not modify Saarthi AI projects or files. If a target might belong to Saarthi AI, stop and ask for direction.

## Trust and product-language rules

- Mark direct log/source extraction as **Observed evidence**.
- Mark model-suggested explanations as **AI hypothesis** until test-backed.
- Present patches as **Proposed change** until verification completes.
- Only emit `verified` / “Verified fix” when the selected patch applied successfully and its generated regression test exited successfully in the isolated runner.
- For a failed test, timeout, patch failure, unavailable runner, or missing test, emit `not_verified` or `inconclusive`; never soften this into a success claim.
- State the scope of any pass precisely: it demonstrates that one regression test passed, not that every behavior is correct.

## Security rules

- Never expose `OPENROUTER_API_KEY` or any secret to frontend code, browser storage, logs, committed files, test fixtures, or error responses.
- Treat error logs, filenames, paths, source files, diffs, test code, and AI responses as untrusted input.
- Reject absolute paths, traversal segments, symlinks, binaries, unsupported extensions, oversized files, invalid encodings, and archives unless explicitly designed and reviewed.
- Store uploaded artifacts outside public/static directories with generated identifiers; do not serve arbitrary filesystem paths.
- Escape all user/model text at display boundaries. Do not render it as HTML or execute it in the browser.
- Never execute uploaded files on the host, import them into the backend process, invoke project-defined build scripts, or install their declared dependencies.
- Never run a full uploaded test suite. Run only the generated, reviewed regression test in the isolated runner.
- Do not pass host credentials, environment secrets, writable project paths, or network access into a verification job.
- Enforce and test resource limits: wall time, CPU, memory, process count, file size, artifact count, and captured output.
- Fail closed: if the runner isolation cannot be verified, do not execute and return `runner_unavailable` / `not_verified`.

## Implementation conventions

- Use TypeScript on the frontend and Python type hints/Pydantic schemas on the backend.
- Validate at the API boundary and again at the execution boundary.
- Keep routes thin; put business rules in services and storage/execution behavior behind interfaces.
- Use SQLite migrations/versioned schema initialization. Parameterize all SQL.
- Use generated opaque IDs and UTC timestamps in persisted data.
- Keep model prompts, model/version metadata, and runner-version metadata available for audit without storing secrets.
- Bound snippets, request bodies, model context, stored logs, and returned output.
- Make state transitions explicit and server-authoritative.

## Testing requirements

- Add unit tests for traceback parsing, path normalization, artifact validation, AI-response validation, diff validation, verdict derivation, and state transitions.
- Add API tests for input validation and response labels.
- Add integration tests using a safe fixture runner for patch-pass, patch-fail, timeout, and runner-unavailable cases.
- Do not make tests depend on live OpenRouter calls; mock the AI client.
- Before claiming a task complete, run the relevant automated checks and report any check not run or limitation encountered.

## Change discipline

- Read existing files and preserve user changes before editing.
- Keep changes small and reviewable; avoid unrelated formatting churn.
- Do not install dependencies, change lockfiles, modify deployment settings, or delete files unless the task requires it.
- Never use destructive Git commands (`reset --hard`, forced checkout, clean) without explicit user authorization.
- Update planning or architecture documents when a deliberate scope/safety decision changes.

## Completion reporting

For each implemented task, report:

1. What changed and where.
2. How it was verified.
3. Any safety constraint, incomplete check, or known limitation.
4. The next smallest useful task.
