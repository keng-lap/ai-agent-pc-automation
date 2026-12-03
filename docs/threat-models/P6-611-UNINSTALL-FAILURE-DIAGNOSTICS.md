# Threat Model — P6-611 Uninstall Failure Diagnostics

- **Status:** Implementer draft; independent A4 review is explicitly excluded by the Product Owner.
- **Author:** Coding assistant
- **Reviewer:** NOT VERIFIED (no independent review claimed)
- **Date:** 2026-12-03
- **Base commit:** dfe1ee161390e1300af63a141b04d8f8db71cd54
- **Scope:** Add bounded, allowlisted execution and post-uninstall verification evidence to the existing uninstall worker diagnostics.
- **Applicable decisions / phase documents:** AGENTS.md, docs/PHASE-6.md, docs/P6-611-SECURE-SOFTWARE-UNINSTALL.md, docs/SECURE-DEVELOPMENT-STANDARD.md.

## 1. Intended behavior and non-goals

Record the fixed WinGet execution outcome, static descriptions for explicitly recognized WinGet HRESULTs, and bounded read-only postcheck result. Unknown codes remain numeric only. Preserve the existing job state machine, exact approval binding, fixed WinGet invocation, process containment, and one-shot side-effect semantics.

Non-goals: capture command lines, raw stdout/stderr, installer/uninstaller paths, exception messages, secrets, TOTP/session data, full inventory, alter uninstall behavior, add retries, or inspect/mutate a live PC.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Exact approved package identity | Defines the only permitted uninstall target | Continue using immutable server-side binding |
| Approval and reservation | Authorizes one side effect | No changes to approval, digest, or queue semantics |
| Diagnostic store and exported logs | May be shared for troubleshooting | Strict event/field allowlists, bounded scalar values, no raw process output |
| WinGet process result | Explains execution outcome | Record only numeric exit code and fixed outcome enum |
| Inventory verification | Establishes package presence | Record only bounded attempt count and tri-state result |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Local authenticated user | Trusted for explicit approval, not arbitrary data | Selects exact package and approves | Existing TOTP/action digest remains unchanged |
| Backend uninstall worker | Trusted fixed dispatcher | Immutable binding, executor result, inventory result | Fixed executor, one-shot job lifecycle |
| WinGet process | External process / untrusted output | Exit code; stdout/stderr are not collected | Do not capture or persist raw output |
| Runtime diagnostics | Controlled persistence/export boundary | Allowlisted scalar fields | Event-specific allowlist and numeric bounds |
| GitHub Diagnostics branch | External storage destination already configured | Sanitized diagnostic event export | No new destination or data category beyond bounded failure metadata |

## 4. Data-flow trace

The worker validates the persisted approval binding and current inventory, marks the job RUNNING, then calls the existing fixed contained WinGet executor once. The executor returns a typed result containing exit code, timeout, and cancellation flags; it does not return process output. The worker emits a fixed execution outcome and numeric exit code, then performs up to the existing configured maximum of read-only inventory checks. It emits the number of checks and final tri-state presence result before applying the existing SUCCEEDED/FAILED/UNKNOWN decision. emit_event filters fields through an event-specific allowlist before logging or persistence.

No raw command line, stdout/stderr, exception text, executable path, token, OTP, or full inventory crosses into diagnostics. HRESULT mapping uses backend-owned constants and never parses process output.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Diagnostic field injection leaks command output or secrets | An exception or untrusted process output is passed into event fields | Sensitive data enters exported logs | Never capture raw output; record only exception class and fixed enums; event allowlist drops unknown fields | test_worker_records_execution_exception_type_without_exception_text | Low; future event additions must preserve allowlist discipline |
| T-02 | Malformed exit code or attempt count exhausts/log-pollutes storage | Executor or verifier returns unexpected values | Unbounded or misleading diagnostic data | Exact integer type and explicit numeric bounds; fixed enum values | runtime diagnostics tests and worker failure-evidence tests | Low |
| T-03 | Diagnostics change uninstall side-effect behavior | Logging path introduces retries or alters state transitions | Duplicate uninstall or false success | Diagnostics are observational; executor remains called once; state decision unchanged | test_worker_records_nonzero_exit_code_and_bounded_postcheck_evidence | Low |
| T-04 | Diagnostic storage failure blocks or repeats uninstall | Persistence fails after WinGet returns | Ambiguous state or duplicate side effect if mishandled | Existing diagnostics are best-effort; no retry of executor; existing job state handling remains authoritative | existing worker one-shot tests; regression suite | Existing storage observability limitations remain |

## 6. Security invariants

- The WinGet executor MUST be invoked at most once per claimed job.
- Diagnostic failure MUST NOT trigger another uninstall attempt.
- Raw stdout/stderr, command lines, executable paths, exception text, secrets, and full inventory MUST NOT be recorded.
- Execution outcome MUST be one of the fixed allowlisted values.
- Exit code MUST be an integer in the unsigned 32-bit range. Symbolic mapping MUST be emitted only for an exact recognized WinGet HRESULT.
- Verification attempts MUST be between 1 and 10; result MUST be PRESENT, ABSENT, or UNKNOWN.
- Existing SUCCEEDED/FAILED/UNKNOWN rules MUST remain unchanged.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Execution evidence | Numeric exit code + fixed category; exact known HRESULT maps to static metadata | Raw stdout/stderr or full command line | Prevent accidental disclosure and unbounded output |
| Exception evidence | Exception class only | Exception message/traceback | Error messages may include sensitive paths or process output |
| Verification evidence | Attempt count + final tri-state | Full inventory snapshot | Minimal data sufficient to distinguish execution and verification outcomes |
| Retry behavior | No change; one execution only | Retry on nonzero exit or package still present | Uninstall is non-idempotent and can have product-specific effects |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| Worker failure evidence test | Nonzero exit and package still present | Exit code and fixed outcome recorded; bounded attempt count recorded; job remains FAILED | tests/backend/test_software_uninstall_worker.py |
| Worker exception redaction test | Executor raises an error with sensitive message | Only exception type recorded; message absent; job UNKNOWN; no verification/retry | tests/backend/test_software_uninstall_worker.py |
| Diagnostics allowlist tests | Unknown fields and invalid values | Rejected from event fields | tests/backend/test_runtime_diagnostics.py |
| Worker regression suite | Success, timeout, cancellation, ambiguous verification, one-shot behavior | Existing state semantics and no-retry invariants preserved | tests/backend/test_software_uninstall_worker.py |

Denied/invalid diagnostic fields cannot invoke a side-effect handler; diagnostics have no side-effect dispatch path. Native Windows process-containment behavior remains covered only by the existing Windows CI workflows; this change does not claim a live Windows uninstall test.

## 9. Privacy, logging, and retention

Only package ID, fixed execution outcome, numeric exit code, fixed exception class, bounded verification count, and tri-state verification result are eligible. Existing runtime diagnostics enablement, protected local store, export flow, and retention policy remain unchanged. No raw process output, command line, executable path, secrets, or full inventory is added.

## 10. Residual risks and decisions required

- The mapping for `0x8A150030` identifies WinGet's wrapper error (`APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED`), not the underlying MSI/vendor uninstaller code or root cause. Unknown codes remain numeric only.
- Additional mappings require a verified WinGet return-code reference and explicit allowlist tests. Raw stdout/stderr remains prohibited.
- Independent A4 review is explicitly excluded and is not claimed as completed.

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases considered
- [x] Security invariants are testable
- [x] Positive, negative, and failure tests defined
- [x] Platform-specific evidence identified
- [x] Residual risks and approval boundary explicit
- **Disposition:** IMPLEMENTER DRAFT — independent review NOT VERIFIED / excluded by Product Owner decision.
- **Reviewer rationale:** No independent security review is claimed or requested in this task.
