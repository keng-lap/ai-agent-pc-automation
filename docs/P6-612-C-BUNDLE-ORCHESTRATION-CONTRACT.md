# P6-612-C — Multi-Program Bundle Orchestration Contract

- **Status:** Draft design proposal; not runtime authorization
- **Parent contract:** P6-612-A, Product Owner accepted 2026-12-03
- **Predecessor:** P6-612-B Setup List & Plan Review (PR #178; CI passed on `92809beae98e5639afc1502ad3e97109d276aa28`; PR remains Draft and unmerged)
- **Branch:** `docs/P6-612-C-bundle-orchestration-contract`
- **Base:** P6-612-B branch `feat/P6-612-B-setup-list-plan-review`
- **Existing install capability:** P6-609-C / PR #170 and hardening PR #171 are merged; they do not authorize a multi-program bundle capability or a live install by themselves.
- **Scope:** Backend-owned orchestration contract for a bounded bundle of individually resolved and individually approved WinGet install items.
- **No-go:** Runtime implementation, batch/blanket approval, automatic install on bundle creation, parallel dispatch, new package sources, arbitrary command execution, automatic retry/rollback, or live PC testing.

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
- Independent per-item proposal, evidence verification, exact-action TOTP, one-use durable reservation, fixed worker dispatch, and post-install verification.
- Durable parent/child lifecycle aggregation and safe restart reconciliation.
- Owner-bound read-only bundle status.

### Explicitly out of scope

- A single TOTP or approval covering the entire bundle.
- Auto-approval, approval inheritance, or pre-queueing all child installs.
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

## 5. Approval and dispatch protocol

### Per-item exact authorization

For every included child:

1. Backend creates or revalidates one exact `software.install` proposal using the existing P6-609-C discovery and evidence path.
2. Backend binds the child to its bundle ID, immutable bundle revision digest, item ID, exact plan digest, package ID, version, source, architecture, scope, installer evidence, and publisher evidence.
3. User reviews that exact child action and completes the existing exact-action TOTP step-up for that item.
4. Only a successful confirmation may create one durable reservation and one child install job.
5. The existing fixed WinGet worker performs the action and independently verifies the exact package/version.
6. The orchestrator observes the terminal child outcome. Only SUCCEEDED unlocks dependent items.

A user action labelled “Run next item” may begin the approval flow for one eligible item; it MUST NOT approve or queue the remaining bundle. TOTP is required separately for each child.

### No pre-queueing

The backend MUST NOT create reservations for every item at bundle start. The next child may become approval-eligible only after all of its dependencies are verified SUCCEEDED and no earlier child is active. This prevents the existing worker from claiming multiple queued jobs out of dependency order.

### Fail-stop default

- The bundle executes serially, one child at a time.
- A definitive FAILED child stops further automatic progression. Independent and dependent items remain NOT_STARTED/BLOCKED until the user reviews a new plan or explicitly resumes under a separately approved policy.
- An UNKNOWN child stops the bundle. It cannot be retried or bypassed.
- REBOOT_REQUIRED pauses progression until restart and exact post-condition verification establish SUCCEEDED.
- A child that succeeds remains succeeded even if a later child fails. No automatic rollback or uninstall is attempted.
- Bundle SUCCEEDED requires every included item to be independently verified SUCCEEDED. Excluded items are not included in that success calculation and remain visible.

## 6. Digest, mutation, and approval invalidation

The immutable bundle review digest MUST bind:
- contract version, bundle ID, owner, revision, and environment summary;
- every included item ID and canonical package identity;
- source, exact resolved version, architecture, scope, and evidence digests;
- publisher verification status and evidence expiry;
- dependency edges and computed topological order;
- the exact execution policy and serial fail-stop behavior.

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
- AWAITING_ITEM_APPROVAL — one eligible child is presented for its own approval.
- RUNNING — one child is claimed/running/verifying.
- PAUSED_REBOOT — a child requires reboot and final verification.
- PARTIAL — one or more children succeeded but the bundle stopped before all included items succeeded.
- SUCCEEDED — every included child is independently verified SUCCEEDED.
- FAILED — a child failed definitively and fail-stop policy stopped progression.
- UNKNOWN — a child's outcome or durable state cannot be established.
- BLOCKED — validation, policy, evidence, dependency, or storage precondition failed.
- CANCELLED — only a not-yet-started bundle was cancelled. Active child cancellation is not exposed by this phase.

### Child states

PROPOSED, RESOLVING, READY, BLOCKED, EXCLUDED, AWAITING_APPROVAL, QUEUED, CLAIMED, RUNNING, VERIFYING, REBOOT_REQUIRED, SUCCEEDED, FAILED, UNKNOWN, BLOCKED_BY_DEPENDENCY.

Readiness, approval, queue state, and execution outcome remain distinct dimensions. READY is not approved; approved is not executed; a process exit code is not verified success.

## 9. API surface — design proposal, not current routes

- `POST /api/software/install/bundles` — validate and persist a backend-owned immutable bundle revision; no approval or dispatch.
- `GET /api/software/install/bundles/{bundle_id}` — owner-bound read-only summary.
- `POST /api/software/install/bundles/{bundle_id}/items/{item_id}/proposal` — create/revalidate one exact child proposal; no queue.
- Existing `POST /api/plans/{plan_id}/software-approval` and `/confirm` remain the only exact per-item approval mechanism, extended only with backend-resolved bundle context.
- `POST /api/software/install/bundles/{bundle_id}/items/{item_id}/advance` — optional local orchestration command that can expose the next eligible item for review; it must never bypass per-item approval.
- `GET /api/software/install/bundles/{bundle_id}/events` — bounded owner-bound lifecycle events, read-only.

Every route must enforce the existing loopback, Host/Origin, local token, Google OAuth/session, and authenticator requirements. Unknown or cross-owner IDs return non-enumerable not-found behavior. No client-supplied ID is used as a filesystem path or handler selector.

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
- [ ] Bundle digest changes on every security-relevant field or dependency mutation.
- [ ] Per-item exact-action TOTP is required; no bundle-wide approval exists.
- [ ] Denied, stale, expired, replayed, mismatched, or cross-owner requests cause zero worker calls.
- [ ] Double submit and concurrent approval create at most one reservation/job per child.
- [ ] Only one eligible child is queued; worker cannot run dependent children early.
- [ ] Failed/UNKNOWN/reboot-required outcomes stop progression correctly.
- [ ] Parent success requires all included children independently verified SUCCEEDED.
- [ ] Crash injection at every transaction boundary proves atomicity or safe UNKNOWN reconciliation.
- [ ] No automatic retry or rollback; no active cancellation unless separately designed and authorized.
- [ ] No secrets, prompts, raw provider JSON, TOTP, tokens, or raw installer output in logs.
- [ ] Existing single-install tests and exact approval behavior remain unchanged.
- [ ] Required local checks and all applicable CI workflows pass on the exact HEAD.
- [ ] Separate Product Owner approval explicitly authorizes bounded runtime implementation and later enablement; phase continuation alone is insufficient.

## 12. Deferred stages

- P6-612-D: Parent/child Job Monitor, event timeline, progress, partial outcome and reconciliation UX.
- Any new package source or capability.
- Active cancellation, retry, rollback, parallel dispatch, recurring schedules, and environment mutation beyond approved WinGet install items.
