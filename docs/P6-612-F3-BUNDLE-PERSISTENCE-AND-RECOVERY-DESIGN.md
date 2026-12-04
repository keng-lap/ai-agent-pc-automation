# P6-612-F3 — Bundle Persistence and Restart-Recovery Design

- **Status:** Design baseline; bounded P6-612 F4–F7 implementation is authorized under the scoped Product Owner review exception. This document remains a design record, not independent review evidence.
- **Parent:** P6-612-F2 model/DAG specification branch `docs/P6-612-F2-bundle-model-dag-spec`
- **Scope:** Define the minimum local parent/child operational records, atomic transaction boundaries, retention, integrity, and crash-recovery behavior for independent review.
- **Non-goals:** No database migration, table/column creation, code, queue, worker, approval API, UI, or live PC operation.

## 1. Existing approved storage boundary

P6-601 already permits minimal local operational Job data, including job definitions/runs, owner and approval references, lifecycle state, normalized result, worker lease/claim metadata, bounded redacted logs, and append-only events. It explicitly excludes chat history, prompts/responses, secrets, raw model output, command lines, and unrestricted machine inventory.

P6-601 requires restrictive Windows ACLs, integrity checks, atomic transactions, conservative retention, separation of the security audit ledger from user-visible history, and independent review of the exact schema, ACL, integrity, retention, deletion, corruption, backup, and recovery behavior before runtime enablement.

The bundle feature must reuse the existing protected local SQLite operational store and transaction boundary. It must not add a second database, cloud service, storage location, or broader data category.

## 2. Minimum proposed logical records

The following is a review proposal, not a migration script or approved physical schema.

### 2.1 `bundle_runs` — parent projection

| Field | Purpose |
|---|---|
| `bundle_id` | Backend-generated primary key |
| `owner_reference` | Authenticated owner reference; never a browser-supplied identity |
| `session_binding_digest` | Non-secret binding to the authenticated session context |
| `revision` | Monotonic immutable revision number |
| `bundle_digest` | SHA-256 digest of the canonical immutable revision |
| `policy_id` | Fixed policy identifier, initially `continue-independent-v1` |
| `state` / `state_version` | Backend-derived aggregate projection and optimistic concurrency version |
| `created_at` / `updated_at` | UTC timestamps |
| `current_item_id` | Optional pointer to the single active child; not a dispatch authority |

The parent state is a cached projection. Child records and authoritative child Job Runs remain the source of truth. A projection mismatch must fail closed and be rebuilt or marked UNKNOWN; it must never be repaired from browser state.

### 2.2 `bundle_items` — child binding

| Field | Purpose |
|---|---|
| `bundle_id`, `item_id` | Composite identity and parent relation |
| `ordinal` | Stable backend sequence |
| `included` | Included/excluded decision bound by the revision digest |
| `child_plan_id`, `child_plan_digest` | Exact existing P6-609-C child plan reference and digest |
| `dependency_ids` | Validated same-bundle references or normalized edge rows |
| `readiness` | Backend-derived readiness |
| `child_run_id` | Nullable unique reference to the existing operational `job_runs.run_id` |
| `outcome` / `state_version` | Backend projection of the child Job Run outcome |
| `created_at` / `updated_at` | UTC timestamps |

Enforce unique `(bundle_id, item_id)`, unique non-null `child_run_id`, foreign-key integrity, and one child run per included item. If normalized dependency rows are used, enforce unique `(bundle_id, item_id, dependency_item_id)` and same-bundle foreign keys.

A child Job Run must retain the existing single-item exact action/evidence digest. The parent/child link is correlation only; it cannot change the child package identity, approval semantics, or fixed worker handler.

### 2.3 `bundle_approvals` — one bundle-level authorization

| Field | Purpose |
|---|---|
| `approval_id` | Backend-generated opaque identifier |
| `bundle_id`, `revision`, `bundle_digest` | Exact parent revision binding |
| `owner_reference`, `session_binding_digest` | Owner/session binding |
| `challenge_id` | Reference to the one challenge; no OTP value |
| `issued_at`, `expires_at` | UTC validity window |
| `consumed_at`, `consumed_by` | Atomic one-use consumption evidence |
| `revoked_at`, `revocation_reason` | Explicit invalidation evidence |

Never persist TOTP values, seeds, QR/provisioning data, access tokens, bearer authorization secrets, or challenge response material. Persist only the minimum opaque challenge/approval reference and lifecycle evidence needed to prevent replay. The precise challenge mechanism must reuse the approved authenticator boundary without changing existing single-item approval behavior.

Unique constraints must prevent more than one active unconsumed authorization for the same bundle revision and prevent duplicate consumption. A changed bundle revision cannot inherit an old approval.

### 2.4 `bundle_events` — bounded operational timeline

- Bundle ID, monotonically increasing per-bundle sequence, UTC timestamp, fixed event code, normalized severity, optional item reference, bounded safe reason code, and state version.
- Append-only from application APIs.
- No raw installer output, command lines, prompt/provider content, TOTP, tokens, sensitive local paths, or unrestricted machine inventory.
- Security audit ledger remains logically distinct and mandatory for side effects.

## 3. Transaction and consistency boundaries

All records must be committed through the existing single-writer transactional SQLite boundary. If the existing code cannot provide one transaction spanning parent, child, approval, child Job Run, and mandatory audit, implementation must stop rather than emulate atomicity with independent commits.

### T1 — Create immutable bundle revision

One transaction:
1. Revalidate authenticated owner/session and every child plan/evidence reference.
2. Insert parent revision, all included/excluded child rows, dependency edges, canonical digest, and initial events.
3. Enforce all unique/FK/size/state constraints.
4. Commit all or roll back all.

### T2 — Create and confirm bundle challenge

Challenge creation records one expiring challenge bound to the exact owner/session/revision/digest. Confirmation must atomically:
1. verify challenge identity, TOTP result, owner/session, exact digest, expiry, and unconsumed state;
2. consume the challenge exactly once;
3. create one bundle authorization row;
4. update the parent projection and append the approval event.

A wrong, expired, stale, replayed, cross-owner, or concurrent confirmation must not create an authorization or child Job Run. If mandatory audit persistence fails, the transaction rolls back and no dispatch can occur.

### T3 — Reserve exactly one child Job Run

For the next eligible child only, one transaction:
1. verify the bundle authorization remains valid and bound to this exact child digest;
2. verify all dependencies are independently verified SUCCEEDED;
3. verify the child has no prior reservation or Job Run;
4. revalidate exact P6-609-C release authorization, Publisher Trust, evidence freshness, policy, and install preconditions;
5. reserve the child action, insert exactly one existing-format Job Run with unique idempotency key and bundle correlation, link `child_run_id`, update the parent/child projection, and append mandatory audit/bundle events.

If any write fails, roll back the complete transaction. Duplicate idempotency requests return the same existing child run and never create a second one.

### T4 — Existing worker claim boundary

The existing worker claim remains authoritative for child execution. It must consume the existing child reservation and transition the child Job Run to STARTING atomically with lease generation and mandatory audit, before process creation. The bundle coordinator cannot mark a child RUNNING based only on a queued record or API response.

### T5 — Child terminal outcome and parent projection

Commit the child Job Run terminal state, child bundle projection, parent aggregate projection, and bundle event in one transaction, or define a deterministic reconciliation procedure that rebuilds the projection from authoritative Job Run and audit records. If the outcome or commit boundary is ambiguous, mark UNKNOWN/BLOCKED and do not create another child run.

## 4. Restart and crash recovery

| Recovered condition | Required action |
|---|---|
| Bundle exists, no approval | Remain REVIEW_REQUIRED/AWAITING_BUNDLE_APPROVAL; no dispatch |
| Valid approval, no child reserved | Revalidate authorization, current evidence and policy before exposing the next eligible child |
| Child durably QUEUED, worker never claimed, no lease/process evidence | Revalidate the exact child and reservation; allow the existing queue/worker claim path only if the state is provably unclaimed and valid |
| STARTING/RUNNING/VERIFYING with valid worker lease/process identity | Observe/reconcile the existing worker; never launch a second worker |
| Process creation may have occurred but identity/lease persistence is incomplete | Mark UNKNOWN; never retry or create a duplicate child |
| Child outcome UNKNOWN | Block dependent descendants; independent items may proceed only if parent authorization, storage, audit, policy, and remaining evidence are independently proven valid |
| Parent projection differs from authoritative child Job Runs | Stop new dispatch; deterministically rebuild from authoritative records or mark BLOCKED/UNKNOWN |
| Database corruption, failed integrity check, missing mandatory audit, or ambiguous transaction result | Fail closed; no new dispatch; preserve evidence for user resolution |
| REBOOT_REQUIRED | Pause the entire bundle until independent post-reboot verification resolves the child |

No restart recovery path may infer success from elapsed time, process exit code alone, stale browser state, or a missing job record. Never auto-retry a child with ambiguous execution.

## 5. ACL, integrity, backup, retention, and deletion review

The Product Owner's scoped exception waives the separate independent review of this P6-612 storage delta. The following items remain mandatory engineering requirements and must be covered by implementation evidence and synthetic fault-injection tests (they are not represented as independently reviewed):

- Exact SQLite file location, owner, restrictive Windows DACL, inheritance, reparse-point handling, and handle-based access.
- Whether backup, temporary, WAL/SHM, journal, and exported files inherit equally restrictive ACLs.
- Database integrity checks, schema versioning, migration rollback, corruption handling, and safe startup behavior.
- Foreign keys, unique constraints, transaction isolation, single-writer behavior, idempotency, and concurrent confirmation/worker claim.
- Whether bundle records contain only approved operational data and no secrets, prompts, raw provider output, or unnecessary machine inventory.
- Retention alignment with existing operational Job records, including cascading deletion or safe tombstones that do not break audit obligations.
- Bounded event/log sizes, storage quotas, expiry behavior, user-visible deletion, and separation from mandatory security audit records.
- Crash injection at every commit boundary and recovery from ambiguous commit results.
- Key protection only if encryption is required; do not invent a new key-management scheme.

No retention period is invented here. Use the currently approved operational Job retention policy and obtain an explicit review decision for how parent/child records and bundle events age out together.

## 6. Required storage fault-injection test matrix

- Failure before, during, and after each write in T1–T5: either all records in that transaction commit or none do.
- Duplicate bundle creation, challenge confirmation, child reservation, and worker claim: unique constraints permit one authoritative result.
- Concurrent TOTP confirmation: at most one bundle authorization is consumed/created.
- Crash after process creation but before process identity persistence: child becomes UNKNOWN and is never relaunched.
- Child job completion but parent projection update failure: recovery derives the parent from authoritative child Job Run/audit records without duplicate dispatch.
- Parent projection corruption or digest mismatch: no child dispatch.
- Missing audit row or audit storage failure: no child dispatch.
- DB locked/busy, disk full, I/O error, integrity-check failure, missing table, migration mismatch, and corrupted WAL: fail closed.
- Expired/revoked bundle authorization or changed child evidence: no child reservation.
- Retention cleanup with parent/child/event references: no orphaned child runs and no deletion of mandatory security audit evidence.
- Cross-owner read/write attempt: no data disclosure or mutation.

All tests must use isolated temporary databases, synthetic data, injected failures, and fake workers. No live Windows machine or package manager is used.

## 7. Product Owner review exception and accepted residual

The Product Owner explicitly declined a separate Independent Security Review / A4 review for P6-612 Bundle Install. The decision and its bounded scope are recorded in `docs/PHASE-6.md` and `docs/decisions/P6-612-PRODUCT-OWNER-REVIEW-EXCEPTION.md`. This also waives the P6-601 independent storage-review task for this P6-612 schema delta only.

This is accepted residual risk, not an independent review, security certification, or A4 PASS. The implementer must not self-certify the waived review. The ACL, integrity, retention, atomicity, and crash-recovery controls above remain required and must be tested with synthetic fault injection.

## 8. Release gates

- P6-612-E and F1 policy/contracts merged in order.
- F2 model/digest/DAG specification accepted.
- Scoped Product Owner review exception remains recorded and limited to P6-612; no independent review is claimed.
- Synthetic tests provide evidence for the exact bundle schema/ACL/integrity/retention/recovery controls; no live enablement follows from those tests.
- Separate Product Owner authorization for runtime implementation and later capability enablement.
- No live install until all package-specific release authorization, Publisher Trust, Windows acceptance, and enablement gates are satisfied.

No schema, runtime persistence, approval, worker dispatch, or live PC operation is authorized by this design document.
