# P6-612-B — Setup List & Plan Review

- **Status:** Product Owner design acceptance recorded; implementation proposal
- **Parent contract:** P6-612-A, accepted 2026-12-03
- **Branch:** `feat/P6-612-B-setup-list-plan-review`
- **Base:** P6-612-A contract branch `docs/P6-612-A-multi-program-setup-contract`
- **Scope:** Frontend setup-list assembly and read-only review using existing backend discovery APIs
- **Explicit non-goal:** Batch execution, batch approval, persistence, new worker/job orchestration, or new machine-changing capability

## 1. Current source behavior

The current universal conversation contract already accepts:
- `software.install_multiple` with 2–20 package proposals.
- `environment.prepare` with environment metadata and a bounded package list.

Those values are untrusted model proposals. The current frontend automatically starts software discovery only for a ready `software.install` response containing exactly one package. Multi-package/environment responses are displayed as conversation content but are not assembled into a setup list.

Existing frontend API methods already call:
- `POST /api/software/discovery/search-all` for source candidate discovery.
- `POST /api/software/discovery` for exact WinGet package/version/architecture/scope resolution.
- `GET /api/software/install/readiness` for platform/readiness context.

No new backend endpoint is required for this review-only slice.

## 2. User workflow

1. User asks for a multi-program setup, for example preparing a Java development machine.
2. The conversation response is validated against the existing strict universal schema.
3. For `software.install_multiple` and ready `environment.prepare`, the frontend creates an ephemeral Setup List from the validated package suggestions and environment summary.
4. Each suggestion is shown as PROPOSED until the user explicitly starts discovery for that row.
5. The frontend calls the existing backend multi-source search endpoint separately for each selected suggestion. Requests are bounded and serialized by default.
6. User selects an exact WinGet candidate when multiple matches exist. No first-result auto-selection.
7. The frontend calls exact package discovery for the chosen WinGet package and selected version/scope. The backend remains authoritative for available versions, manifest metadata, publisher evidence, and readiness.
8. User may edit the requested version, select a different candidate, remove an item, or add a manually entered suggestion. Every edit invalidates the current review snapshot.
9. Review screen shows included and excluded items, environment purpose, exact resolved package ID/source/version/architecture/scope, publisher evidence status, limitations, and unresolved items.
10. The UI labels the result as REVIEW ONLY. It does not create approval challenges, proposals, jobs, or install actions.

## 3. Setup List model — frontend draft only

The UI may hold an ephemeral client-side draft with:
- Local row key (presentation identity only; never an authorization token).
- Display name, requested version, purpose, and source/method hints from the untrusted proposal.
- Discovery status: PROPOSED, DISCOVERING, NEEDS_SELECTION, VERIFYING, READY, BLOCKED, EXCLUDED.
- Selected candidate reference copied from a validated backend response.
- Exact backend discovery response for the selected WinGet package/version.
- User-selected architecture and scope where supported.
- A review revision counter used only to invalidate stale UI review state.

The UI must not manufacture backend bundle IDs, item IDs, evidence IDs, trust claims, dependency edges, approval bindings, job IDs, or execution outcomes. Do not call client-side row keys "bundle IDs" or "item IDs".

No new persistent storage is introduced. Setup List state is in memory only. Existing conversation restore behavior must not restore approvals, proposals, or execution state.

## 4. Discovery and source policy

- Every model-suggested package name/version/source/method remains untrusted.
- Search each item through the existing backend discovery API; never treat model-provided package IDs, URLs, hashes, publishers, or versions as trusted.
- If multiple candidates are returned, require an explicit user selection.
- WinGet candidates may proceed to the existing exact package/version discovery flow.
- Scoop and npm candidates remain informational/conditional in this slice. Existing policy does not authorize them for installation; selecting them must never call exact WinGet discovery, proposal creation, approval, or worker APIs.
- A missing candidate, unavailable source, malformed response, timeout, or ambiguous match leaves the item blocked/needs-selection; never silently substitute another package.
- No more than the contract's proposed 20 rows. Enforce the bound in UI and retain the backend schema as the authoritative validation boundary.

## 5. Review snapshot behavior

The review view must show:
- Environment name, purpose, development type, and framework/runtime version when present.
- Every included row and every explicitly excluded row.
- Exact WinGet package ID, source, resolved version, architecture, scope, publisher verification status, and relevant limitations for READY rows.
- Requested values separately from resolved values.
- Clear unresolved reasons for PROPOSED, NEEDS_SELECTION, DISCOVERING, VERIFYING, and BLOCKED rows.
- A statement that review does not authorize or start installation.

Any add/remove/edit/candidate/version/architecture/scope change invalidates the current review snapshot and returns the list to a review-required state. Do not infer approval from the review action.

## 6. Existing single-install compatibility

- Keep the current `software.install` path and its existing discovery, version selection, proposal, exact-action TOTP, durable queue, and job-status flow unchanged.
- Do not route a single-item `software.install` response through the new multi-program list unless a separate regression-tested decision explicitly requires it.
- Do not change existing API schemas or approval semantics.
- Existing secondary-source restrictions remain unchanged.

## 7. Security and privacy invariants

1. Model output is proposal data only.
2. The backend remains authoritative for candidate identity and exact package/version evidence.
3. Browser state cannot create trusted IDs or execution authority.
4. No item is approved, queued, installed, or successful in this phase.
5. No batch approval or worker dispatch endpoint is called.
6. Any changed list invalidates its prior review snapshot.
7. Secondary-source candidates remain non-installable.
8. No new persistence, diagnostics fields, external provider, network destination, or machine inventory collection is added.
9. Do not log raw prompts, provider JSON, secrets, tokens, TOTP values, raw installer output, or sensitive URLs.

## 8. Acceptance criteria

- [ ] Ready `software.install_multiple` responses produce a Setup List with one row per validated proposal.
- [ ] Ready `environment.prepare` responses show environment context and the proposed package list.
- [ ] Existing `software.install` single-item flow remains unchanged.
- [ ] Every row has independent discovery state and errors; one failed row does not hide other rows.
- [ ] Candidate ambiguity requires explicit selection; no silent first-result selection.
- [ ] Exact version/source/architecture/scope are displayed distinctly as requested vs backend-resolved.
- [ ] Scoop/npm candidates remain informational and cannot reach proposal/approval/worker methods.
- [ ] Add/remove/edit invalidates the review snapshot.
- [ ] Review-only state cannot create approval challenges, proposals, jobs, or worker calls.
- [ ] 20-item upper bound is enforced and oversized proposals fail closed.
- [ ] No new persistence or API contract is introduced.
- [ ] Frontend unit tests cover positive, negative, boundary, and single-install regression behavior.
- [ ] All applicable CI checks for the exact branch HEAD pass under the current `AGENTS.md` loop.

## 9. Explicitly deferred

- P6-612-C: backend bundle orchestration, parent/child jobs, execution ordering, exact per-item approvals, durable reservation and reconciliation.
- Any batch install, uninstall, rollback, parallel dispatch, or new source execution.
- New backend persistence, storage migrations, or new APIs.
- New provider integrations or provider schema changes.
