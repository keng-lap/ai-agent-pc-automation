# AWF-C09-LNX — Linux privilege inspection threat model

- **Status:** Implementation slice — Linux privilege inspection only
- **Author:** AI implementation agent
- **Date:** 2026-12-18
- **Base commit:** 7c20a0607d008cb612a46745bea8e7998686b46c
- **Scope:** Read-only real/effective/saved UID and Linux process capability inspection.
- **Applicable decisions:** #272, #285, #304, `docs/SECURE-DEVELOPMENT-STANDARD.md`

## 1. Intended behavior and non-goals

Read the current process's UID triplet and capability masks from the kernel's `/proc/self/status`. Return typed PRIVILEGED, UNPRIVILEGED, UNKNOWN, or UNSUPPORTED evidence. This slice does not launch, signal, contain, or elevate processes. It does not make C09-LNX complete and does not mark the Linux process provider AVAILABLE.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Backend privilege boundary | Detect root UID or active capability grants conservatively |
| Kernel inspection evidence | Read-only, complete, syntactically validated |
| Diagnostics | Stable reason codes only; no raw procfs content or exception details |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Linux kernel procfs | Host trust boundary | UID and capability masks | Exact required fields, strict hexadecimal validation |
| Backend process | Subject being inspected | UID triplet and capability sets | No subprocess or shell invocation |
| Callers | Untrusted | Typed privilege status | Status is evidence, never authorization |

## 4. Data-flow trace

The inspector obtains real/effective/saved UIDs through `os.getresuid()`, reads `/proc/self/status` directly, validates all five capability fields, and emits allowlisted evidence codes. No user-controlled values enter the procfs path or command dispatch.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Mitigation / invariant | Test |
|---|---|---|---|
| T-01 | Root is hidden in saved UID | Any real/effective/saved UID equal to zero is PRIVILEGED | root UID parametrized tests |
| T-02 | Capability is omitted or malformed | Missing/malformed masks return UNKNOWN | incomplete/malformed test |
| T-03 | Capability grants exist while UID is non-root | Any non-empty inheritable/permitted/effective/ambient mask is PRIVILEGED | active-mask parametrized tests |
| T-04 | Broad bounding set misclassified as active grant | Bounding-only mask does not imply current privilege | bounding-only test |
| T-05 | Host inspection fails | UNKNOWN; never default to UNPRIVILEGED | UID/procfs failure tests |
| T-06 | Agent requests privilege escalation | Elevation request capability is always false | can_request_elevation test |
| T-07 | Kernel detail leaks through errors | Return stable reason code only | sanitized error assertion |

## 6. Security invariants

- UID and capability inspection MUST be read-only.
- Root in any UID slot MUST classify as PRIVILEGED.
- Any active inheritable, permitted, effective, or ambient capability MUST classify as PRIVILEGED.
- A bounding set alone MUST NOT be treated as an active capability grant.
- Missing or malformed required evidence MUST classify as UNKNOWN.
- The provider MUST NOT invoke sudo, pkexec, a shell, or any helper.
- This inspector MUST NOT authorize protected operations or claim process containment.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| UID source | `os.getresuid()` | `id` subprocess | No shell/process boundary |
| Capability source | `/proc/self/status` | `capsh`/external command | Direct read-only kernel interface |
| Unknown evidence | UNKNOWN | Default UNPRIVILEGED | Fail closed |
| Elevation | Never request | sudo/pkexec/helper | Product Owner constraint |

## 8. Verification plan

| Test | Expected result |
|---|---|
| Non-root UID + empty active sets | UNPRIVILEGED |
| Root in any UID slot | PRIVILEGED |
| Non-empty active capability set | PRIVILEGED |
| Bounding set only | UNPRIVILEGED |
| Missing/malformed capability evidence | UNKNOWN |
| UID inspection error | UNKNOWN |
| Non-Linux platform | UNSUPPORTED |

Tests use synthetic UID/capability fixtures; native Ubuntu CI will separately exercise the host read path.

## 9. Privacy, logging, and retention

No persistent data, logs, network calls, or raw procfs content. Only stable reason/evidence codes are returned.

## 10. Residual risks and decisions required

- Process-tree containment via delegated cgroup v2 remains unimplemented and must remain UNSUPPORTED until verified.
- Native Ubuntu CI proves hosted-runner behavior only; physical Linux acceptance remains pending.
- A future non-elevated backend guard must consume this status conservatively and must not interpret UNKNOWN as safe.

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases covered
- [x] Security invariants testable
- [x] Positive and negative tests defined
- [x] Native platform evidence identified
- **Disposition:** Implementation slice; not an independent security review or production approval.
