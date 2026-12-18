# AWF-C10 — Windows WinGet Installer Provider Boundary

**Status:** Windows provider implementation evidence and integration contract; Linux/macOS providers remain gated.  
**Base:** `72c0badf9001a719c57e27f848ec7bfb17928915`  
**Related:** #288 (C10), #280 (C02), #282 (C04), #285 (C07), #286 (C08), #287 (C09), #303 (C09-WIN).

## 1. Scope and decisions

This increment records the Windows-first installer provider boundary already implemented by the bounded WinGet install/uninstall paths. It does not enable a new live-install capability, change package-source policy, or claim macOS/Linux installation support.

- **Windows source:** WinGet only. A package candidate is not approval.
- **Native execution provider:** `WindowsWinGetExecutionAdapter`, behind `ApprovedWinGetExecutionPort`.
- **Approval authority:** backend policy + exact-action approval + durable owner-bound reservation. Provider availability is not authorization.
- **Installer trust:** exact pinned WinGet manifest SHA-256 and valid Authenticode integrity/signature-chain checks. Do not add Publisher Verification or compare Publisher text with signer identity.
- **Privilege:** backend remains unprivileged. No UAC, sudo, helper elevation, or privilege inference.
- **Other operating systems:** Linux/macOS package managers are not selected or enabled by this document. Their source, identity, trust, permission, recovery, and native process-containment contracts require separate decisions and native evidence.

## 2. Existing Windows execution path

### Install

1. Backend discovery resolves a WinGet package candidate and records source, exact Package ID, version, architecture, scope, installer type/URL, manifest commit and SHA-256 evidence.
2. An immutable `VerifiedPackageEvidence` is included in `InstallApprovalBinding`. Its canonical approval digest covers the evidence, including `source=winget`, Package ID, version, architecture, scope, installer URL/hash and manifest evidence.
3. Exact-action approval is reserved transactionally. The durable install job stores the owner ID, reservation ID, action digest and immutable binding JSON. The reservation and one-use real-install release authorization are created in the same transaction.
4. The worker atomically claims one queued job, validates the binding digest and freshness, checks the exact package precondition, stages the pinned manifest/installer, and rechecks staging availability.
5. Immediately before dispatch, the worker consumes the one-use release authorization bound to owner, plan, Package ID, version and action digest.
6. `ApprovedWinGetExecutionPort` receives the validated immutable binding and prepared manifest. `WindowsWinGetExecutionAdapter` delegates to the fixed WinGet execution implementation; it does not accept a shell command or model-supplied executable.
7. The existing Windows execution path uses contained process creation and bounded timeout/cancellation. The worker verifies the exact approved Package ID/version/scope after execution. Ambiguous outcomes become UNKNOWN; the worker does not blindly retry.

### Uninstall

1. The immutable `SoftwareUninstallApprovalBinding` binds action, plan digest, candidate ID, Package ID, exact version, source and scope.
2. The durable uninstall job stores the owner-scoped binding. The worker claims one job, validates the digest and exact installed-inventory match, then calls the same fixed Windows WinGet provider boundary.
3. The worker performs bounded post-condition verification. Confirmed absence is success; a package still present is failure; an ambiguous inventory result is UNKNOWN.

### Provider boundary decision

The C02 `SoftwareInstaller` protocol currently accepts opaque string IDs. Wiring a native adapter directly to that shape would require an ID resolver and could accidentally create a second approval/dispatch path. Do not add a process-local opaque-ID map or duplicate persistence.

For this Windows increment, keep the existing, semantically narrower `ApprovedWinGetExecutionPort` at the worker boundary: the durable queue is the source of the owner-bound immutable approval payload, the worker validates it, and the provider receives only that validated binding plus a prepared manifest. Any future generic `SoftwareInstaller` adapter must be introduced only with an explicit resolver contract that reuses the durable owner-scoped job/approval records and proves zero dispatch for missing, foreign-owner, stale, mismatched, or replayed artifacts.

## 3. Security invariants

- No package-manager process is launched before exact-action approval and one-use release authorization.
- Approval binds the approved package source (`winget`) and exact package/version/architecture/scope; any material change invalidates the digest.
- Provider methods accept typed backend objects, never arbitrary command strings, shell fragments, executable paths or model-selected handler names.
- WinGet manifests and installer artifacts are pinned and verified before dispatch.
- Publisher Verification is not performed; signer integrity is not represented as publisher identity.
- The backend never elevates. Unsupported or uncertain privilege/process-containment state fails closed.
- Timeout, cancellation, lost lease, ambiguous exit and ambiguous post-check never trigger automatic retry.
- Install/uninstall outcomes remain item-scoped; a failure or UNKNOWN result must not silently authorize or block unrelated independent items contrary to the bundle dependency policy.
- Tests use synthetic fixtures and spies only. No live software installation or removal is part of CI.

## 4. Test and CI evidence map

| Concern | Existing evidence |
|---|---|
| Exact install approval digest and evidence validation | `tests/backend/test_software_install_api.py`, `tests/backend/test_software_approval_api.py` |
| Durable owner-scoped approval/job reservation and immutable binding | `tests/backend/test_approval_reservation_store.py` |
| WinGet manifest pinning, exact package/version/scope and staging | `tests/backend/test_winget_adapter.py`, `tests/backend/test_software_staging.py` |
| Fixed Windows install execution and containment | `tests/backend/test_winget_execution.py`, `tests/backend/test_process_containment.py` |
| Install worker authorization, one-shot dispatch and post-check | `tests/backend/test_software_install_worker.py` |
| Exact uninstall binding, worker dispatch and post-check | `tests/backend/test_software_uninstall_approval.py`, `tests/backend/test_software_uninstall_worker.py` |
| Native Windows package-manager adapter | `.github/workflows/windows-winget-adapter.yml` |
| Installer integrity | `.github/workflows/windows-installer-integrity.yml` |
| Core backend/frontend regression | `.github/workflows/ci.yml` |

Relevant merged platform prerequisites:
- C02 contract: PR #294, merge commit `53042392c7916c271be8b46cd93f3fbbfca6ef82`.
- C04 Windows compatibility increments: PRs #297 and #298; PR #298 merge commit `ae2913496179303ff48342dc3eb56df82b068752` is the purpose-bound DPAPI adapter increment.
- C07 native CI foundation: PR #300, merge commit `6443230b0bd47b134a108f29132110a2d8e3fb17`.
- C05 Linux secure-storage POC: PR #301, merge commit `e09f030e80d328d0147dbfee1242920159e77f57`.
- C06 macOS Keychain POC: PR #302, merge commit `7b681885be774f250e77fd66afae55c1662c0311`.
- C09 Windows process supervisor: PR #309, merge commit `72c0badf9001a719c57e27f848ec7bfb17928915`; Product Owner Windows 11 tests passed separately.

This table is a source/test map, not a claim that all tests were rerun by this documentation PR. Exact-head checks for this PR must be recorded separately.

## 5. Remaining gates — do not mark C10 fully complete yet

1. **C04 live approved-install acceptance:** the existing issue #282 still records the approved real-install acceptance as unverified. Do not perform a live install without a separate package-specific Product Owner authorization.
2. **C08 production providers:** Linux/macOS POCs do not equal production secure-state/secret providers. Keep those capabilities unavailable until OS-specific provider, lifecycle, recovery and failure tests pass.
3. **C09 Linux/macOS:** Windows process supervision is merged; Linux/macOS process-containment and privilege providers remain separate native gates.
4. **Linux/macOS installer source policy:** no apt/dnf/Homebrew or other source is enabled by this increment. Require a source-specific Product Owner decision and trust/approval design before implementation.
5. **Physical-device acceptance:** hosted native runners provide CI evidence only. Physical Linux/macOS acceptance remains Not Tested / Pending until devices are available.

## 6. Rollback

This document changes no runtime behavior, persistent data, provider enablement, package-source policy or machine state. Reverting this document is sufficient to roll back the documentation-only increment.
