# Threat Model — P6-611 Post-Uninstall Verification Wait

- **Status:** Draft — implementation evidence recorded; no independent review claimed
- **Author:** Coding agent
- **Reviewer:** Not assigned
- **Date:** 2026-12-03
- **Base commit:** `bea7b659197b8f60692547ebec73974b4b443be4`
- **Scope:** Bounded, read-only WinGet inventory checks after the one approved uninstall execution; UI presentation of the existing `VERIFYING` job state.
- **Applicable decisions / phase documents:** `AGENTS.md`; `docs/PHASE-6.md`; `docs/P6-611-SECURE-SOFTWARE-UNINSTALL.md`. No separate A4 review task is created.

## 1. Intended behavior and non-goals

The worker performs exactly one approved WinGet uninstall execution. After the process completes with an observable exit code, it enters `VERIFYING` and checks the exact approved Package ID/version through the existing read-only inventory verifier. Production defaults to five checks with two seconds between checks. It stops early when the exact version is positively absent.

The frontend explains that `VERIFYING` means waiting for another read-only inventory check and explicitly says that no additional uninstall command will be sent.

Non-goals: a second uninstall attempt, arbitrary wait-for-user interaction, a new `ACTION_REQUIRED` state, changes to TOTP/approval/API/database schemas, changes to Install, UAC bypass/elevation, data purge, package-manager fallback, or live Windows-machine testing.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Exact approved package binding | Defines the only package whose state may be checked | Immutable backend binding; exact Package ID and version comparison |
| One-use uninstall authorization | Authorizes one machine-changing action | Consume once; never reuse for verification polling |
| Worker execution boundary | Can change local machine state | Exactly one executor invocation; no executor call in the verification loop |
| Installed-package inventory | Determines terminal outcome | Read-only, bounded repeated checks; ambiguous data never means success |
| Job state and diagnostics | User/operator rely on truthful outcome | Stay VERIFYING while checking; terminal FAILED/UNKNOWN only from defined evidence; no secrets/raw output |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Browser UI | Untrusted presentation | Displays backend-owned job state | Cannot change job state or authorize execution |
| FastAPI uninstall API | Trusted policy boundary | Owner-scoped job status | Existing authentication, local request protections, owner binding |
| Uninstall worker | Trusted fixed executor | Immutable approved binding; job transitions | One-use durable reservation, exact precheck, fixed executor, lease heartbeat |
| WinGet process | External local executable | Fixed argument vector; exit status | Existing process containment; non-elevated backend; silent/non-interactive flags |
| WinGet inventory reader | Local read-only evidence source | Installed package records | Exact ID/version comparison; errors/unknown version return ambiguous result |
| Diagnostics | Restricted observability | Fixed state/result codes | Existing allowlisted fields; no command line, raw stdout/stderr, tokens, or full inventory |

## 4. Data-flow trace

1. Authenticated user selects a backend-issued inventory candidate.
2. Backend creates an immutable plan and exact-action TOTP approval.
3. Approval is atomically consumed and one durable job is queued.
4. Worker claims the job, validates the immutable binding and exact current inventory candidate.
5. Worker invokes the fixed WinGet uninstall executor once.
6. If execution outcome is interrupted or ambiguous, worker transitions to UNKNOWN and does not verify by rerunning the command.
7. Otherwise worker transitions to VERIFYING.
8. The worker calls only the read-only exact-package presence verifier, at most five times by default, with bounded spacing. It does not pass approval material to the inventory reader and does not invoke the executor again.
9. Exact package absence plus a non-ambiguous successful execution result transitions to SUCCEEDED. Exact package presence after the bound transitions to FAILED. Ambiguous inventory or interruption transitions to UNKNOWN.
10. The UI renders the backend state; it cannot create an action or alter the result.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Duplicate uninstall caused by polling/rechecking | Package remains visible after process exits | Duplicate side effect or unintended repeated removal | Verification loop calls only the read-only verifier; executor remains one-shot | `test_worker_rechecks_read_only_inventory_until_exact_package_is_absent`; `test_worker_fails_after_bounded_read_only_checks_when_package_remains` | WinGet's own process may launch child uninstaller processes, contained by existing Job Object |
| T-02 | Inventory propagation delay creates premature FAILED | Inventory briefly reports the package after uninstall | Misleading failure despite delayed inventory update | Up to five exact read-only checks, two seconds apart; stop when absent | `test_worker_rechecks_read_only_inventory_until_exact_package_is_absent` | Delays longer than the bounded window still result in FAILED if exact package remains present |
| T-03 | Malformed/unknown inventory is mistaken for absence | Inventory parse error or unknown installed version | False success | Verifier returns None; repeated ambiguity ends in UNKNOWN, never SUCCEEDED | `test_worker_stays_unknown_when_all_bounded_postchecks_are_ambiguous`; existing inventory verifier tests | Inventory source may omit packages; WinGet source-match limitations remain documented |
| T-04 | Resource exhaustion from unbounded polling | Misconfigured retry count or interval | Worker starvation / lease loss | Constructor bounds attempts to 1–10 and interval to 0–30 seconds; production defaults are 5 and 2 seconds | `test_worker_rejects_unbounded_postcheck_configuration` | Inventory reader latency is bounded by its existing adapter timeout; native behavior still requires Windows acceptance |
| T-05 | Shutdown or lease loss during verification | Worker stop or heartbeat failure | Stale worker could report success after losing ownership | Check stop/heartbeat before and after verification; transition to UNKNOWN on interruption | Existing worker lease tests; focused verification interruption behavior is not yet independently exercised | A short sleep is not interruptible; stop is observed at the next bounded check |
| T-06 | UI implies a user must click Uninstall again without evidence | Package remains visible after first execution | User may initiate a duplicate destructive action | No ACTION_REQUIRED state; fixed WinGet command uses --silent and --disable-interactivity; UI explicitly states no second command is sent | Frontend VERIFYING status spec | An OS/vendor UI may behave differently on a target Windows machine; no such evidence is present in this run |

## 6. Security invariants

- The approved WinGet uninstall executor MUST be invoked no more than once per durable job.
- The verification loop MUST call only the read-only package presence verifier.
- Every verification MUST use the immutable approved Package ID and exact version.
- The worker MUST NOT transition to SUCCEEDED from an empty, malformed, unknown-version, or failed inventory read.
- Repeated verification MUST be bounded by validated attempts and interval limits.
- Worker stop or lease loss during verification MUST fail closed to UNKNOWN.
- Frontend text MUST NOT imply a user action is required without evidence from the execution contract.
- No secret, approval token, command line, raw process output, or full inventory may be added to diagnostics.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Inventory delay | Five read-only checks, two seconds apart by default | Immediate terminal failure after first present result; indefinite polling | Tolerates brief propagation delay while bounding worker occupancy |
| Side-effect retry | No retry; one executor invocation | Rerun WinGet after a present/ambiguous check | Duplicate uninstall behavior is not proven idempotent |
| User interaction | Keep existing VERIFYING state and explain read-only checks | Add ACTION_REQUIRED / ask user to click Uninstall again | Current executor is explicitly silent and non-interactive; no evidence supports another click |
| Ambiguous inventory | UNKNOWN after bounded checks | Treat unknown as absent or as definitive failure | Fail-closed outcome classification |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| `test_worker_rechecks_read_only_inventory_until_exact_package_is_absent` | Positive / delayed absence | SUCCEEDED after a later read-only check; executor called once | Backend CI |
| `test_worker_fails_after_bounded_read_only_checks_when_package_remains` | Negative / boundary | FAILED only after all checks; executor called once; job cannot be claimed again | Backend CI |
| `test_worker_stays_unknown_when_all_bounded_postchecks_are_ambiguous` | Failure / ambiguous inventory | UNKNOWN after bounded checks; executor called once | Backend CI |
| `test_worker_rejects_unbounded_postcheck_configuration` | Boundary | Reject attempts above 10 | Backend CI |
| `SoftwareUninstallComponent verification status` | Frontend | Thai VERIFYING copy explains read-only recheck and no second uninstall command | Frontend CI |
| Windows target-machine acceptance | Platform-specific | Observe actual WinGet inventory propagation and status timing using a deliberately selected test package | NOT VERIFIED; requires separate user-confirmed test |

## 9. Privacy, logging, and retention

No new persistence, external service, credential, or diagnostics field is introduced. Existing job state and fixed result codes remain authoritative. Verification uses local read-only inventory. Do not log raw WinGet output, command line, OTP, tokens, full installed inventory, or vendor uninstaller paths. Existing diagnostics redaction and retention rules remain in force.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Expiry / revisit trigger |
|---|---|---|---|---|
| Inventory propagation may exceed the bounded 8-second spacing window | Low / plausible | Terminal FAILED is based on exact package still present after five checks; user can refresh inventory before any new plan | Product Owner | Revisit if target-machine logs show longer normal propagation |
| Windows/vendor uninstaller may present UI despite silent/non-interactive flags | Medium / unverified | Do not infer ACTION_REQUIRED; keep UNKNOWN/FAILED evidence-based; no duplicate execution | Product Owner | Revisit only with concrete target-machine evidence |

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases documented
- [x] Security invariants are testable
- [x] Positive, negative, boundary, and failure tests defined
- [x] Platform-specific evidence identified
- [x] Residual risks and approvals explicit
- **Disposition:** DRAFT — implementation author self-assessment only; no independent review or A4 review is claimed.
- **Reviewer rationale:** Not applicable; reviewer not assigned.
