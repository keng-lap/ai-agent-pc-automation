# AWF-C09-LNX — Linux process supervision threat model

- **Status:** Draft implementation threat model; not an independent security review
- **Author:** Implementation agent
- **Reviewer:** Not assigned
- **Date:** 2026-12-18
- **Base commit:** `9c127e861ca5da0ab4edb155af89cff90f43867b`
- **Scope:** Linux-native bounded process supervision using delegated cgroup v2 only.
- **Applicable decisions:** Issue #304, #272, #285, `docs/AWF-P0-005-CROSS-PLATFORM-ARCHITECTURE-ADRS.md`, `docs/SECURE-DEVELOPMENT-STANDARD.md`, `AGENTS.md`.

## 1. Intended behavior and non-goals

Implement a Linux `ProcessSupervisor` compatible with the OS-neutral `ProcessLaunchSpec` / `ProcessExecutionResult` contracts. It may execute only backend-registered absolute executable paths and registered working directories, with argv passed as an argument vector, a fresh allowlisted environment, bounded output, redaction, timeout and cancellation.

Strong process-tree containment is available only when the host exposes a verified writable delegated cgroup v2 subtree with `cgroup.kill`. Every user-controlled target process must be prevented from executing until its bootstrap process has been moved into the task cgroup. Descendants inherit cgroup membership. On timeout, cancellation, launch failure after containment, or incomplete descendant cleanup, the provider must use `cgroup.kill` and verify the cgroup becomes empty before cleanup.

If cgroup v2, delegation, required writable controls, or reliable cleanup cannot be verified, report capability state UNSUPPORTED/UNAVAILABLE and refuse to launch. Never downgrade to process groups, signals to a root PID, or best-effort cleanup while claiming strong containment.

This implementation does not request elevation, invoke sudo/pkexec, create privileged helpers, mutate the user's live machine, add package installation, or mark Linux production support AVAILABLE before all acceptance criteria pass.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Backend privilege boundary | An elevated backend could turn a workflow into a confused deputy | Require verified UNPRIVILEGED state; UNKNOWN/PRIVILEGED/UNSUPPORTED denies launch |
| Executable identity | Prevent caller/model-controlled command execution | Trusted fixed registry, absolute non-symlink executable, argv list, no shell |
| Working directory | Prevent path substitution and unintended file access | Trusted registry, absolute non-symlink directory |
| cgroup membership | Ensures the whole descendant tree is controllable | Verify delegated cgroup v2 and move gated bootstrap before target exec |
| cgroup lifecycle | Prevent orphaned descendants and stale containment state | cgroup.kill, wait-for-empty, bounded cleanup, fail closed |
| Environment and output | Prevent secret inheritance and exfiltration | Explicit allowlist, bounded capture, redaction, no raw exception/output logs |
| Cancellation and timeout | Prevent runaway processes | Monotonic deadline, cancellation polling, kill whole cgroup, verify empty |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Workflow/API/model caller | Untrusted | Typed launch request | Strict Pydantic schema; registry IDs only |
| Backend composition | Trusted configuration | Executable, working-directory and delegated-root registries | Fixed absolute paths; no caller-selected paths |
| Linux supervisor | Enforcement boundary | Validated request, procfs/cgroupfs, process handles | Native capability/privilege checks; no shell; cgroup v2 only |
| Linux kernel | Platform authority | UID/capability evidence, cgroup controls, process lifecycle | Verify filesystem type, required files, permissions and observed membership |
| Bootstrap process | Trusted minimal code | Fixed target path/argv and inherited control/output descriptors | Waits without executing target; moved into cgroup before release |
| Target process and descendants | Untrusted | argv, environment, stdin/stdout/stderr | Cgroup containment, bounded pipes, timeout/cancellation |
| Host administrator / service manager | Outside provider control | cgroup delegation and mount policy | Provider observes only; never changes host delegation or escalates |

## 4. Data-flow trace

1. Caller submits a strict `ProcessLaunchSpec`; request is revalidated at the native side-effect boundary.
2. Supervisor verifies Linux platform and `LinuxPrivilegeInspector` returns exactly UNPRIVILEGED. UNKNOWN, PRIVILEGED or UNSUPPORTED denies launch.
3. Backend-owned executable and working-directory IDs resolve through immutable trusted registries. Paths must be absolute, non-symlink, and have the expected file/directory type.
4. Supervisor inspects cgroup v2 mount and current cgroup membership using kernel-provided files. It verifies the configured delegated parent is within the mounted cgroup2 hierarchy, is writable by the current unprivileged identity, exposes `cgroup.procs` and `cgroup.kill`, and can create/remove a private child cgroup without changing controller policy.
5. A unique child cgroup is created under that delegated parent. The supervisor verifies it is a real directory on the same cgroup2 filesystem, not a symlink, and that `cgroup.kill` is available.
6. A fixed trusted bootstrap process is launched with a minimal environment and restricted inherited descriptors. It blocks before executing the target. The supervisor writes only its bootstrap PID to the child cgroup's `cgroup.procs`, reads back membership, then releases the bootstrap to `execve` the fixed target with the exact argv and allowlisted environment. If any step is uncertain, the bootstrap is killed and the cgroup is emptied; target code is never released.
7. Supervisor drains stdout/stderr concurrently with byte limits, applies redaction before returning output, and monitors a monotonic timeout and cancellation signal.
8. On timeout, cancellation, exceptional failure, or normal root exit, supervisor writes `1` to `cgroup.kill` when descendants may remain, waits for `cgroup.events` to report `populated 0`, and verifies `cgroup.procs` is empty. Failure to prove empty is a containment failure, not success.
9. Only after the cgroup is empty does the provider remove its child cgroup and return a bounded typed result. Diagnostics contain stable reason codes only.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Caller selects arbitrary executable or path | Untrusted request | Arbitrary code execution | Registry IDs only; strict revalidation; no path in request | LNX-PROC-01 | Trusted registry composition remains security-sensitive |
| T-02 | Shell metacharacters alter execution | Adversarial argv | Command injection | argv array; no shell or command-string concatenation | LNX-PROC-02 | Target program may interpret its own arguments |
| T-03 | Target runs before cgroup assignment | Launch race | Escaped process tree | Gated trusted bootstrap; move and verify membership before release | LNX-PROC-03 | Bootstrap implementation must remain minimal and fixed |
| T-04 | cgroup delegation absent or misidentified | Host configuration varies | False containment claim | Verify cgroup2 mount, current subtree, write access, controls and cgroup.kill; otherwise refuse launch | LNX-PROC-04 | Native runner may not delegate cgroup writes |
| T-05 | Symlink/path substitution redirects cgroup operations | Mutable filesystem paths | Write outside delegated subtree | Resolve under trusted mount, reject symlinks, use directory-relative no-follow opens and revalidate inode/device | LNX-PROC-05 | Kernel/filesystem behavior remains trusted |
| T-06 | Descendant survives root process exit | Target forks children | Orphan process | cgroup.kill and populated=0 verification before success/cleanup | LNX-PROC-06 | Kernel failure can leave cleanup BLOCKED |
| T-07 | Process-group fallback falsely treated as equivalent | cgroup unsupported | Uncontained descendants | No fallback; capability remains UNSUPPORTED and run is refused | LNX-PROC-07 | Feature unavailable on non-delegated hosts |
| T-08 | Backend is elevated or privilege evidence is uncertain | Root/capabilities/inspection failure | Confused deputy | Require exact UNPRIVILEGED; all other states deny | LNX-PROC-08 | Privilege inspector correctness |
| T-09 | Inherited environment leaks secrets | Parent environment contains credentials | Secret disclosure | Fresh allowlisted environment only; no wholesale inheritance | LNX-PROC-09 | Allowed locale values still need validation |
| T-10 | Child floods output pipes | Malicious child | Memory exhaustion/deadlock | Concurrent draining, hard byte caps, truncation and redaction | LNX-PROC-10 | Output beyond cap is intentionally discarded |
| T-11 | Timeout/cancellation kills only root | Target has descendants | Runaway descendants | cgroup.kill; verify populated=0 before returning | LNX-PROC-11 | cgroup control write failure is a hard containment error |
| T-12 | Stale cgroup from crash/restart | Backend terminates unexpectedly | Resource leak or unsafe reuse | Unique per-run names; never adopt stale cgroups; safe cleanup only when empty; report stale state | LNX-PROC-12 | Crash can leave a stale empty/non-empty directory |
| T-13 | Concurrent runs collide | Parallel workflow tasks | Cross-run termination or data leakage | Unique unpredictable names and per-run directory handles; never reuse another run's cgroup | LNX-PROC-13 | Filesystem namespace exhaustion |
| T-14 | cgroup kill/cleanup hangs | Kernel or child uninterruptible state | Resource leak | Bounded wait; report containment failure; do not report success or remove non-empty cgroup | LNX-PROC-14 | Uninterruptible kernel tasks may not exit promptly |
| T-15 | Exception leaks host paths or secrets | Native API failure | Sensitive diagnostic exposure | Stable error codes; sanitize exceptions; no raw procfs/cgroup contents in logs | LNX-PROC-15 | Debug tooling must preserve same redaction policy |

## 6. Security invariants

- The backend MUST remain unprivileged. No sudo, pkexec, setuid helper, UAC, or automatic elevation is permitted.
- The supervisor MUST launch only trusted registry executables and working directories.
- The supervisor MUST use argv vectors and MUST NOT invoke a shell or interpret caller-provided command strings.
- The target executable MUST NOT run until its bootstrap process is verified inside the per-run delegated cgroup.
- Strong containment MUST use delegated cgroup v2 with `cgroup.kill`; process groups and root-PID signaling are not equivalent.
- Missing cgroup v2, missing delegation, missing `cgroup.kill`, failed membership verification, or uncertain cleanup MUST refuse launch or return a containment failure.
- The supervisor MUST verify `populated 0` and an empty `cgroup.procs` before deleting the cgroup or reporting contained completion.
- Privilege state other than exactly UNPRIVILEGED MUST deny process launch.
- Environment MUST be newly constructed from the OS-neutral allowlist; parent environment MUST NOT be inherited wholesale.
- Output MUST be concurrently drained, byte-bounded, redacted, and free of raw exception details.
- Timeout and cancellation MUST target the entire cgroup and MUST NOT be reported complete until containment cleanup is verified.
- Capability discovery MUST NOT change host cgroup delegation or authorize execution.
- A missing or unsupported containment primitive MUST remain explicitly UNSUPPORTED; the provider MUST NOT report AVAILABLE until all native acceptance tests pass.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Strong process-tree containment | Delegated cgroup v2 child + `cgroup.kill` | Process groups, root PID kill | Cannot prove descendant cleanup equivalence |
| Safe launch ordering | Fixed gated bootstrap moved into cgroup before target exec | Start target then move it | Target could fork before containment |
| Delegation | Observe and use only an existing delegated subtree | Create/change host delegation, sudo helper | No elevation or host configuration mutation |
| Unsupported hosts | Refuse launch and report UNSUPPORTED | Best-effort fallback | Fail closed and preserve truthful capability state |
| Privilege guard | Exact UNPRIVILEGED evidence required | Assume non-root is safe | Root/capability state must be explicit |
| Cgroup cleanup | cgroup.kill + populated=0 + empty cgroup.procs | Delete directory or signal root only | Verify full process-tree termination |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| LNX-PROC-01 | Unknown executable/workdir registry IDs | Reject before side effects | Synthetic unit test |
| LNX-PROC-02 | Adversarial argv and NUL/control values | No shell; invalid values rejected | Synthetic unit test |
| LNX-PROC-03 | Bootstrap launch ordering | Target marker absent until cgroup membership verified | Native Ubuntu test |
| LNX-PROC-04 | cgroup v1, no delegation, missing controls | UNSUPPORTED; no target launch | Synthetic fixtures + native Ubuntu |
| LNX-PROC-05 | Symlink and path substitution | Reject; no writes outside delegated subtree | Temporary filesystem fixtures |
| LNX-PROC-06 | Parent forks a descendant then exits | cgroup.kill removes descendant; populated=0 | Native Ubuntu test |
| LNX-PROC-07 | Process-group fallback attempt | No fallback; launch refused | Synthetic unit test |
| LNX-PROC-08 | PRIVILEGED/UNKNOWN/UNSUPPORTED privilege evidence | Deny before spawn | Synthetic unit test |
| LNX-PROC-09 | Secret in parent env / disallowed key | Not inherited; disallowed key rejected | Synthetic unit test |
| LNX-PROC-10 | Output flood and secret-like output | Hard byte cap, truncation and redaction | Synthetic child |
| LNX-PROC-11 | Timeout and cancellation with descendants | Whole cgroup emptied | Native Ubuntu test |
| LNX-PROC-12 | Simulated stale cgroup | Never adopt or kill unrelated cgroup; safe state reported | Synthetic fixture |
| LNX-PROC-13 | Concurrent invocations | Unique cgroups; no cross-run cleanup | Native Ubuntu test |
| LNX-PROC-14 | cgroup.kill or wait failure | Containment failure; never report success | Synthetic fixture |
| LNX-PROC-15 | Native exceptions with sensitive paths | Stable reason only | Synthetic unit test |

Native CI must record Ubuntu runner version, kernel, architecture, cgroup version, mount root, current cgroup and delegation evidence. GitHub-hosted runner evidence is not physical Linux acceptance. WSL2 evidence, if later collected, must be labeled separately.

## 9. Privacy, logging, and retention

The provider reads only the current process's cgroup/procfs metadata and its own synthetic child process metadata. It does not inspect unrelated processes. No raw cgroup paths, procfs content, environment values, command output, or exception strings may be written to persistent logs. Returned stdout/stderr are bounded and redacted. No new persistence, telemetry, network calls, or external services are introduced.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Expiry / revisit trigger |
|---|---|---|---|---|
| GitHub-hosted Ubuntu runner may not expose writable delegation | High / known environment variance | Explicit UNSUPPORTED result; retain native fixture coverage | Implementation | Every native runner image change |
| Bootstrap/exec boundary is subtle | High / requires adversarial testing | Minimal fixed trampoline, no target execution before membership check | Implementation | Before capability availability |
| Kernel cgroup behavior can vary | High / platform-specific | Record kernel/cgroup evidence and run native descendant tests | Implementation | Kernel or distro support changes |
| Physical Linux hardware unavailable to Product Owner | Medium / known | Label CI as hosted runner only; do not claim device acceptance | Product Owner | When physical Linux device becomes available |

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases identified
- [x] Security invariants are testable
- [x] Positive, negative, boundary and failure tests defined
- [x] Native platform evidence identified
- [ ] Independent review performed
- **Disposition:** DRAFT — implementation design only; not an independent security review or production approval.
