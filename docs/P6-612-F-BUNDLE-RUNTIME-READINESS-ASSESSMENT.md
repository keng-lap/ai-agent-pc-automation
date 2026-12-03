# P6-612-F — Bundle Runtime Readiness and Integration Assessment

- **Status:** Read-only assessment; no runtime authorization or implementation.
- **Base:** `main` at `158fa869118a5abfdc0bdc639ca8fa4487e27c92`
- **Branch:** `docs/P6-612-F-bundle-runtime-readiness`
- **Inputs:** P6-612-A/B/C/D, P6-612-E draft PR #185, P6-609-C install path, P6-605 approval evidence, P6-601 Background Job Architecture, `docs/PHASE-6.md`, `AGENTS.md`.
- **Purpose:** Identify concrete integration gaps and define a bounded implementation sequence for one bundle-wide approval/TOTP and continue-on-independent-outcome behavior.
- **Non-goals:** Runtime API/schema/UI/worker changes, real PC operations, live installation, changing the existing single-item approval contract, or bypassing review/release gates.

## 1. Executive finding

The observed UI message — “List reviewed — no approval or installation has been initiated” — is accurate. The current Setup List review action only records a local frontend revision marker. It does not create a backend bundle, create an approval challenge, consume TOTP, reserve child jobs, or dispatch a worker.

The missing capability is not just a missing button. There is no bundle identity, immutable bundle review digest, bundle approval authority, parent/child job model, bundle-aware coordinator, or bundle monitor API in the current runtime.

## 2. Source inspection findings

### 2.1 Frontend Setup List

Observed in `src/frontend/src/app/setup-list.ts`:
- The component stores proposed rows in Angular signals.
- Discovery, candidate selection, version selection, and version resolution call existing per-package APIs.
- The “Review this list” button only executes `reviewedRevision.set(revision())`.
- The rendered message explicitly says no approval or installation has been initiated.
- There is no create-bundle API call, bundle ID, bundle digest, approval challenge, TOTP form, or job monitor binding in this component.

**Conclusion:** The current page is a discovery/review prototype, not an executable multi-program workflow.

### 2.2 Existing single-item install approval

Observed in:
- `src/backend/agent_backend/software_install_plans.py`
- `src/backend/agent_backend/software_approval_api.py`
- `src/backend/agent_backend/approval_reservation_store.py`
- `src/backend/agent_backend/software_install_worker.py`

The existing path is exact-item oriented:
- An immutable `SoftwareInstallPlan` binds one evidence ID, owner digest, package ID/name, publisher, exact version, architecture, scope, and timestamps into one plan digest.
- `POST /api/plans/{plan_id}/software-approval` creates a challenge for one plan/evidence binding.
- `POST /api/plans/{plan_id}/software-approval/confirm` verifies the one-use TOTP challenge for that plan.
- The API maintains process-local plan bindings and consumed-plan tracking.
- The SQLite reservation schema associates approval/reservation/job records with one `plan_id`; the serialized binding is an `InstallApprovalBinding` for one package.
- `claim_next_install` claims one queued install job; the worker consumes one exact approved child and verifies its package/version.

**Conclusion:** Reusing the current per-item endpoint N times would require N TOTP approvals and contradict the Product Owner's bundle UX decision. Simply calling it once with a synthetic plan would be unsafe because the existing plan and binding model cover one package, not a set of child actions.

### 2.3 Background jobs and monitor

Observed in `docs/P6-601-BACKGROUND-JOB-ARCHITECTURE.md` and `docs/P6-612-D-BUNDLE-JOB-MONITOR-CONTRACT.md`:
- Existing operational job architecture provides the design basis for durable job state and bounded lifecycle evidence.
- Current job APIs expose existing individual jobs; no parent bundle resource or child correlation contract is implemented.
- P6-612-D is a presentation contract and cannot start, approve, advance, or resume work.
- A bundle-specific persistent model requires explicit review of the schema, ACL/integrity, retention, and crash-recovery behavior.

**Conclusion:** A bundle parent/child store and read-only bundle status/events API are missing.

### 2.4 Contract conflict requiring reconciliation

P6-612-C currently specifies per-item TOTP and fail-stop after FAILED/UNKNOWN. P6-612-E changes these two decisions to:
- one TOTP for the complete immutable bundle revision;
- continue independent eligible branches after FAILED/UNKNOWN;
- block dependent children unless dependencies are independently verified SUCCEEDED.

P6-612-A and P6-612-D also contain per-item approval assumptions and must be reconciled before runtime implementation. The P6-612-E PR #185 is documentation-only and currently remains a Draft; it does not alter runtime behavior.

## 3. Required target architecture

1. **Backend canonicalization:** Build the immutable bundle from backend-resolved child plans/evidence. Browser/Gemini values remain suggestions only.
2. **Bundle digest:** Hash the exact included child action set, source, package ID, version, architecture, scope, publisher evidence, release authorization, dependency graph, execution policy, owner, and revision.
3. **One bundle approval:** Create one challenge bound to the exact bundle digest and owner/session. One TOTP confirmation consumes the challenge and creates a one-use bundle authorization. Never expose the authorization secret to the browser.
4. **Child authorization checks:** Before each child dispatch, verify exact membership in the approved digest and revalidate the existing package-specific evidence, Publisher Trust, release authorization, and install preconditions.
5. **One-at-a-time coordinator:** Persist and dispatch one eligible child at a time in backend-computed topological order. No pre-queue of all children and no parallel execution.
6. **Continue policy:** FAILED/UNKNOWN blocks only dependent descendants; independent eligible branches continue. UNKNOWN is never retried or treated as success. REBOOT_REQUIRED pauses progression pending verification.
7. **Parent/child reconciliation:** Persist child terminal result and parent aggregate atomically or recover deterministically from authoritative child job records. Ambiguous storage/commit state blocks new dispatch.
8. **Read-only monitor:** Expose owner-bound parent summary, child states, dependency state, counts, and allowlisted events. Frontend does not calculate authoritative outcomes.

## 4. Aggregate result rules

- `SUCCEEDED`: all included executable items are independently verified successful.
- `COMPLETED_WITH_FAILURES`: all eligible processing is complete; at least one definitive failure or dependency block; no unresolved UNKNOWN.
- `COMPLETED_WITH_UNKNOWN`: eligible processing is complete and at least one item remains UNKNOWN; takes precedence over failure summary.
- `FAILED`: no included executable item succeeded and all attempted items failed definitively, with no UNKNOWN.
- `BLOCKED`: bundle-level policy, evidence, authorization, storage, or audit failure prevents further safe dispatch.
- `PAUSED_REBOOT`: a child requires reboot and post-reboot verification.

The UI must show per-item results and counts; never hide successes behind one generic FAILED status.

## 5. Security and compatibility constraints

- Do not weaken or change existing single-item `software.install` approval semantics.
- Do not create an endpoint that accepts client-supplied package identity, evidence, digest, dependency order, handler, reservation, or outcome.
- Bundle approval must be one-use, owner/session-bound, expiring, replay-resistant, and invalidated on any revision mutation.
- Each child remains subject to existing WinGet package-specific release authorization, Publisher Trust, fixed worker, process containment, and exact post-install verification.
- Preserve sequential worker dispatch and existing global concurrency limits.
- No automatic retry, rollback, uninstall, elevation, new package source, or shell/script execution.
- Fail closed on storage, audit, evidence, authorization, or recovery uncertainty.
- Diagnostics may contain only bounded allowlisted identifiers/states/results; never TOTP, approval secrets, prompts, raw process output, or command lines.

## 6. Implementation sequence proposed for a separately authorized runtime task

| Step | Deliverable | Required proof |
|---|---|---|
| F1 | Reconcile A/C/D contracts to E's bundle-wide approval and continue policy | No contradictory normative approval/failure rules |
| F2 | Define strict backend bundle/item models, digest and DAG validator | Mutation, forged-field, cycle, bounds and determinism tests |
| F3 | Design and review minimal parent/child persistence and recovery | P6-601 storage gate disposition; SQLite fault-injection tests |
| F4 | Add bundle challenge/confirm bound to one immutable digest | One TOTP, replay/concurrency/cross-owner/mutation negative tests |
| F5 | Add serial coordinator using existing fixed install worker | One child at a time; independent continuation; dependents blocked; no duplicate dispatch |
| F6 | Add owner-bound bundle status/events API and monitor UI | Aggregate consistency, UNKNOWN handling, read-only UI tests |
| F7 | End-to-end synthetic integration and applicable CI | Fake worker only; no live PC; all current-HEAD CI green |

Do not combine all steps into one large PR. Each step must have a bounded diff, threat/test update, and exact-SHA CI verification.

## 7. Release gates and current blockers

1. **P6-612-E decision:** PR #185 must be reviewed and merged before its policy is treated as the accepted contract. It is currently Draft in this assessment.
2. **Contract reconciliation:** P6-612-A/C/D still contain conflicting per-item/fail-stop requirements.
3. **Independent security review:** `docs/PHASE-6.md` requires independent review for a new machine-changing capability/authorization model. No review pass is claimed here. The P6-609-C accepted residual does not automatically cover bundle-wide authorization.
4. **P6-601 persistence gate:** Any new durable bundle schema requires explicit review/disposition for ACL/integrity, retention, transactions, and crash recovery.
5. **Separate runtime authorization:** Product Owner must explicitly authorize implementation of the bundle-wide authorization capability and separately approve live enablement. Existing `software.install` authorization does not automatically grant bundle authorization.
6. **No live acceptance:** All implementation tests must use fake workers, spies, and isolated temporary stores. No live PC mutation is permitted by this assessment.

## 8. Assessment conclusion

The missing workflow spans frontend, backend authorization, persistence, orchestration, and monitoring. Adding only an “Approve all” button would be misleading and unsafe.

The correct next engineering step is to reconcile the A/C/D contracts and settle the review/storage gates, then implement the bundle capability in small, independently verifiable increments. Until those gates and separate runtime authorization are satisfied, the Setup List must remain explicitly review-only and must not display an actionable install approval control.
