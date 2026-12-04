# P6-612-E — Bundle-Wide Approval and Continue-on-Outcome Orchestration

- **Status:** Product Owner-approved design direction; documentation only; runtime implementation and live execution are NOT AUTHORIZED by this document.
- **Base:** `main` at `158fa869118a5abfdc0bdc639ca8fa4487e27c92`
- **Branch:** `docs/P6-612-E-bundle-approval-and-continuation`
- **Supersedes:** Conflicting approval and fail-stop decisions in P6-612-A/C/D for this task's bundle workflow. Earlier contracts remain applicable where not explicitly changed here.
- **Depends on:** P6-612-A/B/C/D, P6-609-C, P6-601 Background Job Architecture, current `docs/PHASE-6.md`, `AGENTS.md`.
- **Scope:** Define one bundle-wide approval/TOTP and continue processing all eligible independent items after child FAILED/UNKNOWN outcomes.
- **Non-goals:** Runtime API/schema/store/worker/UI implementation; live PC changes; new package sources; parallel installs; automatic retry/rollback; bypassing existing package trust/release gates.

## 1. Product Owner decisions

1. One Bundle Review -> one explicit **Approve entire bundle** action -> one TOTP challenge/confirmation for the immutable bundle revision. Do not require per-program approval or TOTP.
2. After approval, process eligible items sequentially in backend-computed dependency order.
3. A child result of FAILED or UNKNOWN does **not** stop unrelated eligible items. Continue until every item has either been attempted or conclusively marked blocked/excluded.
4. Never retry FAILED or UNKNOWN automatically.
5. A dependent item whose required dependency did not reach independently verified SUCCEEDED is marked BLOCKED_DEPENDENCY and is not dispatched. Unrelated branches continue.
6. No automatic rollback/uninstall of successful items.
7. Final result must preserve each child result and accurately summarize partial/unknown outcomes.

## 2. Reconciliation with earlier contracts

P6-612-C currently specifies per-item TOTP and fail-stop after FAILED/UNKNOWN. Those two decisions are replaced for this bundle workflow by Sections 1 and 5 of P6-612-E. P6-612-A's per-item approval state and P6-612-D's per-item approval display must be revised when runtime work is separately authorized.

This is a change to the authorization model, not merely a UX shortcut. A bundle approval is safe only if the backend binds it to the complete immutable set of exact child actions. It must not become a general permission to install arbitrary or subsequently modified packages.

## 3. Bundle review and exact approval binding

The backend constructs the review snapshot. The approval digest MUST bind at minimum:
- authenticated owner/session reference and server-generated bundle ID;
- immutable bundle revision and contract/policy version;
- exact included/excluded item set;
- for every included executable item: backend-resolved source, canonical package ID, exact version, architecture, scope, installer/manifest evidence digest, publisher evidence and verification result, and release-authorization reference/state;
- dependency edges and backend-computed deterministic topological order;
- serial execution policy and continue-on-independent-failure policy;
- approval expiry, one-use nonce/reservation identity, and relevant capability identity.

The review UI must show all package names, exact IDs, versions, publishers/trust status, architecture, scope, dependency relationships, exclusions, and any limitations before the user approves.

Any mutation to any bound field creates a new bundle revision and invalidates the prior review digest and unconsumed approval. A stale, expired, replayed, mismatched, cross-owner, or already-consumed approval fails closed.

### One TOTP, multiple exact child actions

The user completes one TOTP challenge for the exact bundle digest. The backend then records a one-use bundle authorization. This authorization is not a reusable bearer token and is never exposed to the browser.

Before dispatching each child, the backend must:
1. confirm the bundle authorization remains valid and is not revoked/consumed inconsistently;
2. verify the child's immutable item digest is a member of the approved bundle digest;
3. revalidate the existing P6-609-C package-specific release authorization, Publisher Trust, exact version/source/architecture/scope, and all existing install preconditions;
4. atomically create exactly one child reservation/job bound to the bundle authorization, item digest, and idempotency key;
5. ensure the same child cannot be reserved or dispatched twice.

The bundle authorization may authorize only the exact child actions enumerated in its digest. It cannot authorize additions, substitutions, version changes, source changes, changed scopes, or new items. A child-level dispatch record remains one-use and independently auditable even though the user entered TOTP only once.

Existing single-item `software.install` approval semantics remain unchanged. Bundle authorization must use a distinct, explicitly reviewed backend capability and must not weaken the single-item approval endpoint.

## 4. Eligibility and dependency behavior

- Only included, READY, policy-permitted WinGet items may be approved for execution.
- Unresolved, BLOCKED, excluded, informational-only secondary-source, or unsupported items cannot be dispatched.
- Backend validates dependency references, rejects cycles/missing/self/duplicate edges, and computes deterministic topological order.
- Process one child at a time; no parallel dispatch.
- An item is eligible only after every dependency is independently verified SUCCEEDED.
- If a dependency is FAILED, UNKNOWN, BLOCKED, CANCELLED, or otherwise not verified SUCCEEDED, mark the dependent item BLOCKED_DEPENDENCY with a normalized reason and do not dispatch it.
- Continue with later items that are independent of failed/unknown branches.
- A failed/unknown item does not invalidate the already-approved exact actions of unrelated items in the same immutable bundle, provided the bundle authorization and each child's evidence/preconditions remain valid.
- If evidence expires, policy changes, release authorization is revoked, the bundle authorization is invalidated, or storage/audit state becomes uncertain, stop dispatching affected/not-yet-started children and mark them BLOCKED or UNKNOWN as appropriate. Continue only when the backend can prove the remaining child is still covered by the exact approval and current gates.

## 5. Child outcome policy

| Child outcome | Next action |
|---|---|
| SUCCEEDED (independently verified) | Continue to next eligible item; unlock dependents |
| FAILED (definitive) | Record failure; block dependents; continue independent items |
| UNKNOWN (ambiguous outcome) | Record UNKNOWN; do not retry; block dependents; continue independent items |
| REBOOT_REQUIRED | Pause this bundle pending reboot and post-reboot verification; do not dispatch another child until resolved |
| BLOCKED / precondition failure | Do not dispatch; block dependents; continue independent items |
| CANCELLED | No automatic retry; block dependents; continue independent items only if cancellation was a confirmed pre-dispatch item cancellation and bundle authorization remains valid |

UNKNOWN is not treated as success. Continuing is permitted only for independent branches; it must never cause a dependent child to run on the assumption that the dependency succeeded.

## 6. Bundle terminal states and aggregation

The backend derives aggregate state from all included child states; the frontend never calculates the authoritative state.

- `SUCCEEDED`: every included executable item is independently verified SUCCEEDED.
- `COMPLETED_WITH_FAILURES`: processing is complete; at least one child FAILED or BLOCKED_DEPENDENCY; no child is UNKNOWN or awaiting reconciliation.
- `COMPLETED_WITH_UNKNOWN`: processing of all eligible independent items is complete and at least one child remains UNKNOWN. This takes precedence over COMPLETED_WITH_FAILURES when both are present.
- `FAILED`: no included executable item succeeded and all attempted items failed definitively, with no UNKNOWN. Use only when no unresolved/blocked dependency makes the result partial.
- `BLOCKED`: no further child can safely be dispatched because bundle-level authorization, policy, evidence, storage, or audit preconditions failed.
- `PAUSED_REBOOT`: a child requires reboot and must be verified before progression.

The summary must show counts and per-item details: succeeded, failed, unknown, blocked by dependency, not attempted, and excluded. Do not report a single generic failure that hides successful items.

## 7. Safety, privacy, and compatibility invariants

- No child dispatch before the user approves the exact immutable bundle revision with TOTP.
- Browser state, Gemini output, display names, and client IDs are never authorization authorities.
- One bundle approval cannot be replayed, transferred to another owner, extended to changed items, or used after expiry/revocation.
- Exactly one active child dispatch per bundle; global worker concurrency limits remain unchanged.
- No automatic retry, rollback, uninstall, or elevation.
- Keep existing P6-609-C package-specific release authorization, Publisher Trust, fixed WinGet adapter, process containment, and post-install verification.
- Do not change the existing single-item install flow.
- No raw prompts/responses, TOTP, approval secrets, command lines, installer output, or sensitive paths in diagnostics.
- Do not add persistence or schema changes until the existing P6-601 storage/review gate has an explicit disposition.

## 8. Required verification plan before any runtime implementation

Positive:
- One TOTP authorizes the exact immutable bundle and sequentially dispatches each eligible child once.
- Successful dependency unlocks its dependent.
- Independent branches proceed after a different branch returns FAILED or UNKNOWN.
- Parent aggregate correctly reports all-success, mixed failure, mixed unknown, and no-success outcomes.

Negative / abuse:
- No TOTP, wrong TOTP, expired/replayed challenge, cross-owner approval, changed digest, changed item/version/scope/source/dependency, revoked release authorization, or stale publisher evidence => zero child dispatches.
- Forged browser bundle/item IDs or client-supplied outcomes => rejected; zero dispatches.
- Duplicate/double-click/concurrent confirmation => at most one bundle authorization and one child reservation per item.
- FAILED/UNKNOWN dependency => dependent blocked; spy proves zero dispatch for dependent; unrelated child still proceeds.
- UNKNOWN child is never retried.
- Worker/storage/audit uncertainty => no new dispatch until reconciled.
- Existing single-item approval behavior remains unchanged.

All tests use synthetic fixtures, fake workers, spy handlers, and isolated temporary storage. No live PC test is permitted by this document.

## 9. Explicit gates and current disposition

This document authorizes design clarification only. Before runtime code or persistent schema changes:
1. reconcile/update P6-612-A/C/D contracts and API/state models to this decision;
2. produce a task-specific threat model and test-impact map;
3. obtain the required independent security review and explicit disposition of the P6-601 persistent-storage review gate;
4. obtain separate Product Owner authorization for bounded runtime implementation;
5. keep real execution disabled until every applicable capability/release gate and separate enablement approval is satisfied.

No A4 review is claimed. No runtime implementation, live install, PR merge, or capability enablement is authorized here.
