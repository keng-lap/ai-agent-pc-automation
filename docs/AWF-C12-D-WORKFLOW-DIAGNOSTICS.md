# AWF-C12-D — Workflow Diagnostics and Failure Details

- Issue: #340
- Parent: Epic #263 — Workflow Run Monitor
- Phase: P4
- Status: In Progress
- Retention decision: Product Owner approved exactly 7 days on 2026-12-20.
- Dependencies: C12-B #291 / PR #338 and C12-C #292 / PR #339.

## 1. Objective

Provide useful local failure classification and next-step guidance for a Workflow Run without persisting unrestricted logs, exception text, prompts, secrets, node inputs/outputs, provider responses, command lines, or local paths.

## 2. Data classes and explicit exclusions

The diagnostic record contains only:
- Workflow Run ID, bound to the row owner and foreign key.
- Optional registered Node ID.
- Fixed failure code.
- Fixed lifecycle stage.
- Fixed remediation code.
- UTC occurrence timestamp.
- UTC expiry timestamp exactly seven days after occurrence.

The record MUST NOT contain free-text messages, exception messages/types, stack traces, stdout/stderr, prompts, provider responses, node inputs/outputs, arbitrary event text, credentials, tokens, personal data, machine inventory, command lines, URLs, or filesystem paths. Unknown fields are rejected by the strict model and SQL schema.

Node inputs/outputs and raw logs remain out of scope. No external AI provider or remote data destination is introduced.

## 3. Trust boundaries and invariants

- Caller identity is derived only from the authenticated session owner_sub.
- Every read/write is scoped by (owner_id, workflow_run_id) and the run foreign key.
- Missing and foreign-owner run IDs remain indistinguishable 404 responses.
- Diagnostic creation is a fixed backend-owned operation; clients cannot submit a diagnostic payload.
- Codes are enums defined in backend source. No caller-supplied message or dynamic remediation text is accepted.
- Redaction is achieved by not collecting free text in the first place; truncation is not considered redaction.
- Diagnostics are supplemental. They never authorize, queue, retry, resume, or otherwise change a Workflow Run or Node Run state.
- Storage lease verification, SQLite integrity, and existing secure-storage behavior remain mandatory; failures surface as storage unavailable.
- Expired records are removed before they can be returned and during normal store access. Retention cleanup failure is not represented as a successful empty result.

## 4. Retention and deletion

- Lifetime: exactly 7 × 24 hours from occurred_at, stored as UTC expires_at.
- No archive, export, secondary index, or external copy.
- The store deletes rows whose expires_at <= now during store access.
- Expired rows are never included in API DTOs, even if a cleanup operation is delayed.
- Store access fails closed if cleanup cannot be completed.
- A single diagnostic row per Workflow Run is retained. Repeated writes must be idempotent for the same diagnostic; conflicting replacement is rejected.
- Deletion uses SQLite DELETE; secure-storage protection of the database remains the same as C12-B.

## 5. API and UI contract

The read-only monitor may return a typed diagnostic object with only failure_code, stage, optional node_id, remediation_code, occurred_at, and expires_at.

The UI maps fixed codes to repository-owned Thai/English labels and remediation text. It renders values as text, not HTML. Unknown codes, malformed records, inconsistent owner/run/node references, or unavailable storage fail closed. No diagnostic is inferred from a state alone.

## 6. Threat model summary

| Threat | Control |
|---|---|
| Secret leakage via exception/log payload | No free-text field exists; only fixed enums are persisted |
| Cross-owner disclosure | Composite owner/run key, authenticated owner derived server-side, indistinguishable 404 |
| Stored XSS | No untrusted text; strict enum DTO; Angular text interpolation |
| Retention drift | Fixed seven-day interval validated by model and expiry predicate |
| Resource exhaustion | One bounded row per run; bounded code/node identifiers; run quota already bounded |
| Replay or state manipulation | Diagnostic API is read-only; only runtime backend creates records; no state transition in diagnostic methods |
| Partial write / storage uncertainty | Transactional insert, secure storage lease, 503 on storage uncertainty |
| Clock ambiguity | UTC-aware timestamps; expiry calculated from injected store clock |
| Malformed database row | Strict model validation; fail closed as storage unavailable |

This is an implementation threat model, not an independent security review. Independent Security Review is explicitly excluded by Product Owner direction.

## 7. Acceptance and test plan

- [ ] Schema migration from v3 to v4 is transactional and preserves existing rows.
- [ ] Strict model rejects unknown fields, invalid codes/stages/remediation codes, naive timestamps, and non-seven-day expiry.
- [ ] Owner-scoped diagnostic reads return the same 404 for missing and foreign runs.
- [ ] Diagnostics are never exposed after expires_at <= now; cleanup deletes expired rows.
- [ ] Repeated identical writes are idempotent; conflicting writes do not overwrite.
- [ ] Runtime failure paths emit only fixed diagnostic codes; exception text never reaches storage/API.
- [ ] Monitor DTO and UI show fixed failure labels and remediation; no inputs/outputs/raw logs.
- [ ] Storage errors return unavailable, not an empty diagnostic.
- [ ] C12-B lifecycle, C12-C monitor, Job/Bundle monitor, and all existing tests remain unchanged.
- [ ] Exact-HEAD CI passes before Product Owner merge approval.

## 8. Handoff

Starting main: 60c7bac2060e8f0a7856b856175e802f8f66c240.
Task branch: feat/AWF-C12-D-workflow-diagnostics.
PR: #341 (draft) — https://github.com/keng-lap/ai-agent-pc-automation/pull/341.
Verified code HEAD before this handoff-only update: 63b042ca0be4148fcf3bb16f7455ba3fcd17a8cb.
Exact-HEAD CI run #2961: Backend 1,033 passed / 41 skipped; Ruff passed; frontend unit tests 89 passed; Playwright desktop/mobile E2E 83 passed / 0 failed / 0 skipped; frontend build passed.
CodeQL: Python, JavaScript/TypeScript and Actions analyses passed; Swift analysis remained queued; CodeQL check reported neutral.
Local checks: NOT VERIFIED (GitHub-only execution context).
UI Quality Gate: NOT VERIFIED — Playwright evidence mapped 6/10 categories; Visual Hierarchy, Component Consistency, Information Density and Professional Polish require human visual review. No numeric score is inferred.
Merge: not authorized; requires separate Product Owner approval.
