# Threat Model — AWF-C09 Windows Process Supervisor

- **Status:** Draft — implementation evidence pending; no independent review claimed
- **Author:** Implementation agent
- **Date:** 2026-12-17
- **Base commit:** \`ee655477f3f41c1a9745f1dfdcd3823028c72e73\`
- **Scope:** Windows-native \`ProcessSupervisor\` implementation in \`windows_process_supervisor.py\`, using the existing Windows Job Object and privilege inspector.
- **Applicable decisions / phase documents:** Issue #303; AWF-C09 core contract in \`platform_ports.py\`; \`docs/SECURE-DEVELOPMENT-STANDARD.md\`; \`AGENTS.md\`.

## 1. Intended behavior and non-goals

Provide one bounded Windows process lifecycle path for backend-owned, fixed executable registry entries. Create the child suspended, constrain inherited handles, assign it to a kill-on-close Job Object, and resume only after assignment succeeds. Capture bounded stdout/stderr, redact common credential forms, and terminate the contained process tree on timeout or cancellation.

Non-goals: arbitrary command/shell execution; PowerShell/CMD/script execution; model-selected executable or handler; user-supplied executable paths; elevation/UAC; process inspection or control outside the newly created job; live software installation; wiring this provider to an application dispatch path; macOS/Linux implementation.

The capability remains \`DEGRADED/NATIVE_ACCEPTANCE_PENDING\` until native acceptance is complete.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Backend process token | Determines effective privilege | Require verified \`UNPRIVILEGED\`; UNKNOWN/UNSUPPORTED fails closed |
| Executable registry | Defines executable authority | Backend-owned absolute \`.exe\` paths only; request supplies registry IDs |
| Process arguments | Can alter child behavior | Structured argv, strict model revalidation, bounded length, no shell |
| Child environment | Can inject paths/configuration/secrets | Fresh environment; only schema-allowlisted values plus OS-derived \`SystemRoot\` |
| Native handles | Can expose backend resources | Explicit STARTUPINFOEX handle list; only NUL stdin and stdout/stderr pipes |
| Process tree | Child descendants can outlive root | Job Object assignment before resume; kill-on-close; no breakaway flags |
| Process output | May contain credentials or excessive data | Concurrent draining, per-stream byte caps, redaction, post-redaction cap |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Future caller / API / workflow | Untrusted | Typed launch request | No caller-controlled paths; strict schema; native-boundary revalidation |
| Backend composition | Trusted configuration | Executable and working-directory registries | Absolute fixed paths; executable suffix restricted to \`.exe\` |
| WindowsProcessSupervisor | Trusted enforcement boundary | Validated request, native API calls, typed result | Verified privilege, suspended creation, restricted handles, Job Object, bounds |
| Windows kernel | Platform authority | Process/thread/job/pipe handles | Win32 return-value checking; close handles on success/failure |
| Child process | Untrusted execution | argv, environment, standard handles, output | Fixed executable, restricted environment/handles, bounded output, job containment |
| WindowsPrivilegeInspector | Native evidence provider | Token query | Explicit PRIVILEGED/UNPRIVILEGED/UNKNOWN/UNSUPPORTED; no elevation request |

## 4. Data-flow trace

1. Trusted backend composition constructs executable and working-directory registries. Registry paths must be absolute; executable entries must end in \`.exe\`.
2. Caller supplies \`ProcessLaunchSpec\` with registry IDs, tuple argv, allowlisted environment keys, timeout, and output cap. No raw executable or working-directory path is accepted.
3. At \`run()\`, the provider verifies Windows support, type-checks and revalidates the model (including instances created through bypass APIs), then requires the privilege inspector to prove \`UNPRIVILEGED\`.
4. Registry IDs resolve to fixed paths. The final executable and working directory must exist and must not themselves be symlinks.
5. The provider obtains \`SystemRoot\` from \`GetWindowsDirectoryW\`; it builds a fresh environment block and does not inherit the parent environment wholesale.
6. It creates NUL stdin and stdout/stderr pipes. STARTUPINFOEX restricts handle inheritance to those three handles.
7. It invokes \`CreateProcessW\` with an absolute \`lpApplicationName\`, structured Windows argv quoting, \`CREATE_SUSPENDED\`, and \`EXTENDED_STARTUPINFO_PRESENT\`.
8. It assigns the suspended process to the existing kill-on-close Job Object. Only after successful assignment and a cancellation check does it resume exactly one suspended primary thread.
9. Reader threads drain both pipes concurrently while retaining no more than the requested byte cap per stream. Timeout/cancellation terminates the Job Object and waits for it to become empty. Natural root exit also waits for the whole job to become empty; lingering descendants are terminated.
10. Output is UTF-8 decoded, common credential forms are redacted, and the post-redaction output is capped again before constructing a typed result with \`redaction_applied=True\`.
11. Job, process, thread, pipe, and attribute-list resources are closed in cleanup paths. Closing the Job Object invokes its existing kill-on-close policy.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Caller supplies arbitrary executable path or script | Malicious launch request | Arbitrary code execution | Request accepts registry ID only; registry requires absolute \`.exe\` | registry tests | Trusted registry composition still requires code review |
| T-02 | Caller bypasses Pydantic validation | Constructed/mutated model instance | Environment or argv policy bypass | Revalidate model at native side-effect boundary | constructed-request test | Pydantic model internals remain a trusted dependency |
| T-03 | Child starts before containment | Race between process creation and job assignment | Descendant escapes containment | CREATE_SUSPENDED → assign → resume; require resume count exactly 1 | ordering and assignment-failure tests; native Windows test | Native behavior pending Windows runner |
| T-04 | Child inherits unrelated backend handles | Inheritable process handles exist | Secret/resource exposure | STARTUPINFOEX explicit handle list with only NUL/stdout/stderr | native Windows smoke test | Native handle-list behavior must be validated on Windows |
| T-05 | Child inherits sensitive environment | Parent environment contains tokens/PATH | Credential disclosure or executable hijack | Fresh environment; request keys restricted; SystemRoot obtained from OS API | request validation test | Only allowlisted environment values are passed through |
| T-06 | Child spawns descendants and exits | Root exits while child remains | Orphaned process continues | Job Object tracks descendants; wait for empty; terminate on timeout | existing Job Object descendant test; supervisor cancellation/timeout tests | Dedicated supervisor+descendant native integration test is now added and awaits CI evidence |
| T-07 | Child hangs or cancellation races with execution | Long-running child | Resource exhaustion / unwanted work | Bounded timeout, cancellation polling, tree termination | cancellation and timeout tests | Cancellation can arrive immediately after final pre-resume check; loop terminates promptly after resume |
| T-08 | Output contains credentials | Child prints common secret forms | Secret disclosure | Redaction before result; cap after redaction | redaction and post-redaction cap tests | Redaction patterns are defense-in-depth, not a guarantee against every secret format |
| T-09 | Child floods output | Unbounded stdout/stderr | Memory exhaustion | Concurrent readers retain bounded bytes and continue draining | native output-bound smoke test | Per-stream cap permits up to twice the configured amount total |
| T-10 | Backend privilege cannot be proven | Token API fails or provider unsupported | Privileged execution | Require explicit UNPRIVILEGED; otherwise reject | privilege fail-closed tests; existing token inspector tests | Native token API failure injection remains a Windows-specific test gap |
| T-11 | Native handle cleanup fails | Win32 close/query error | Handle leak or surviving process | Explicit cleanup and kill-on-close Job Object | existing Job Object tests | Windows CI and device acceptance needed |

## 6. Security invariants

- The provider MUST NOT accept a raw executable path, working-directory path, command string, shell, script, or model-selected handler.
- The backend MUST be proven \`UNPRIVILEGED\` immediately before process creation; every other privilege state MUST fail closed.
- The child MUST be created suspended.
- The child MUST be assigned to a kill-on-close Job Object before its primary thread is resumed.
- Assignment failure MUST NOT call \`ResumeThread\`; the suspended process MUST be terminated.
- The provider MUST resume exactly one suspended primary thread.
- The child MUST inherit only the three explicitly listed standard handles.
- The child environment MUST be newly constructed from the allowlist plus OS-derived \`SystemRoot\`.
- Timeout, cancellation, lingering descendants, or provider cleanup MUST NOT leave a process running outside the Job Object.
- Output retained or returned MUST remain bounded after redaction.
- Provider capability MUST remain DEGRADED until native acceptance evidence is complete.
- The provider MUST NOT request or perform elevation.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Process creation | Native \`CreateProcessW\` with CREATE_SUSPENDED | \`subprocess.Popen\`, shell wrappers | Enforce containment before execution |
| Process tree | Existing Windows Job Object | Root-process-only termination | Descendant containment and kill-on-close |
| Handle inheritance | STARTUPINFOEX explicit list | Broad inheritable-handle inheritance | Minimize backend resource exposure |
| Executable selection | Trusted registry ID to absolute \`.exe\` | Caller-supplied path / PATH search | Fixed authority boundary |
| Privilege | Existing Windows token inspector | Assume non-elevated | Truthful fail-closed privilege evidence |
| Environment | Fresh allowlisted block + OS SystemRoot | Parent environment inheritance | Prevent ambient PATH/token/config inheritance |
| Capability state | DEGRADED until acceptance | AVAILABLE on import/OS detection | Avoid claiming unverified native support |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| Registry validation | Negative | Relative paths, script suffix, empty registry rejected | pytest |
| Request revalidation | Negative | \`model_construct\` request with PATH rejected before native calls | pytest |
| Privilege gate | Negative | UNKNOWN/UNSUPPORTED/PRIVILEGED rejected | pytest + Windows token tests |
| Suspended ordering | Positive | Create → assign → resume order | deterministic fake API test + Windows native runner |
| Assignment failure | Negative | Process terminated; no resume call | deterministic fake API test + Windows native runner |
| Cancellation | Lifecycle | Job terminated and waited empty | deterministic fake API test + Windows native runner |
| Timeout | Lifecycle | Job terminated and waited empty | deterministic fake API test + Windows native runner |
| Output | Boundary | Redaction and post-redaction byte cap | pytest + Windows native runner |
| Real synthetic child | Native | Fixed Python executable starts under Job Object and returns bounded output | Windows GitHub Actions runner |
| Job descendants | Native | Descendant processes remain contained | existing \`test_process_containment.py\` on Windows runner |
| Token API | Native | ELEVATED/NOT_ELEVATED; query failure maps UNKNOWN | existing \`test_runtime_privilege.py\` Windows tests |

Required CI: \`Windows Process Containment\`, core backend Ruff/tests, CodeQL. Windows workflow records OS version and architecture. Native GitHub runner evidence is not physical Windows 11 device acceptance.

## 9. Privacy, logging, and retention

No output is persisted by this provider. It returns bounded stdout/stderr to its caller after redaction. It does not log command lines, executable paths, arguments, environment values, token contents, or raw exception messages. The current implementation uses a conservative credential-pattern redactor; it cannot prove that arbitrary application output contains no secrets. Callers must not persist or log the returned output without their own approved redaction/retention controls.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Expiry / revisit trigger |
|---|---|---|---|---|
| Native Windows CI not yet complete | Medium / high confidence | Capability remains DEGRADED; no dispatch wiring | Product Owner / implementer | Before marking provider AVAILABLE |
| Supervisor+descendant integration test awaiting native CI evidence | Medium / high confidence | Existing Job Object descendant test plus suspended assignment order tests | Implementer | Before marking provider AVAILABLE |
| Physical Windows 11 acceptance not run | Medium / high confidence | No user machine touched; synthetic CI test only | Product Owner | Before physical-device acceptance is marked complete |
| Redaction is pattern-based | Medium / high confidence | Output bounds; no persistence/logging in provider | Product Owner / implementer | Before any caller persists process output |

## 11. Review disposition

- [x] Scope and source-of-truth decisions identified
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases documented
- [x] Security invariants are testable
- [x] Negative tests are defined
- [x] Platform-specific evidence is identified
- [ ] Independent review completed
- [ ] Native Windows CI evidence passed
- [ ] Physical Windows 11 device acceptance completed

- **Disposition:** BLOCKED pending native CI and acceptance evidence
- **Reviewer rationale:** Not independently reviewed. This document is the implementer's threat model and must not be represented as an independent security review.
