# P6-612-C — Multi-Program Bundle Orchestration Contract

- **Status:** Reconciled design contract proposal; runtime capability and execution remain separately gated
- **Parent contract:** P6-612-A, Product Owner accepted 2026-12-03
- **Predecessor:** P6-612-B Setup List & Plan Review (PR #178; CI passed on `92809beae98e5639afc1502ad3e97109d276aa28`; PR remains Draft and unmerged)
- **Branch:** `docs/P6-612-C-bundle-orchestration-contract`
- **Base:** P6-612-B branch `feat/P6-612-B-setup-list-plan-review`
- **Existing install capability:** P6-609-C / PR #170 and hardening PR #171 are merged; they do not authorize a multi-program bundle capability or a live install by themselves.
- **Scope:** Backend-owned orchestration contract for a bounded bundle of individually resolved WinGet items covered by one exact immutable bundle approval.
- **No-go:** Runtime implementation before independent security/storage gates, automatic install on bundle creation, parallel dispatch, new package sources, arbitrary command execution, automatic retry/rollback, or live PC testing.

## 1. Purpose

Turn the read-only Setup List from P6-612-B into a backend-controlled workflow that can execute a user-reviewed multi-program plan without weakening the existing single-item `software.install` security boundary.

A bundle is a parent workflow record. Each included package remains a separate child install action and must independently pass the existing package discovery, Publisher Trust, exact-action TOTP, durable reservation, fixed WinGet worker, and post-install verification path.

The bundle must not become a new installer, a second approval system, or a way to inherit one item's approval across other items.

## 2. Source-of-truth and prerequisites

1. P6-612-A defines backend-owned identities, exact review binding, dependency validation, partial outcomes, and UNKNOWN reconciliation.
2. P6-612-B supplies the UI's proposed rows and exact WinGet discovery results. Browser row keys are presentation-only.
3. The existing P6-609-C implementation is the only execution adapter in this contract: existing `software.install` proposal/evidence/approval/reservation/worker path. Scoop and npm remain informational and non-executable.
4. Existing Background Job Architecture permits minimal operational Job data, but requires local ACL/integrity, retention, recovery, and independent review of any new persistent schema before runtime enablement.
5. The current repository's `docs/PHASE-6.md` and README had stale PR #170/#171 status at the time this draft was prepared. GitHub reports #170 merged on 2026-11-29 and #171 merged on 2026-11-23. This draft corrects those statements in the same branch; it does not change capability authorization.
6. This document does not resolve or waive the existing P6-601 review gate for any new durable schema. No runtime schema or capability is enabled by this documentation PR.

## 3. Explicit scope and non-goals

### In scope for a future, separately authorized runtime implementation

- Backend-generated bundle and item identities.
- Immutable bundle revision and canonical review digest.
- Backend validation of package identity, exact version, architecture, scope, source, Publisher Trust evidence, and readiness for every included item.
- A bounded dependency DAG, with backend validation and deterministic topological order.
- One child item at a time, in dependency order.
- One bundle-wide exact-digest TOTP approval followed by per-child membership/evidence/release revalidation, one-use durable child reservation, fixed worker dispatch, and post-install verification.
- Durable parent/child lifecycle aggregation and safe restart reconciliation.
- Owner-bound read-only bundle status.

### Explicitly out of scope

- Approval inheritance outside the exact immutable bundle digest, reusable bearer authorization, or pre-queueing all child installs.
- Parallel installs or increasing the existing worker's concurrency.
- Scoop, npm, Chocolatey, CDN, arbitrary URLs, third-party sources, or any new source adapter.
- Arbitrary shell, PowerShell, CMD, BAT, scripts, dynamic imports, eval, model-selected handlers, or user/model-selected executable paths.
- Automatic elevation, administrator helper, uninstall, rollback, or cleanup after partial install.
- Automatic retry of FAILED or UNKNOWN children.
- Scheduling, recurring jobs, remote agents, LAN access, cloud control plane, or external notification providers.
- Persisting chat history, prompts, raw Gemini responses, secrets, tokens, TOTP codes, raw installer output, or unrestricted machine inventory.
- Any change to the existing single-item `software.install` authorization semantics.

## 4. Trust boundaries and canonical bundle

### Untrusted inputs

Gemini output and the browser may supply display names, requested versions, purpose text, and user-selected dependency intent. They MUST NOT supply authoritative package IDs, source authority, URLs, hashes, publisher/certificate identity, evidence IDs, bundle/item IDs, execution order, handler IDs, approvals, reservations, job IDs, or outcomes.

The backend MUST reconstruct each child from validated P6-612-B selections and fresh backend discovery. It MUST revalidate evidence at proposal creation and again at approval/worker boundaries.

### Backend-owned bundle record (design shape only)

```json
{
  "contract_version": "1.0",
  "bundle_id": "server-generated-opaque-id",
  "owner_id": "authenticated-owner-reference",
  "revision": 1,
  "environment": {
    "name": "Java Developer",
    "purpose": "Build and test Java applications"
  },
  "items": [
    {
      "item_id": "server-generated-opaque-id",
      "package_identity": {
        "source": "winget-community-repository",
        "package_id": "backend-resolved-package-id"
      },
      "resolved_version": "backend-resolved-version",
      "architecture": "x64",
      "scope": "user",
      "evidence_digest": "backend-computed-digest",
      "depends_on": [],
      "readiness": "READY",
      "approval_state": "NOT_REQUESTED",
      "child_plan_id": null,
      "reservation_id": null,
      "outcome": "NOT_STARTED"
    }
  ],
  "topological_order": ["server-item-id"],
  "review_digest": "backend-computed-digest",
  "bundle_state": "REVIEW_REQUIRED"
}
```

This is not a proposed client payload or a current API schema. All IDs, digests, evidence, state transitions, and execution order are created or verified by the backend. The backend rejects unknown fields and inconsistent state.

### Bounds and graph validation

- 2–20 included items, matching the upstream contract.
- Unique item IDs and canonical package identity/version pairs; duplicates require explicit user resolution.
- Each dependency points to another included item in the same immutable revision.
- Reject missing references, self-edges, duplicate edges, excluded dependencies, and cycles.
- User-entered dependency intent is untrusted until backend validation; model-suggested order is never authoritative.
- Backend computes deterministic topological order. Stable tie-break: original backend-assigned item sequence, not Gemini order.
- Only READY WinGet items may enter execution. A blocked, unresolved, secondary-source, or excluded item cannot be queued.

## 5. Bundle approval and dispatch protocol

### One approval for the exact immutable bundle

1. The backend reconstructs the bundle exclusively from backend-resolved child plans and current discovery/evidence. Gemini output and browser state remain suggestions, never authority.
2. The backend canonicalizes and hashes the exact bundle revision: owner/session, included/excluded set, item IDs, package/source/version/architecture/scope, publisher and release evidence references/digests/expiry, dependency edges, deterministic execution order, and execution policy.
3. The backend creates one expiring, one-use TOTP challenge bound to that digest and owner/session. Confirmation consumes the challenge atomically and creates a backend-only bundle authorization. The authorization secret is never returned to the browser.
4. Any edit to an included item, dependency, version, source, architecture, scope, trust/release evidence, or execution policy creates a new revision and invalidates the prior review digest and any unconsumed authorization.
5. Existing single-item `software.install` approval semantics remain unchanged. Bundle authorization is a distinct capability and cannot be implemented by synthesizing a one-package plan or weakening the existing endpoint.

### Per-child dispatch gate

Before each child dispatch, the backend MUST:
- prove the bundle authorization is valid, unexpired, unrevoked, and bound to the authenticated owner/session;
- prove the child's immutable digest is a member of the approved bundle digest;
- revalidate current P6-609-C package-specific release authorization, Publisher Trust, exact package/version/source/architecture/scope, evidence freshness, and every install precondition;
- prove every dependency is independently verified SUCCEEDED;
- atomically create exactly one child reservation/job bound to bundle authorization, item digest, and idempotency key;
- prevent duplicate reservation or dispatch for that child.

The child still executes only through the existing fixed WinGet worker and its post-install verification. No child is pre-queued. Exactly one child may be active per bundle.

### Continue-on-independent-outcome policy

- Process one child at a time in deterministic topological order; never parallelize.
- SUCCEEDED (independently verified): record evidence and make eligible dependents available.
- FAILED: record definitive failure, mark dependent descendants `BLOCKED_DEPENDENCY`, then continue with the next independent eligible item.
- UNKNOWN: record UNKNOWN, never retry, mark dependent descendants `BLOCKED_DEPENDENCY`, then continue with the next independent eligible item only if bundle authorization, storage, audit, policy, and remaining evidence are still provably valid.
- BLOCKED/precondition failure: do not dispatch; block dependents and continue independent eligible branches.
- REBOOT_REQUIRED: pause the entire bundle until post-reboot verification resolves that child; do not dispatch another child while paused.
- CANCELLED: no retry; block dependents; continue independent children only if cancellation is confirmed pre-dispatch and bundle authorization remains valid.
- Any bundle-level authorization, policy, evidence, storage, or audit uncertainty stops all not-yet-started dispatches and marks them BLOCKED/UNKNOWN as appropriate.

No automatic retry, rollback, uninstall, or elevation is permitted. A failed/unknown child never becomes success by timeout, process exit code, or frontend inference.

## 6. Digest, mutation, and approval invalidation

The immutable bundle review digest MUST bind:
- contract version, bundle ID, owner, revision, and environment summary;
- every included item ID and canonical package identity;
- source, exact resolved version, architecture, scope, and evidence digests;
- publisher verification status and evidence expiry;
- dependency edges and computed topological order;
- the exact execution policy: serial dispatch, continue independent branches after FAILED/UNKNOWN, block dependents unless independently verified SUCCEEDED, and pause on REBOOT_REQUIRED.

Any edit to an included item, dependency, source, version, architecture, scope, evidence, or execution policy creates a new revision and digest. All unconsumed approvals and child plans for the old revision are revoked/invalidated. A child already durably queued or started cannot be rewritten; the old bundle is frozen and its actual outcome must be reconciled. The user must create a new bundle revision for remaining work.

The backend must compare digests using constant-time comparison where appropriate and reject stale, expired, replayed, or mismatched revisions.

## 7. Persistence and transaction boundaries

The design reuses the existing local SQLite approval/reservation store and operational job retention boundary; it does not introduce a second database, cloud service, or new data destination.

A future implementation is expected to add the minimum parent/child bundle records to the existing protected store. Proposed logical records:
- `bundle_runs`: bundle ID, owner/session binding, immutable revision, review digest, state, timestamps, and current item pointer.
- `bundle_items`: bundle/item IDs, immutable item digest, dependency references, child plan/reservation references, item state, normalized outcome, and timestamps.
- Append-only bundle lifecycle events with bounded allowlisted event codes.

Required atomic boundaries:
1. Create bundle + all items + dependency graph + review digest in one transaction.
2. Create/associate a child proposal without dispatch.
3. On exact TOTP confirmation, reserve the one-use approval, create exactly one child job, and transition exactly one bundle item to QUEUED atomically. If any write fails, roll back the whole transaction.
4. Worker claim consumes the existing reservation and records STARTING/claimed state using existing atomic semantics; bundle child state must not claim RUNNING before the worker claim is proven.
5. Child terminal outcome and parent aggregate transition are committed atomically or are recoverable by deterministic reconciliation from the durable child job record.
6. On crash or ambiguous commit, query by owner + bundle/item + idempotency key. Never create a second child reservation based on a timeout.

No new table, field, ACL, retention, or recovery behavior may be runtime-enabled until the existing P6-601 persistence review gate is satisfied. This draft does not create a separate A4 task; it records the existing gate as a release blocker pending an explicit disposition for the bundle-schema delta.

## 8. Lifecycle model

### Bundle states

- DRAFT — being assembled; no immutable review digest.
- REVIEW_REQUIRED — all included items resolved and ready for exact review.
- AWAITING_BUNDLE_APPROVAL — exact immutable bundle revision awaits one TOTP challenge.
- APPROVED — one valid one-use authorization is bound to the exact bundle digest; no child is implied queued.
- RUNNING — one child is claimed/running/verifying.
- PAUSED_REBOOT — a child requires reboot and final verification.
- SUCCEEDED — every included executable child is independently verified SUCCEEDED.
- COMPLETED_WITH_FAILURES — eligible independent processing is complete; at least one child FAILED or BLOCKED_DEPENDENCY and no child remains UNKNOWN.
- COMPLETED_WITH_UNKNOWN — eligible independent processing is complete and at least one child remains UNKNOWN; this takes precedence over COMPLETED_WITH_FAILURES.
- FAILED — no included executable child succeeded and all attempted children failed definitively, with no UNKNOWN.
- BLOCKED — validation, policy, evidence, authorization, storage, or audit precondition prevents further safe dispatch.
- CANCELLED — only a not-yet-started bundle was cancelled. Active child cancellation is not exposed by this phase.

### Child states

PROPOSED, RESOLVING, READY, BLOCKED, EXCLUDED, QUEUED, CLAIMED, RUNNING, VERIFYING, REBOOT_REQUIRED, SUCCEEDED, FAILED, UNKNOWN, BLOCKED_DEPENDENCY.

Bundle approval is a parent-level state. Child dispatch eligibility is derived from exact bundle authorization membership and current per-child evidence checks; there is no separate child TOTP.

Readiness, bundle approval, queue state, and execution outcome remain distinct dimensions. READY is not approved; APPROVED is not queued; queued is not running; a process exit code is not verified success.

## 9. API surface — design proposal, not current routes

- `POST /api/software/install/bundles` — validate and persist a backend-owned immutable bundle revision; no approval or dispatch.
- `GET /api/software/install/bundles/{bundle_id}` — owner-bound read-only summary.
- `POST /api/software/install/bundles/{bundle_id}/approval` — create one expiring TOTP challenge bound to the exact immutable bundle digest.
- `POST /api/software/install/bundles/{bundle_id}/approval/confirm` — consume that one challenge and create one backend-only bundle authorization; no child is pre-queued.
- `POST /api/software/install/bundles/{bundle_id}/advance` — atomically dispatch at most the next eligible child after membership, evidence, dependency, and idempotency checks; never bypasses the fixed worker.
- `GET /api/software/install/bundles/{bundle_id}/events` — bounded owner-bound lifecycle events, read-only.

Existing single-item `POST /api/plans/{plan_id}/software-approval` and `/confirm` remain unchanged for single-item installs. Bundle endpoints must not route through a synthetic one-package approval or weaken the existing contract.

Every route must enforce existing loopback, Host/Origin, local-token, Google OAuth/session, and authenticator requirements. Unknown or cross-owner IDs return non-enumerable not-found behavior. No client-supplied ID is used as a filesystem path or handler selector.

## 10. Compatibility and explicit non-goals

- The existing single-item `software.install` path, approval digest, TOTP, durable reservation, release authorization, worker adapter, and post-install verification remain unchanged except for a narrowly tested optional bundle correlation binding.
- A single install request does not become a bundle.
- Existing P6-612-B review-only state never implies approval.
- Existing `/api/software/install/jobs` remains read-only; bundle status does not trigger worker execution.
- No cancellation of active child, parallelism, retry, rollback, or package source expansion is introduced.
- P6-612-D remains responsible for the full parent/child Job Monitor experience.

## 11. Acceptance criteria for future runtime implementation

- [ ] Bundle/item IDs are generated and validated by the backend.
- [ ] 0/1/2/20/21 item boundary tests; malformed and unknown fields fail closed.
- [ ] Dependency tests cover valid DAG, missing/self/duplicate/cyclic edges, excluded dependencies, and deterministic order.
- [ ] Bundle digest changes on every security-relevant field, dependency, owner/session, and execution-policy mutation.
- [ ] Exactly one bundle-wide TOTP challenge is bound to the immutable digest; one-use owner/session binding and replay protection are enforced.
- [ ] Every child is revalidated against bundle membership, exact P6-609-C release authorization, Publisher Trust, and current evidence before dispatch.
- [ ] Denied, stale, expired, replayed, mismatched, cross-owner, or changed-digest requests cause zero worker calls.
- [ ] Double submit and concurrent confirmation create at most one bundle authorization and one child reservation per item.
- [ ] Only one child is dispatched at a time; worker cannot run dependent children early.
- [ ] FAILED/UNKNOWN block dependent descendants while independent eligible items continue; UNKNOWN is never retried.
- [ ] REBOOT_REQUIRED pauses the bundle until post-reboot verification.
- [ ] Parent aggregate state is backend-derived and accurately distinguishes all-success, definitive failures, UNKNOWN, BLOCKED, and reboot pause.
- [ ] Crash injection at every transaction boundary proves atomicity or safe UNKNOWN reconciliation.
- [ ] No automatic retry or rollback; no active cancellation unless separately designed and authorized.
- [ ] No secrets, prompts, raw provider JSON, TOTP, tokens, or raw installer output in logs.
- [ ] Existing single-install tests and exact approval behavior remain unchanged.
- [ ] Required local checks and all applicable CI workflows pass on the exact HEAD.
- [ ] Independent security review and P6-601 storage review are complete before runtime implementation/enablement as required by PHASE-6.
- [ ] Separate Product Owner approval explicitly authorizes bounded runtime implementation and later enablement; phase continuation alone is insufficient.

## 12. Deferred stages

- P6-612-D: Parent/child Job Monitor, event timeline, progress, partial outcome and reconciliation UX.
- Any new package source or capability.
- Active cancellation, retry, rollback, parallel dispatch, recurring schedules, and environment mutation beyond approved WinGet install items.
