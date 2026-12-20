# ProofPatch 12-Day MVP Plan

## Delivery target

By the end of day 12, demonstrate a local Python-focused investigation from traceback to evidence-labelled proposal and an isolated Pytest regression-test result, with “Verified fix” shown only after a passing run.

## Day-by-day roadmap

| Day | Outcome | Deliverables / exit check |
| --- | --- | --- |
| 1 | Foundations | Initialize frontend/backend project structure, configuration templates, formatting/linting, SQLite bootstrap, sample non-secret environment file. No execution runner yet. |
| 2 | Investigation intake | API and UI to paste logs and upload bounded, allow-listed text files. Validate size, encoding, extension, and normalized paths. |
| 3 | Persistence and history | SQLite migrations/repositories; create/detail/list investigation APIs; simple history and detail screens. |
| 4 | Evidence extraction | Traceback parser, line-indexed source excerpts, evidence data model, and UI evidence panel. Unit-test extraction behavior. |
| 5 | OpenRouter analysis | Backend-only client, minimized structured prompt, response schema validation, and graceful AI failure/inconclusive behavior. |
| 6 | Findings and proposal UI | Clearly distinct evidence/hypothesis/proposal presentation; patch and generated-test previews; final status wording. |
| 7 | Safe runner foundation | Define runner contract, ephemeral workspace handling, strict path/diff validation, fixed test target, timeout/output limits, and feature-disable behavior if isolation is unavailable. |
| 8 | Verification integration | Patch application, generated test creation, runner result capture, state transitions, and “verified only on pass” derivation. |
| 9 | End-to-end happy path | Curated Python fixture from error log to passing regression test; API/UI integration tests for status presentation. |
| 10 | Adversarial and failure cases | Test malformed uploads, traversal attempts, hostile diffs, invalid AI JSON, patch conflicts, test failure, timeout, and runner unavailability. |
| 11 | Polish and hardening | Accessible status labels, useful empty/error states, bounded logging, secret review, README setup/run instructions, and demo script. |
| 12 | Release candidate | Run full test suite, repeat curated demonstration, review acceptance criteria, fix only release blockers, and record known limitations. |

## Scope control checkpoints

- After day 3: do not add authentication, repository integrations, or languages beyond Python.
- After day 6: freeze the primary data model and API unless a safety issue requires change.
- After day 8: do not broaden execution capability; harden the single generated-test path instead.
- Days 10–12: prefer reliability, clarity, and safety fixes over new features.

## Definition of done

- The PRODUCT_SPEC acceptance criteria pass against a curated demo case.
- Frontend contains no provider API key or secret-bearing environment variable.
- A passing regression test produces `verified`; every other execution outcome produces `not_verified` or `inconclusive`.
- The runner does not execute content directly from upload storage and fails closed when isolation cannot be established.
- The README documents local setup, required configuration, limitations, and the trust/status labels.

## Primary risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Safe execution cannot be guaranteed on a developer machine | Make isolation a hard prerequisite; disable verification if the configured runner cannot enforce it. |
| AI produces ungrounded or malformed output | Validate strict structured output, require evidence references, and label unsupported content as hypothesis/inconclusive. |
| Dependency setup becomes unbounded | Do not install dependencies from uploaded projects; use a known runner environment. |
| Scope expands into full IDE/CI tooling | Use the explicit exclusions in the product spec as the backlog gate. |
| Sensitive code/log exposure | Minimize model context, avoid secret logging, and document retention behavior. |

## Phase 7.2 status

- PostgreSQL integration verification completed on the dedicated schema-only Neon branch
  `proofpatch-test`.
- The production database URL was absent from the test process.
- `test_postgres_schema_and_repository_round_trip`: passed.
- `test_postgres_evidence_identity_is_investigation_scoped`: passed.
- Result: 2 tests passed in 11.35 seconds.
