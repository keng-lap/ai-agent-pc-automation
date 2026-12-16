# Threat Model — AWF-C04 Windows Compatibility Adapters

- **Status:** Engineering threat model — implementation and CI evidence recorded; independent review is not a C04 release gate
- **Author:** AI implementation agent
- **Independent reviewer:** Not performed; not required by Product Owner decision (2026-12-16)
- **Date:** 2026-12-16
- **Base commit:** 9dc675b153848f9bfe9062eccf8f80d5464b2ae7
- **Scope:** Extract existing Windows secure storage, secret protection, privilege inspection, process containment and WinGet behavior behind typed platform contracts without changing behavior.
- **Applicable decisions / phase documents:** ADR-002, ADR-003 and ADR-005 accepted; C02 platform-port contract v1.0; C03 workflow contracts; Product Owner decision disabling Publisher Verification; AGENTS.md; docs/SECURE-DEVELOPMENT-STANDARD.md; .agents/skills/windows-safety/SKILL.md.

## 1. Intended behavior and non-goals

The intended result is a set of Windows-specific adapters that satisfy explicit OS-neutral contracts while preserving the existing Windows 11 behavior. Existing implementations remain the source of truth for ACL/DACL verification, DPAPI/secret handling, process token inspection, Job Object containment and exact-artifact WinGet install/uninstall.

This task is an adapter-boundary refactor only. It does not authorize new execution capabilities, live installation/removal, privilege elevation, new providers, changes to approval/TOTP, new persistence formats, or enabling macOS/Linux implementations. It does not add Publisher Verification.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| User-bound secrets and TOTP material | Account compromise if exposed or moved across users | Existing DPAPI/owner-bound protection; fail closed; no plaintext fallback |
| SQLite Job Store and sidecars | Contains operational state and approval/job metadata | Existing Windows owner SID, protected DACL, reparse-point and handle/lease protections |
| Process handles and descendants | Uncontained processes can outlive cancellation or timeout | Create suspended, assign to kill-on-close Job Object, resume only after successful assignment |
| Exact install/uninstall approval binding | Wrong package/version/target could cause unauthorized change | Preserve immutable backend approval binding and exact parameters |
| Backend privilege state | Elevated backend expands impact of a compromise | Query effective token; uncertainty or query/cleanup failure fails closed |
| Installer artifact and manifest | Tampering can redirect or replace approved software | Preserve exact manifest URL/hash and Authenticode integrity checks; no Publisher identity check |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| User / authenticated owner | Trusted for explicit intent, not for raw input correctness | Requests and approval | Existing authentication, exact-action approval and TOTP |
| Frontend | Untrusted presentation | API requests and displayed state | Backend revalidation; client state never grants authority |
| Backend policy/approval | Authority boundary | Immutable approved action | Owner, tool, target and canonical parameter binding |
| Windows adapter | Privileged OS boundary | Native handles, ACLs, token and process operations | Fixed implementation, strict types, fail-closed native errors |
| WinGet process | External executable | Exit code and process lifecycle | Fixed per-user executable, fixed argv, no shell, suspended start and Job Object containment |
| Filesystem / Windows kernel | OS security boundary | File paths, handles, DACLs, reparse metadata | Handle-based verification, owner SID, protected DACL, no unsafe path fallback |

## 4. Data-flow trace

1. Existing API receives an authenticated request and validates backend-owned schemas.
2. Existing policy and exact-action approval bind the owner, operation and immutable package/target parameters.
3. Existing worker consumes the approved binding; this task must not change the approval, queue or dispatch decision.
4. Storage and secret adapters receive only typed keys/bytes/paths and use the existing Windows-native owner/ACL/DPAPI controls.
5. Process containment receives a native process handle only after the executable and argument vector have been fixed by backend code. A process created suspended must not resume before successful Job Object assignment.
6. WinGet consumes the exact locally prepared manifest; package ID/version, URL and SHA-256 remain bound to approval evidence.
7. Existing post-condition verification and audit behavior remain unchanged. This task adds no new event persistence or external data flow.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Adapter silently falls back to plaintext or weaker storage | Native API unavailable or refactor error | Secret disclosure | Fail closed; preserve owner-bound protection; no fallback | SEC-01, SEC-02 | Native Windows CI required |
| T-02 | Path/reparse/ACL race redirects sensitive storage | Attacker can influence filesystem namespace | Cross-user access or overwrite | Preserve pinned handles, owner SID and DACL checks | STO-01..STO-04 | OS-specific behavior needs Windows runner |
| T-03 | Process resumes before containment is established | Adapter reorders lifecycle operations | Child process escapes timeout/cancel cleanup | Suspended-create → assign → resume ordering is mandatory | PROC-01..PROC-04 | Native Job Object behavior requires Windows CI |
| T-04 | Privilege inspection failure is interpreted as unprivileged | Token API failure or incomplete record | Backend runs with unknown elevated state | Unknown/error fails closed; close native handles | PRIV-01..PRIV-03 | Windows token query runner evidence |
| T-05 | Adapter changes exact installer arguments or executable resolution | Refactor changes argv/path logic | Wrong software or altered install scope | Preserve exact WinGet alias, manifest, argv and approval digest | WINGET-01..WINGET-04 | Native WinGet not executed in tests |
| T-06 | Capability availability is treated as authorization | New adapter is wired into dispatch | Unauthorized machine change | Discovery remains separate from policy/approval; no dispatch changes | AUTH-01..AUTH-03 | Requires call-site diff review |
| T-07 | Publisher Verification is reintroduced | Refactor adds signer/publisher identity comparison | Violates explicit Product Owner decision and can reject packages | Preserve SHA-256 and Authenticode integrity only; no publisher identity comparison | WINGET-05 | Review exact diff and workflow logs |

## 6. Security invariants

- Windows storage and secret adapters MUST fail closed if owner, ACL, handle, DPAPI or native API state cannot be verified.
- No plaintext secret fallback, weaker generic permission fallback, or implicit OS substitution is permitted.
- Sensitive filesystem operations MUST retain handle-based path/reparse validation and owner/DACL checks.
- A process MUST remain suspended until successful assignment to a kill-on-close Job Object.
- Process timeout/cancellation MUST terminate and observe the entire contained process tree before reporting completion.
- Backend privilege inspection MUST fail closed on API, incomplete-record or handle-cleanup failure.
- WinGet executable resolution, manifest contents, argument order, exact approval binding and post-condition checks MUST remain unchanged.
- Capability discovery MUST NOT authorize or dispatch any side effect.
- This task MUST NOT add Publisher Verification or change any approval/TOTP gate.
- No live PC operation, new provider, external destination or new persistent data is introduced.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Storage | Preserve existing WindowsSecureStorage and WindowsSecretFile semantics behind typed boundaries | Generic chmod-only or plaintext fallback | Windows ACL and handle semantics are not POSIX equivalents |
| Process | Use a containment-specific protocol preserving suspended process lifecycle | Force current start/terminate/inspect protocol onto Job Object semantics | Existing WinGet path relies on assignment before resume |
| Privilege | Wrap the existing effective-token query; represent uncertainty as error/UNKNOWN | Treat non-Windows or query failure as not elevated | Prevent fail-open privilege assumptions |
| Installer | Keep WinGet execution implementation and immutable approval inputs intact; adapter boundary only | Generic model-selected executable/arguments | Preserve fixed executable and exact-artifact policy |
| Rollout | Windows only; no capability enablement changes | Claim cross-platform parity from mocks | Native platform behavior requires native evidence |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| SEC-01 | Secret protect/unprotect round trip for current user | Existing format and behavior preserved | Backend tests + Windows CI |
| SEC-02 | DPAPI/native API unavailable or wrong owner | Fail closed; no plaintext write | Backend negative tests + Windows CI |
| STO-01 | Valid owner-only database and sidecars | Lease acquired and verified | Windows process-containment workflow |
| STO-02 | Reparse point, wrong SID, broad DACL, unsupported ACE | Reject before SQLite access | Windows process-containment workflow |
| PROC-01 | Valid suspended process assignment | Assign succeeds before resume | Windows process-containment workflow |
| PROC-02 | Invalid/unsuspended handle or assignment failure | Fail closed; never resume | Unit tests with spies + Windows CI |
| PROC-03 | Timeout/cancel with descendant | Entire job reaches zero active processes | Native Windows Job Object test |
| PRIV-01 | Non-elevated/elevated token | Accurate token result | Windows native test |
| PRIV-02 | Token query failure/incomplete record/close failure | Raise fail-closed error | Unit tests with fakes |
| WINGET-01 | Exact approved install manifest and arguments | Byte/argument contract unchanged | Backend tests + Windows WinGet workflow |
| WINGET-02 | Tampered manifest or changed approval digest | Reject before process creation | Negative tests; zero process creation calls |
| WINGET-03 | Timeout/cancel | Job terminated and observed empty | Windows native tests |
| WINGET-04 | Uninstall exact package/version/source/scope | Existing argv preserved | Backend tests + Windows CI |
| WINGET-05 | Publisher identity mismatch or absent metadata | No Publisher Verification gate is added | Contract/code review; integrity checks remain |
| AUTH-01 | Capability AVAILABLE without approval | No side-effect handler call | Spy-based zero-call test |
| AUTH-02 | Wrong owner or altered parameters | Reject before adapter invocation | Existing approval/API tests |
| AUTH-03 | Unknown provider or contract | Fail closed | Platform-port tests |

## 9. Privacy, logging, and retention

No new data collection, persistence, event stream, telemetry, provider, or external destination is introduced. Secrets, tokens, OTPs, key material, installer URLs containing sensitive query data, and raw native exception text must not be logged. Existing bounded/redacted operational logs remain authoritative.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Expiry / revisit trigger |
|---|---|---|---|---|
| Native Windows behavior cannot be proven on non-Windows CI | High confidence limitation | Require applicable Windows Actions workflows on exact PR HEAD | Product Owner / CI | Before merge |
| Independent review was not performed | Accepted process limitation | Product Owner explicitly removed it as a C04 approval/merge/closure gate; automated CI and native Windows tests remain required | Product Owner | Revisit only if scope or risk changes |
| Existing port shape may not express suspended-process containment | Design gap | Add a separate narrow containment protocol; do not weaken lifecycle ordering | Engineering | Before wiring WinGet through port |

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow drafted
- [x] Threats and abuse cases identified
- [x] Security invariants are testable
- [x] Negative tests are defined
- [x] Platform-specific evidence is identified
- [x] Residual risks and approvals are explicit
- **Engineering disposition:** Implementation completed in PR #298; exact-HEAD Core CI, Windows Authenticator DPAPI, Windows Process Containment, Windows WinGet Adapter, and CodeQL workflows passed.
- **Review note:** This document is an engineering-authored threat model, not an independent security review. The Product Owner decided independent review is not a mandatory C04 gate.
- **Operational limitation:** Live approved installer execution was not performed; this document does not claim live-install verification.


## 12. Product Owner decision — 2026-12-16

Independent Security Review is removed as a mandatory C04 implementation, merge, and closure gate. This is a process decision, not a claim that an independent review occurred. The security invariants and automated/native Windows verification requirements in this document remain in force. Live approved installer execution remains unverified.
