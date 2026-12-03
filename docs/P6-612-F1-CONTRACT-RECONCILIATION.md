# P6-612-F1 — Contract Reconciliation Record

- **Status:** Documentation change proposed; not merged
- **Base policy:** P6-612-E branch `docs/P6-612-E-bundle-approval-and-continuation` at `6ba496ad8034a5392bdc0ba0ce97b767fa1f4b02`
- **F1 branch:** `docs/P6-612-F1-reconcile-bundle-contracts`
- **Scope:** Reconcile P6-612-A, P6-612-C, and P6-612-D with the Product Owner's bundle-wide approval and continue-on-independent-outcome decisions.
- **Non-goals:** No runtime source, API implementation, database/schema migration, worker, UI action, live install, or capability enablement.

## 1. Accepted product decisions represented by this proposal

1. One immutable bundle revision receives one TOTP approval.
2. The approval is one-use, owner/session-bound, expiring, and bound to the exact canonical bundle digest. It is not exposed to the browser and cannot authorize changed or added items.
3. Child actions are dispatched sequentially in backend-computed dependency order, never in parallel.
4. Before each child dispatch, the backend revalidates exact membership in the approved bundle digest and the existing P6-609-C release authorization, Publisher Trust, package/version/source/architecture/scope, evidence freshness, and install preconditions.
5. After FAILED or UNKNOWN, block only dependent descendants as `BLOCKED_DEPENDENCY`; continue unrelated eligible branches only while bundle authorization, policy, evidence, storage, and audit state remain provably valid.
6. UNKNOWN is never treated as success and is never automatically retried.
7. REBOOT_REQUIRED pauses the whole bundle until post-reboot verification.
8. No automatic retry, rollback, uninstall, elevation, or parallel dispatch.
9. The backend derives aggregate state from authoritative child outcomes. The UI displays per-item outcomes and does not calculate success.

## 2. Contract reconciliation

| Contract | Conflicting draft rule | Reconciled rule |
|---|---|---|
| P6-612-A | Per-item approval; partial approval state | One bundle-wide TOTP for the exact immutable digest; child dispatch still has per-child membership and trust revalidation |
| P6-612-A | Generic PARTIAL/RECONCILIATION_REQUIRED terminal reporting | Explicit SUCCEEDED, COMPLETED_WITH_FAILURES, COMPLETED_WITH_UNKNOWN, FAILED, BLOCKED, and PAUSED_REBOOT outcomes |
| P6-612-C | One TOTP per child and fail-stop after FAILED/UNKNOWN | One bundle TOTP; FAILED/UNKNOWN block dependents but independent eligible branches continue |
| P6-612-C | Per-child approval endpoints and child approval states | Parent-level bundle challenge/confirm; child queue/dispatch remains one-use and individually revalidated |
| P6-612-D | Child-level TOTP/approval presentation and fail-stop statuses | Parent-level bundle authorization display; truthful aggregate states; child-level dependency and execution outcomes |
| P6-612-D | BLOCKED_BY_DEPENDENCY spelling | Canonical `BLOCKED_DEPENDENCY` spelling from the reconciled orchestration contract |

P6-612-B remains a review-only Setup List contract. It must not display an approval or install control until the separately gated runtime capability exists.

## 3. Digest and state invariants

The bundle digest binds owner/session, bundle revision, included and excluded set, exact child identities and evidence, package source/ID/version/architecture/scope, dependency graph, deterministic topological order, publisher/release evidence expiry, and execution policy.

Any security-relevant mutation creates a new revision and invalidates the old digest and unconsumed authorization. A child already durably dispatched is not rewritten; its actual outcome must be reconciled.

Only independently verified SUCCEEDED unlocks dependents. FAILED, UNKNOWN, BLOCKED, or CANCELLED block dependent descendants. Independent eligible children may continue after FAILED/UNKNOWN. Bundle-level uncertainty stops all not-yet-started dispatches.

## 4. F1 test-impact map

| Contract invariant | Required runtime proof in later steps |
|---|---|
| Strict immutable bundle and canonical digest | Field mutation, unknown/extra field, forged ID/evidence, canonicalization and deterministic digest tests |
| Valid dependency DAG | Missing/self/duplicate/excluded/cyclic edge rejection and deterministic topological-order tests |
| One bundle TOTP | Wrong/expired/replayed/cross-owner/mutated digest and concurrent confirmation tests; denied paths assert zero worker calls |
| Child membership and trust revalidation | Changed package/version/source/scope/evidence/revoked release authorization reject with zero dispatch |
| Continue independent branches | Fake-worker tests: FAILED/UNKNOWN child blocks descendants while unrelated item proceeds |
| UNKNOWN safety | No retry, no success inference, restart/ambiguous state blocks dependent work |
| Reboot handling | REBOOT_REQUIRED pauses all dispatch until independent post-reboot verification |
| Aggregate state | Table-driven tests for all-success, failure, unknown, no-success, blocked, and reboot outcomes |
| Monitor read-only behavior | Spies prove zero calls to approval, reservation, worker, mutation, retry, or resume handlers |
| Existing single-install compatibility | Existing single-item approval, TOTP, queue, worker, and verification regression suite remains unchanged |

All runtime tests must use synthetic fixtures, fake workers, spies, and isolated temporary storage. No test may inspect or mutate the user's live PC.

## 5. Product Owner disposition and remaining release gates

- The Product Owner has explicitly authorized bounded P6-612 F4–F7 implementation and declined a separate Independent Security Review / A4 review. The scope-limited exception is recorded in `docs/PHASE-6.md` and `docs/decisions/P6-612-PRODUCT-OWNER-REVIEW-EXCEPTION.md`.
- That decision waives the independent A4 and P6-601 storage-review tasks for P6-612 only. It is accepted residual risk, not a review pass; no A4 result is claimed.
- ACL/integrity, transaction atomicity, retention, corruption, restart recovery, negative tests, and fault-injection tests remain mandatory engineering requirements.
- PR #185 and the contract PRs remain open proposals; the implementation branch is explicitly stacked on the reconciled contract lineage and the recorded Product Owner decision. No PR is merged by this work.
- Separate Product Owner approval is still required before live capability enablement.
- Existing single-item `software.install` semantics and live-execution release gates remain unchanged.

## 6. F1 completion criteria

- [x] A/C/D no longer specify per-item TOTP or fail-stop after FAILED/UNKNOWN.
- [x] Bundle approval, child revalidation, dependency continuation, reboot pause, and aggregate outcomes use consistent terminology.
- [x] Monitor remains read-only and cannot initiate approval or dispatch.
- [x] Test-impact map and review gates are recorded.
- [ ] Parent P6-612-E policy PR merged.
- [x] Scoped Product Owner exception recorded for P6-612 only; review remains NOT PERFORMED and is not self-certified.

This remains a contract proposal until its PR is merged. The separate P6-612 Product Owner decision authorizes bounded F4–F7 implementation on the stacked feature branch, but does not authorize live installation or merge.
