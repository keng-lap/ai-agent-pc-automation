# Threat Model — P6-612-C Bundle Orchestration

- **Status:** Draft; runtime implementation not authorized by this document
- **Author:** Engineering task agent
- **Reviewer:** Pending independent review
- **Date:** 2026-12-03
- **Base commit:** `92809beae98e5639afc1502ad3e97109d276aa28` (P6-612-B CI-verified HEAD)
- **Scope:** Backend-owned orchestration of bounded multi-item WinGet install bundles using the existing exact-action approval and fixed worker boundary
- **Applicable decisions:** `AGENTS.md`; `docs/PHASE-6.md`; P6-612-A contract/threat model; P6-612-B contract/threat model; P6-601 Background Job Architecture; P6-602 Job Status API Contract; P6-609-C merged implementation

## 1. Intended behavior and non-goals

A user reviews a bounded multi-program plan, then separately approves each exact package install. The backend validates the dependency DAG, creates one immutable parent bundle, and advances at most one child at a time. Each child uses the existing WinGet install proposal, Publisher Trust, TOTP, durable reservation, fixed worker, and post-install verification path.

No bundle-level approval, parallel dispatch, arbitrary command, new source, automatic retry, rollback, active cancellation, or live PC test is authorized by this design task.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| User intent and selected items | Prevent unintended software installation | Explicit review and per-item approval |
| Canonical package identity/evidence | Prevent package/source substitution | Backend rediscovery and immutable digest |
| Dependency graph and order | Prevent unsafe or incorrect sequencing | Backend validation and deterministic topological sort |
| TOTP and approval authority | Prevent replay or cross-item approval | Exact child action binding, one-use durable reservation |
| Bundle and child state | Prevent duplicate execution and false success | Atomic persistence, idempotency, compare-and-set transitions |
| Worker execution boundary | Prevent arbitrary code execution | Existing fixed WinGet worker only |
| Local operational database | Prevent tampering, corruption, or leakage | Existing ACL/integrity/retention controls; fail closed |
| Owner/session identity | Prevent cross-user access | Bind every parent/child/approval/status query to authenticated owner/session |
| Diagnostics | Prevent secret or raw installer-output leakage | Allowlisted bounded redacted fields |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Gemini/provider | Untrusted | Human-readable proposals and hints | Strict conversation schema; never trusted for IDs/evidence/order/approval |
| Browser Setup List | Untrusted | User selections and explicit dependency intent | Backend reconstructs and validates all fields |
| Bundle API/orchestrator | Trusted only after validation | Canonical bundle and state transitions | Typed schemas, fixed handlers, policy checks, owner/session binding |
| Existing discovery/evidence registry | Backend authority for package evidence | Exact WinGet candidate, manifest, publisher evidence | Revalidation at proposal/approval/worker boundaries |
| Existing TOTP/approval service | Authority for one exact action | One-use approval bound to exact digest | Session, expiry, replay protection, constant-time digest comparison |
| SQLite reservation store | Durable local authority | Approval/reservation/child job state | Atomic transactions, WAL, constraints, ACL/integrity |
| Existing WinGet worker | Fixed side-effect boundary | Immutable approved binding | No model command, no shell, lease/containment, exact verification |
| Windows/WinGet/vendor sources | External and fallible | Process and package state | Fixed adapter, source restrictions, bounded timeout/output, post-condition verification |

## 4. Data-flow trace

1. Gemini response is parsed as an untrusted bounded proposal.
2. P6-612-B provides selected rows and backend discovery results; browser row keys are discarded as authority.
3. Bundle API authenticates owner/session, validates strict schema and item bounds, re-resolves exact package identity/evidence, validates dependency references, computes topological order, and computes a canonical review digest.
4. User requests one eligible child proposal. Backend invokes the existing exact WinGet proposal/evidence verification and binds its immutable plan to bundle ID/revision/item.
5. User reviews that child and completes exact-action TOTP. The approval digest must bind the child action and bundle revision.
6. Existing reservation transaction creates one child job; bundle item state changes to QUEUED atomically with the reservation.
7. Existing worker atomically claims the child, consumes the one-use reservation, executes only the fixed WinGet adapter, and verifies exact package/version.
8. Orchestrator records the child outcome and updates the parent state. Only SUCCEEDED unlocks dependent children.
9. If any transition, storage write, lease, process ownership, or verification result is uncertain, the bundle stops and is marked UNKNOWN/BLOCKED; no child is automatically retried.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Gemini injects trusted package IDs, hashes, URLs, or publisher data | Malicious/compromised provider output | Package substitution | Ignore trust-bearing fields; backend rediscovery only | C-01 | Source registry correctness |
| T-02 | Browser forges bundle/item IDs or execution state | DevTools/API tampering | Unauthorized child action | Server-generated IDs; backend state is authoritative | C-02 | Backend implementation defects |
| T-03 | One item's TOTP is replayed for another item | Multiple child items | Unauthorized install | Per-child digest includes bundle revision, item, exact package/version/evidence; one-use reservation | C-03 | TOTP implementation residuals |
| T-04 | Bundle changes after review/approval | User edits item/dependency/evidence | Stale approval executes altered plan | Immutable revisions; invalidate unconsumed approvals; queued child freezes old revision | C-04 | User confusion after partial execution |
| T-05 | Dependency cycle/missing edge/order spoofing | Malformed or adversarial graph | Deadlock or unsafe order | Strict graph validation; backend deterministic topological sort | C-05 | Incorrect curated dependency data |
| T-06 | All children are queued at once | Bundle start/double-click | Worker may claim out of order or concurrently | Never pre-queue; one eligible child and one active child at a time | C-06 | Worker concurrency regression |
| T-07 | Duplicate HTTP submit or concurrent confirmation | Network retry/race | Duplicate install | Unique idempotency binding and atomic reservation/job/item transaction | C-07 | Storage engine or transaction defect |
| T-08 | Crash between TOTP consumption, reservation, and bundle-state update | Process/OS failure | Approval consumed without visible child or duplicate child | One SQLite transaction for reservation, job, item transition, and audit; uncertain commit reconciled by idempotency key | C-08 | Database corruption |
| T-09 | Failed child is treated as success or dependents continue | Partial installer failure | Broken environment / dependent install | Independent verification; fail-stop; dependent children blocked | C-09 | Vendor-specific post-condition ambiguity |
| T-10 | UNKNOWN child is retried | Crash/lost worker lease | Duplicate side effects | UNKNOWN terminal; no transition back to queue; new bundle and fresh approval only after user reconciliation | C-10 | Manual reconciliation may remain inconclusive |
| T-11 | Parent marked SUCCEEDED from exit code or queued children | Incorrect aggregation | False success | Parent success only after every included child is independently verified SUCCEEDED | C-11 | Verification coverage |
| T-12 | Cross-owner bundle/status lookup | Guessed IDs or session mix-up | Data disclosure/control | Owner/session binding on every read/write; non-enumerable 404 | C-12 | Authentication compromise |
| T-13 | Worker executes model-selected handler/arguments | Confused deputy | Arbitrary execution | Existing fixed WinGet worker and typed immutable binding only | C-13 | Existing adapter vulnerabilities |
| T-14 | Queue saturation or oversized graph | Malicious requests | Resource exhaustion | 2–20 bounds, bounded strings, transaction timeouts, one active child | C-14 | Local disk exhaustion |
| T-15 | Logs expose TOTP, tokens, prompt, installer output, or sensitive URLs | Failure diagnostics | Secret/privacy leakage | Allowlisted bounded redacted events only | C-15 | Unknown third-party output fields |
| T-16 | Parent/child durable state is corrupted or ACL weakened | Local tampering/storage failure | State forgery or duplicate action | Existing store integrity/ACL, schema constraints, fail closed; review new schema delta before enablement | C-16 | Local administrator compromise |
| T-17 | User assumes “approve bundle” approves all items | Misleading UI | Broad unintended installs | No bundle-level approval control; separate exact action screen and TOTP per item | C-17 | UX misunderstanding |
| T-18 | One child requires reboot but next child starts early | Reboot pending | Incorrect ordering/system state | Pause parent until reboot and exact verification prove SUCCEEDED | C-18 | Reboot detection reliability |

## 6. Security invariants

1. Provider output and browser state MUST NOT establish package identity, trust evidence, dependency order, approval, execution, or outcome.
2. The backend MUST generate bundle/item IDs and compute the immutable review digest.
3. Every child MUST have an independent exact-action TOTP approval bound to its exact plan and bundle revision.
4. No bundle-level/blanket approval MUST exist.
5. The orchestrator MUST NOT pre-queue child jobs. At most one child may be queued/active for a bundle.
6. A dependent child MUST NOT become eligible until every dependency is independently verified SUCCEEDED.
7. Every child MUST use the existing fixed WinGet adapter; no arbitrary command or new source.
8. Invalid, expired, stale, mismatched, replayed, cross-owner, or uncertain requests MUST make zero worker/side-effect calls.
9. Approval reservation, child job creation, bundle-item QUEUED transition, and mandatory audit MUST be atomic.
10. FAILED, UNKNOWN, or REBOOT_REQUIRED MUST stop automatic progression. UNKNOWN MUST never be automatically retried.
11. Parent SUCCEEDED MUST require all included children to be independently verified SUCCEEDED.
12. A changed bundle revision MUST invalidate unconsumed approvals and child proposals; queued/running work remains immutable and must be reconciled.
13. Storage/audit/policy unavailability MUST fail closed.
14. No secrets, tokens, TOTP codes, prompts, raw provider responses, raw installer output, or unrestricted inventory MUST be persisted or logged.
15. Existing single-item install semantics MUST remain unchanged.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Execution unit | One child install per item | One opaque bundle installer | Reuse exact single-item security boundary |
| Approval | One exact TOTP per child | Bundle-wide TOTP | Prevent authorization inheritance |
| Queueing | One child at a time, just in time | Queue all children | Enforce dependency order and worker limits |
| Failure policy | Fail-stop | Continue all independent items automatically | Avoid surprising partial environment changes |
| Dependency order | Backend validated DAG | Gemini ordering | Model is untrusted |
| Persistence | Extend existing local operational store only | New database/cloud service | Preserve local data boundary |
| Ambiguous outcome | UNKNOWN, manual reconciliation | Automatic retry | Prevent duplicate side effects |
| Source | Existing WinGet capability only | Scoop/npm/Chocolatey/CDN | No source authorization exists |
| Review gate | No separate A4 task is created by this phase; existing P6-601 review gate for new durable schema must receive an explicit disposition before runtime enablement | Silently bypass review or self-certify | Respect current architecture and user's scope decision |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| C-01 | Forged provider trust fields | Rejected/ignored; backend re-resolves | Backend schema/API tests |
| C-02 | Forged client IDs/state | Cannot create/advance child | API tests |
| C-03 | Reuse TOTP across items/revisions | Rejected; zero worker calls | Approval/reservation tests |
| C-04 | Mutate package/version/scope/dependency after review | Old digest/approval rejected | Bundle digest tests |
| C-05 | Valid DAG and invalid graph variants | Stable topological order; invalid graph rejected | Graph unit tests |
| C-06 | Submit all items or double-click advance | Only one child reservation exists | Store/worker spy tests |
| C-07 | Concurrent duplicate confirm | One reservation and one worker invocation maximum | SQLite concurrency tests |
| C-08 | Crash injection at each write boundary | Atomic rollback or deterministic recovery; no duplicate dispatch | Temporary SQLite fault-injection tests |
| C-09 | Child returns definitive failure | Parent stops; dependent children blocked | Orchestrator tests |
| C-10 | Child outcome ambiguous | UNKNOWN; no requeue/worker invocation | Restart/reconciliation tests |
| C-11 | Exit code says success but post-check fails | Parent never succeeds | Worker/orchestrator integration tests |
| C-12 | Cross-owner GET/POST | Non-enumerable 404; no state mutation | API auth tests |
| C-13 | Unexpected handler/command/source | Schema/policy rejects; zero adapter calls | Tool catalog/worker spy tests |
| C-14 | 0/1/2/20/21 items and oversized values | Only bounded valid requests accepted | Schema boundary tests |
| C-15 | Secret/raw output in diagnostic inputs | Redacted/omitted | Diagnostics tests |
| C-16 | Corrupt/unavailable DB or audit store | Fail closed; no dispatch | Store fault-injection tests |
| C-17 | Attempt bundle-level approval | No route/control exists | API route and frontend tests |
| C-18 | Reboot-required child | Parent pauses; no next child before verification | Worker/recovery tests |
| C-19 | Existing single install regression | Exact current behavior preserved | Existing P6-609-C backend/frontend suite |
| C-20 | Full workflow | Per-child approval -> one queue -> verified child -> next eligible child | Integration tests with fake worker |

All tests must use synthetic fixtures, mocks, fake executables, and isolated temporary storage. Never test against the user's live PC. Windows-specific worker behavior must be verified by the matching Windows Actions workflows and authorized target acceptance, not inferred from Linux CI.

## 9. Privacy, logging, and retention

- Reuse the existing local SQLite operational store and its established path/ACL/integrity controls; no cloud or external destination.
- Persist only opaque bundle/item IDs, owner reference, immutable digests, exact package metadata/evidence references, dependency edges, approval/reservation/job references, state transitions, timestamps, and bounded normalized outcomes.
- Never persist raw Gemini output, chat transcript, TOTP code, authenticator secret, OAuth token, local agent token, raw installer output, or unrestricted machine inventory.
- Lifecycle events use allowlisted event codes and bounded redacted values. No full command line or installer URL in user-visible logs.
- Retention must align with existing operational Job retention and security audit obligations. New schema must not weaken existing deletion, ACL, backup, integrity, or recovery behavior.
- Storage/audit failure blocks creation/dispatch; no in-memory fallback for authoritative approval or job state.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Revisit trigger |
|---|---|---|---|---|
| P6-601 A4 review gate for the new bundle schema | High / known requirement | No runtime enablement until the existing gate's disposition is recorded; no new A4 task is opened by this draft | Product Owner / Security reviewer | Before schema implementation/enablement |
| P6-609-C exact package release gates | High / capability-specific | Existing release authorization and package-specific acceptance remain mandatory | Product Owner | Before live install |
| Bundle execution is a new multi-item capability | High / authorization gap | Documentation only until separate explicit runtime implementation authorization | Product Owner | Before runtime code |
| Existing worker queue semantics may not support atomic parent/child state yet | High / implementation uncertainty | Design transaction integration and test crash/race boundaries before coding | Engineering | Before runtime implementation |
| Vendor installers may require reboot or have ambiguous effects | High / external behavior | Serial execution, post-condition verification, UNKNOWN stop | Engineering | Per package evidence |
| Partial environment after failure | Medium / expected residual | Preserve successful child outcomes; no automatic rollback; explicit new plan required | Product Owner | UX design / D stage |

## 11. Review disposition

- [x] Scope and source-of-truth conflicts identified
- [x] Trust boundaries and data flow described
- [x] Threats and abuse cases include replay, TOCTOU, races, crash/restart, partial failure, resource exhaustion, and privilege boundaries
- [x] Security invariants are testable
- [x] Negative tests specify zero side-effect calls
- [x] Platform-specific verification is identified
- [x] Residual risks and authorization gates are explicit
- [ ] Independent review completed
- [ ] Product Owner design acceptance recorded
- **Disposition:** DRAFT — NOT APPROVED FOR RUNTIME IMPLEMENTATION
- **Reviewer rationale:** Pending review and Product Owner acceptance.
