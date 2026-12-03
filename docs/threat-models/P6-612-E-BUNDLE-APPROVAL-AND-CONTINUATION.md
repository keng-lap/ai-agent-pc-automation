# Threat Model — P6-612-E Bundle-Wide Approval and Continue-on-Outcome Orchestration

- **Status:** Draft; independent review NOT COMPLETED
- **Author:** Implementation agent
- **Reviewer:** Pending independent reviewer
- **Date:** 2026-12-03
- **Base commit:** `158fa869118a5abfdc0bdc639ca8fa4487e27c92`
- **Scope:** Design analysis for one TOTP-bound immutable bundle approval and sequential continuation across independent dependency branches.
- **Applicable decisions:** `AGENTS.md`, `docs/PHASE-6.md`, P6-612-A/B/C/D, P6-609-C, P6-601 Background Job Architecture, P6-612-E contract.

## 1. Intended behavior and non-goals

One explicit user approval and one TOTP challenge authorize only the exact immutable set of package actions in a backend-generated bundle digest. The backend executes eligible WinGet items sequentially in deterministic dependency order. FAILED and UNKNOWN children do not stop unrelated branches; dependent children are blocked unless dependencies are independently verified SUCCEEDED.

No runtime code, schema, queue, worker, API, or frontend action is implemented by this document. No live PC mutation, parallel dispatch, new source, auto-retry, auto-rollback, elevation, or change to single-install approval is permitted.

## 2. Assets and security objectives

| Asset | Risk | Required protection |
|---|---|---|
| Bundle approval authority | Could authorize unintended software changes | One-use, owner-bound, expiring, exact digest binding |
| TOTP / authenticator state | Account takeover or replay | Never log/expose; verify server-side; replay/expiry protection |
| Package identity and evidence | Substitution or malicious artifact | Backend-owned canonical identity; revalidation at dispatch |
| Child reservation/job | Duplicate install or bypass | Atomic one-child reservation; idempotency; fixed worker |
| Dependency graph | Unsafe order or dependent run after failure | Backend DAG validation; deterministic topological order |
| Operational state | False success or duplicate dispatch after crash | Durable atomic transitions; reconciliation; UNKNOWN fail-closed |
| User PC | Unintended machine changes | Existing capability/release gates; no live tests |

## 3. Actors and trust boundaries

| Actor | Trust | Inputs / outputs | Controls |
|---|---|---|---|
| User | Authorized principal, may make mistakes | Bundle review and TOTP | Clear exact action summary; explicit confirmation |
| Browser UI | Untrusted | Candidate selections, review display, approval request | No authority in client state; backend validation |
| Gemini/provider | Untrusted | Human-readable suggestions | No trusted IDs, evidence, dependency order, or approvals |
| FastAPI backend | Policy authority | Canonical bundle, digest, approval state | Strict schema, owner binding, fixed capability |
| Authenticator/TOTP verifier | Trusted component | One challenge confirmation | Rate limit, time window, replay defense |
| Bundle coordinator | Trusted only after review | Child dispatch decisions | Sequential, idempotent, exact digest membership |
| Existing WinGet worker | Fixed adapter | One approved child action | Process containment, no shell, post-check |
| SQLite operational store | Security-sensitive | Bundle/child/reservation state | ACL/integrity, atomic transactions, recovery |
| Diagnostics | Untrusted output sink | Normalized lifecycle events | Allowlist, no secrets/raw process output |

## 4. Data-flow trace

1. Model proposal and browser selection are treated as untrusted.
2. Backend independently resolves every package and verifies source, exact version, architecture, scope, publisher evidence, and release gate.
3. Backend validates dependencies and computes deterministic topological order.
4. Backend creates an immutable review digest over the complete included action set and execution policy.
5. UI displays the canonical review summary; user confirms and supplies one TOTP.
6. Backend verifies user/session, TOTP freshness/replay, bundle digest, expiry, and one-use challenge; persists one bundle authorization atomically.
7. Coordinator selects one eligible child; rechecks exact digest membership and package-specific gates; atomically reserves exactly one child job.
8. Fixed worker executes and verifies the child.
9. Coordinator records normalized child result. SUCCEEDED unlocks dependents; FAILED/UNKNOWN block dependents but not independent branches.
10. Aggregate result is derived from durable child states; diagnostics emit allowlisted fields only.

## 5. Threats and abuse cases

| ID | Threat | Impact | Mitigation / invariant | Test |
|---|---|---|---|---|
| E-T01 | Approval digest omits a child parameter | Unreviewed package/version/scope executes | Digest includes all exact child identity/evidence and policy fields | Mutate each bound field; zero dispatch |
| E-T02 | Browser alters bundle or item ID | Confused deputy / cross-bundle dispatch | Server-generated IDs, owner binding, digest membership | Forged/cross-owner IDs rejected |
| E-T03 | TOTP replay or concurrent confirmation | Duplicate bundle authority/jobs | One-use challenge, atomic consume, idempotency | Race duplicate confirms; one authorization |
| E-T04 | One bundle approval becomes blanket permission | Scope expansion | Authorization enumerates exact immutable child actions only | Add/substitute child; rejected |
| E-T05 | Evidence/release gate changes after approval | Stale or untrusted installer | Revalidate current P6-609-C gates immediately before each child | Revoked/expired evidence blocks dispatch |
| E-T06 | FAILED/UNKNOWN dependency is treated as success | Broken/incomplete environment | Dependents become BLOCKED_DEPENDENCY; independent branches continue | Spy sees no dependent dispatch |
| E-T07 | Coordinator stops all work after a child failure | Availability / incomplete bundle | Continue only independent eligible branches | Failed branch does not stop independent branch |
| E-T08 | UNKNOWN child is automatically retried | Duplicate or compounding side effect | Never retry UNKNOWN; reconcile manually | Restart/timeout yields no second dispatch |
| E-T09 | Crash between reservation and child job write | Duplicate or orphan work | Atomic transaction and deterministic reconciliation | Fault injection at each write boundary |
| E-T10 | Child outcome or aggregate is forged by UI | False success | Backend derives aggregate from durable child states | Client outcome fields rejected |
| E-T11 | Diagnostics leak TOTP, tokens, command or installer output | Secret compromise | Strict event allowlist and redaction | Inject sensitive values; absent from logs |
| E-T12 | Bundle schema bypasses existing single-install gates | Capability escalation | Distinct bundle capability; preserve package-specific trust/release checks and single-install path | Regression + zero-call denial tests |

## 6. Security invariants

1. No child side-effect handler is invoked before a valid, fresh, one-use TOTP approval bound to the exact immutable bundle digest.
2. The bundle digest covers every executable child action and the dependency graph/policy.
3. Each child is dispatched at most once; duplicate requests return existing state.
4. The coordinator never dispatches a child until every dependency is independently verified SUCCEEDED.
5. FAILED/UNKNOWN blocks only dependent items; independent eligible items may continue.
6. UNKNOWN is never automatically retried or interpreted as success.
7. Every child revalidates package-specific release authorization, Publisher Trust, and execution preconditions.
8. Single-item approval behavior remains unchanged.
9. Storage, audit, identity, evidence, or authorization uncertainty fails closed for further dispatch.
10. No UI/model field can set authoritative approval, job, execution, or outcome state.

## 7. Design decisions

| Decision | Chosen | Rejected | Reason |
|---|---|---|---|
| User confirmation | One TOTP for exact bundle | Per-item TOTP | Lower interaction burden while binding every action |
| Failure handling | Continue independent branches | Fail-stop entire bundle | Complete independent work without violating dependencies |
| Dependency failure | Block dependents | Run anyway | Do not assume failed prerequisite succeeded |
| UNKNOWN | No retry; block dependents | Retry or proceed to dependents | Prevent duplicate side effects |
| Dispatch | Sequential | Parallel | Preserve worker concurrency and deterministic ordering |
| Package sources | Existing authorized WinGet path | New sources | No new capability/source authorization |

## 8. Verification plan

| Test | Expected result |
|---|---|
| Valid exact bundle approval | One authorization; each eligible child at most once |
| Missing/invalid/expired/replayed TOTP | Zero child handler calls |
| Mutated digest/item/version/scope/source/graph | Rejected; zero child calls |
| FAILED dependency | Dependents blocked; independent items proceed |
| UNKNOWN dependency | Dependents blocked; independent items proceed; no retry |
| Multiple independent failures | Continue all eligible independent items |
| Reboot-required child | Pause until post-reboot verification |
| Duplicate concurrent confirm | Exactly one bundle authorization |
| Crash/restart at transaction boundaries | No duplicate child dispatch; deterministic recovery or BLOCKED |
| Existing single install | No behavior change |

Mocks and synthetic fixtures only. No native Windows or live PC mutation evidence is claimed.

## 9. Privacy, logging, and retention

Persist only the minimum operational bundle/child state under the existing approved local storage boundary, if and only if the P6-601 storage/review gate explicitly permits the schema. Logs may contain opaque IDs, normalized state/result codes, timestamps, and bounded counts. Never store TOTP, approval secrets, raw prompts/responses, raw installer output, full command lines, or sensitive paths.

## 10. Residual risks and decisions required

| Risk | Status | Required action |
|---|---|---|
| Bundle-wide TOTP grants authority across multiple exact actions | High until independently reviewed | Reviewer must inspect digest completeness, one-use semantics, child membership, expiry/revocation |
| Durable bundle/child schema and crash recovery | High until gate disposition | Satisfy P6-601 storage review, ACL/integrity and recovery requirements |
| Existing P6-609-C capability/release gate applicability | Pending | Verify every child remains within exact authorized install capability |
| Independent failure continuation | Medium | Verify dependency graph correctness and aggregate state under injected failures |

## 11. Review disposition

- [ ] Scope and source-of-truth reconciled
- [ ] Trust boundaries and data flow reviewed
- [ ] Threats and abuse cases covered
- [ ] Security invariants are testable
- [ ] Negative tests prove rejected requests make zero handler calls
- [ ] Platform-specific evidence identified
- [ ] Persistent-storage gate disposition recorded
- **Disposition:** BLOCKED pending independent review and explicit runtime authorization.
- **Reviewer rationale:** Not supplied. This document is not an A4 pass.
