# AWF-C04 — Windows Adapter Contract Gap Analysis

**Status:** Engineering analysis on branch feat/AWF-C04-windows-compatibility-adapters  
**Base:** 9dc675b153848f9bfe9062eccf8f80d5464b2ae7  
**Threat model:** docs/threat-models/AWF-C04-WINDOWS-COMPATIBILITY-ADAPTERS.md

## Executive finding

C02 provides useful OS-neutral contracts, but the current Windows implementation seams do not map one-to-one to every v1.0 protocol. A direct mechanical wrapper would either misrepresent behavior or weaken a security invariant. C04 must therefore introduce narrow, semantically accurate adapter boundaries and preserve legacy call paths until conformance and native Windows tests prove equivalence.

## Existing implementation map

| Concern | Current implementation | Existing boundary | Gap |
|---|---|---|---|
| Job database protection | LinuxSecureStorage / WindowsSecureStorage in platform_storage.py | SecureStorageAdapter.protect_database(path) with a lifetime lease | This is a database-file-set lease, not the key/value SecureStateStorage port in C02. Do not conflate them. |
| Authenticator secret protection | WindowsDpapiProtector and EncryptedTotpSecretFileStore in authenticator.py; WindowsSecretFile for owner-only file I/O | Local SecretProtector protocol with protect(bytes)/unprotect(bytes) | C02 SecretProtector adds a required purpose argument. A no-op purpose wrapper would be misleading; using DPAPI entropy changes ciphertext compatibility and needs an explicit envelope migration design. |
| Process containment | WindowsJobObject in process_containment.py | Concrete Job Object object | C02 ProcessSupervisor.start/terminate/inspect cannot represent create-suspended → assign-to-job → resume ordering. A separate containment protocol is required. |
| Backend privilege | is_current_process_elevated() / enforce_backend_not_elevated() in runtime_privilege.py | Function-level guard | C02 PrivilegeInspector returns string state and elevation request boolean; current behavior is an effective-token check and explicitly prohibits backend elevation. |
| WinGet install/uninstall | winget_execution.py / winget_uninstall_execution.py | Fixed Windows functions called by workers | C02 SoftwareInstaller accepts opaque artifact/installation IDs, but no adapter-owned resolver maps those IDs to immutable approval bindings. Do not invent a lookup or bypass existing workers. |

## Required adapter design

### 1. Secure storage and secret protection

- Keep WindowsSecureStorage as the database protection implementation; do not replace handle/DACL checks with generic chmod or a simple path wrapper.
- Keep WindowsSecretFile as the file-system boundary for the authenticator envelope.
- Resolve the C02 purpose-aware SecretProtector contract without silently ignoring purpose.
- Preserve ability to read existing version-1 DPAPI ciphertext. Any new entropy/purpose binding must use a versioned envelope and explicit migration tests; no plaintext fallback and no destructive migration.
- Do not change owner binding, enrollment, TOTP replay protection, file ACL, or authenticator lifecycle semantics.

### 2. Process containment and privilege

- Add a dedicated protocol for containment of an already-created suspended native process. It must expose assignment, termination, wait-for-empty, close and open-state semantics; it must not pretend to create arbitrary processes.
- The caller remains responsible for fixed executable/argv and CREATE_SUSPENDED. Resume is allowed only after assignment succeeds.
- Keep WindowsJobObject's kill-on-close and DIE_ON_UNHANDLED_EXCEPTION limits.
- Expose privilege as an explicit typed observation. Windows token query, incomplete result, and handle-close failure remain fail-closed. No elevation request API should be introduced because backend elevation is prohibited.

### 3. WinGet integration

- Preserve exact install manifest, hash, signer-integrity evidence, package/version/scope, approval digest, executable resolution and argument construction.
- Preserve no-shell CreateProcessW, suspended process creation, Job Object assignment before ResumeThread, timeout/cancellation and post-condition verification.
- Do not introduce Publisher Verification. Authenticode integrity is not publisher identity verification.
- Only create a SoftwareInstaller adapter once an owner-scoped, backend-owned artifact resolver exists. Until then, keep worker dispatch and existing fixed WinGet functions intact; do not add an opaque-ID map with invented persistence.

## Implementation sequence

1. Contract additions/tests for containment and typed privilege observations, with no runtime wiring or behavior change.
2. Purpose-aware DPAPI compatibility design and envelope tests, then adapter implementation only after v1 ciphertext compatibility is proven.
3. WinGet provider boundary at the existing worker seam, with zero-dispatch tests for missing/invalid approval and native Windows verification.
4. Integrate only after each adapter passes focused contract tests and the matching Windows workflow.

This sequence may require splitting the original 8-SP C04 scope into independently reviewable subcards. No subcard may enable a new capability or change machine behavior.

## Verification matrix

- Backend: test_platform_ports.py, test_platform_storage.py, test_windows_secret_storage.py, test_runtime_privilege.py, test_process_containment.py, test_winget_adapter.py, test_winget_execution.py, plus affected worker/approval tests.
- Static: Ruff across backend source and tests.
- Native Windows: windows-process-containment.yml and windows-winget-adapter.yml whenever their path filters match; also windows-authenticator.yml when authenticator/secret storage paths change.
- Required CI is exact-head evidence. Linux/macOS mocks are not evidence of Windows ACL, DPAPI, token, Job Object or WinGet behavior.
- No live package installation or uninstall is part of test execution.

## Stop conditions

Stop and report BLOCKED if purpose-aware secret protection cannot preserve existing ciphertext; if process containment ordering cannot be represented without changing execution semantics; if any adapter would need to invent owner/approval state; or if matching native Windows CI is unavailable. Independent Security Review is not a mandatory C04 gate per Product Owner decision (2026-12-16).


## Implementation outcome — 2026-12-16

The remaining adapter boundaries were implemented in PR #298: purpose-bound DPAPI adapter (kept separate from the legacy v1 authenticator store), suspended-process containment protocol, and approved WinGet execution port. Exact-HEAD Core CI, Windows Authenticator DPAPI, Windows Process Containment, Windows WinGet Adapter, and CodeQL checks passed for `5a10d59797d850673c632eee25b6ab2661bf88e0`. No live approved installation was performed. Independent Security Review is not a mandatory C04 gate per Product Owner decision.
