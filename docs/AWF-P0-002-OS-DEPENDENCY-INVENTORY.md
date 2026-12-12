# AWF-P0-002 — OS-Specific Dependency and Assumption Inventory

**Status:** Discovery in progress — source and workflow inspection  
**Baseline:** `main` at `944d50e9be60e399ccaa638ef225678cb0990518`  
**Task:** [#269 — Inventory Windows-specific dependencies and OS assumptions](https://github.com/keng-lap/ai-agent-pc-automation/issues/269)  
**Architecture prerequisite:** [#268 / PR #274](https://github.com/keng-lap/ai-agent-pc-automation/pull/274)  
**Scope guard:** This document records current behavior. It does not authorize implementation, refactoring, real machine actions, or a claim of cross-platform support.

## 1. Executive findings

The current product is Windows-first, not yet a complete cross-platform application.

- **Windows:** The most complete platform path. Real software installation/uninstallation, WinGet discovery/execution, Windows user-scoped secret storage, UAC privilege inspection, process containment, and native SQLite ACL protections depend on Windows APIs.
- **Linux:** A dedicated secure SQLite storage adapter exists and has source-level tests. This is a narrow capability, not proof that the complete backend, agent, installer, packaging, or desktop workflow is Linux-ready.
- **macOS:** The SQLite secure-storage factory explicitly rejects macOS because the required native ACL and handle-based path-race protections have not been implemented/reviewed. No complete macOS runtime path is established by this inventory.
- **Cross-platform architecture:** A platform-adapter seam already exists for secure SQLite storage. Other Windows-specific capabilities remain directly coupled to Win32/WinGet and need separate capability boundaries and product decisions before porting.
- **Security constraint:** Portability must not replace strong Windows controls with weaker generic file permissions, shell execution, or unverified platform behavior.

## 2. Classification legend

| Classification | Meaning |
|---|---|
| Core / OS-neutral | No material OS-specific behavior found in the inspected implementation; still requires runtime verification on target OS. |
| Windows Adapter | Explicit Win32/Windows API or Windows-only product dependency. |
| Linux Adapter | Explicit Linux implementation or Linux-only filesystem behavior. |
| macOS Adapter Gap | Explicitly unsupported or no reviewed native implementation found. |
| Conditional / Unresolved | Platform-dependent behavior exists but needs further source/runtime evidence before classification is final. |

## 3. Source-backed dependency inventory

| Area / source | Current behavior and dependency | Classification | Portability status / risk |
|---|---|---|---|
| [platform_storage.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/platform_storage.py) | Defines a narrow `SecureStorageAdapter` interface and separate Linux and Windows implementations. Linux uses owner/mode checks, symlink rejection and pinned file-entry verification. Windows uses pywin32 plus Win32/NT APIs, owner SID, protected DACLs, reparse-point rejection, pinned handles and SQLite sidecar checks. Factory explicitly rejects `darwin`. | Linux Adapter; Windows Adapter; macOS Adapter Gap | macOS is explicitly disabled pending native ACL and handle-based path-race protections. Do not infer that the Linux implementation can be reused unchanged on macOS. |
| [config.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/config.py) | Uses `LOCALAPPDATA` for Windows user-scoped state when present; otherwise falls back to repository-local `.agent-state`. Explicit state-path overrides are still subject to adapter checks. | Conditional / Unresolved | The non-Windows fallback is not proof of private, durable, correctly permissioned per-user state on Linux/macOS. Define OS-specific state roots only after adapter/security requirements are agreed. |
| [windows_secret_storage.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/windows_secret_storage.py) | Handle-based Windows secret-file storage. Requires pywin32 and Windows file/security APIs; rejects non-Windows execution and fails closed if APIs are unavailable. | Windows Adapter | No macOS/Linux equivalent is established here. Any replacement must preserve owner binding, ACL semantics, anti-reparse/path-race properties and fail-closed behavior. |
| [authenticator.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/authenticator.py) | Uses `ctypes.WinDLL` with Crypt32/Kernel32 and `CryptProtectData` / DPAPI for secret protection. | Windows Adapter | DPAPI is Windows-specific. Cross-platform secret storage needs a separately reviewed OS-native adapter; do not silently store plaintext or weaken secret protection. |
| [runtime_privilege.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/runtime_privilege.py) | Queries Windows process token elevation using Advapi32/Kernel32. Non-Windows returns `False`; Windows API/query failures raise an error. | Windows Adapter with OS-neutral caller contract | Returning `False` on non-Windows means “no Windows UAC elevation state”, not “the process is unprivileged” on Linux/macOS. A portable privilege model must not conflate different OS privilege models. |
| [process_containment.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/process_containment.py) | Implements Windows Job Objects with Win32 APIs, including process-tree containment and kill-on-close semantics. Constructor rejects non-Windows. | Windows Adapter | Linux cgroups/process groups and macOS mechanisms are not interchangeable without a threat-model and lifecycle review. No equivalent is established by this inventory. |
| [winget_inventory.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/winget_inventory.py) | Resolves the current user's WinGet alias under `LOCALAPPDATA/Microsoft/WindowsApps/winget.exe`; parses structured WinGet export data. | Windows Adapter | WinGet is the current package inventory source. Homebrew, apt/dnf and other package sources are not approved equivalents and require separate source, trust, package identity and approval contracts. |
| [winget_execution.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/winget_execution.py) | Windows-only execution. Resolves current-user WinGet alias, creates a suspended process with `CreateProcessW`, assigns it to a Windows Job Object before resuming, and enforces timeout/cancellation. Does not use cmd.exe or PowerShell. | Windows Adapter | Porting requires an OS-specific process-launch and process-tree containment adapter; do not replace with arbitrary shell commands. |
| [winget_uninstall_execution.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/winget_uninstall_execution.py) | Uses Windows process creation and the shared Windows Job Object containment path for uninstall execution. | Windows Adapter | Same package-manager and containment constraints as install; no macOS/Linux implementation found in the inspected source. |
| [winget_adapter.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/winget_adapter.py) | Locks and validates prepared WinGet manifests using Windows file APIs; manifest locking explicitly requires Windows. | Windows Adapter | Manifest identity, integrity, exact-action approval and safe file locking need equivalent platform-specific proof before supporting another package manager. |
| [software_install_api.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/software_install_api.py) | Real-install capability is gated by `sys.platform == "win32"` (and environment checks); Authenticode availability is also Windows-gated. | Windows Adapter | Current real-install path is not cross-platform. Product behavior must remain explicitly unavailable on unsupported OSes until a separately approved adapter exists. |
| [software_catalog.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/software_catalog.py) | Uses WinTrust/Crypt32 native APIs for Authenticode signature and certificate-integrity inspection. | Windows Adapter | macOS code-signing/notarization and Linux package-signature models differ. No equivalent trust contract is established here. |
| [storage_api.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/storage_api.py) | Enumerates Windows fixed logical drives using Kernel32 and reports capacity. Returns unavailable on non-Windows. | Windows Adapter | UI must handle capability-unavailable state; do not report an empty drive list as a successful cross-platform inventory. |
| [diagnostics_publisher.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/agent_backend/diagnostics_publisher.py) | Uses subprocess for bounded Git worktree operations and Windows Job Object containment for process descendants. | Windows Adapter + OS-neutral Git subprocess dependency | Git may exist cross-platform, but the current containment implementation is Windows-specific. A port must preserve bounded execution, cleanup and process-tree termination. |
| [pyproject.toml](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/src/backend/pyproject.toml) | Declares `pywin32>=311; sys_platform == 'win32'`; PyInstaller is an optional build dependency. | Conditional / Unresolved | Conditional pywin32 installation is appropriate for the Windows adapter, but packaging outputs and dependency resolution must be tested independently per OS. PyInstaller declaration alone does not establish distributable builds. |

## 4. OS capability snapshot

| Capability | Windows | Linux | macOS |
|---|---|---|---|
| Secure SQLite Job Store adapter | Implemented; native Windows ACL/handle checks | Implemented; private directory/file-mode and pinned-entry checks | Explicitly disabled |
| Authenticator secret protection | DPAPI + Windows secret-file controls | No reviewed equivalent established | No reviewed equivalent established |
| Process privilege inspection | Windows UAC token query | No equivalent model established; current function returns `False` | No equivalent model established; current function returns `False` |
| Process-tree containment | Windows Job Objects | No reviewed equivalent established | No reviewed equivalent established |
| Software catalog trust | WinTrust/Crypt32 Authenticode path | No reviewed equivalent established | No reviewed equivalent established |
| Package discovery/execution | Current-user WinGet | Not implemented in inspected path | Not implemented in inspected path |
| Storage capacity API | Windows fixed-drive enumeration | Returns unavailable | Returns unavailable |
| Full application support | Existing target platform; Windows 11 is documented target | Not established | Not established |

**Important:** “No reviewed equivalent established” means this discovery did not verify an equivalent implementation. It is not a claim that the operating system lacks such a capability.

## 5. Tests and CI evidence

### Core CI
[`.github/workflows/ci.yml`](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/.github/workflows/ci.yml) runs backend and frontend jobs on `ubuntu-latest` with Python 3.12 and Node 24. It runs backend pytest/Ruff, frontend unit tests, Playwright Chromium desktop/mobile E2E, UI evidence generation, and frontend build. This proves the Linux-hosted CI path for the selected tests; it does not prove Linux desktop packaging or native Linux process/security adapters.

### Windows native workflows
All five inspected Windows workflows use `windows-latest`. Their PR path filters are selective; the corresponding workflow is expected only when a changed path matches its filter (or the workflow file itself where listed).

| Workflow | Runner / trigger | Native evidence and commands |
|---|---|---|
| [windows-authenticator.yml](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/.github/workflows/windows-authenticator.yml) | `windows-latest`; PR path filters include authenticator, runtime privilege, Windows secret storage, auth/TOTP APIs/tests, software catalog and pyproject | Python 3.12; installs `src/backend[dev]`; parses the OAuth PowerShell setup script; runs `test_authenticator.py`, `test_step_up.py`, `test_totp.py`, `test_runtime_privilege.py`, and `test_software_catalog_windows.py`. |
| [windows-installer-integrity.yml](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/.github/workflows/windows-installer-integrity.yml) | `windows-latest`; PR path filters include software catalog/discovery/staging/evidence/approval/install API, runtime diagnostics, P6-609-C acceptance scripts and pyproject | Python 3.12; creates a venv; installs `src/backend[dev]`; runs `scripts/acceptance/P6-609-C/verify_installer_integrity.ps1`. Workflow description explicitly says manifest hash and Authenticode integrity without installing. |
| [windows-process-containment.yml](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/.github/workflows/windows-process-containment.yml) | `windows-latest`; broad PR path filters include storage, Job Store, process containment, diagnostics publisher, approvals, software worker and related tests | Python 3.12; installs backend dev dependencies; Ruff F checks; native authenticator/DPAPI tests; PowerShell acceptance-script validation; runs the listed lifecycle, storage, containment, WinGet, approval, install, diagnostics and worker pytest modules. |
| [windows-real-install-frontend.yml](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/.github/workflows/windows-real-install-frontend.yml) | `windows-latest`; PR path filters limited to real-install frontend components/tests and workflow | Node 24; `npm ci`, frontend unit tests and `npm run build`. This is Windows frontend verification, not Windows backend installer acceptance. |
| [windows-winget-adapter.yml](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/.github/workflows/windows-winget-adapter.yml) | `windows-latest`; PR path filters include WinGet adapter, approval, execution, tests and pyproject | Python 3.12; installs backend dev dependencies; runs `test_winget_adapter.py` and `test_winget_execution.py`. |

### Relevant test modules found
- [test_platform_storage.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/tests/backend/test_platform_storage.py) — Linux adapter tests and Windows native ACL integration tests use platform-specific skip conditions.
- [test_windows_secret_storage.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/tests/backend/test_windows_secret_storage.py) — Windows secret-storage native tests.
- [test_process_containment.py](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/tests/backend/test_process_containment.py) — Windows Job Object behavior and non-Windows rejection.
- Additional workflow-listed test modules cover authenticator/DPAPI, runtime privilege, WinGet adapter/execution, install integrity, durable Job Store and worker lifecycle.

### CI coverage conclusion
- Linux-hosted Core CI exists and exercises the current backend/frontend test suites.
- Windows-native workflows exist for selected sensitive components and run on Windows runners.
- No macOS CI workflow was present in the inspected `.github/workflows/` directory listing.
- No dedicated macOS native acceptance path was identified. A future macOS release cannot be considered verified until native runner coverage and target-device acceptance are defined.
- Workflow path filters matter: a passing Core CI run does not replace a Windows-specific workflow that should have triggered for changed Windows adapter paths. Conversely, documentation-only changes should not be described as having run all Windows-specific workflows.

## 6. Legacy assumptions and decision conflicts

1. [README.md](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/README.md) describes the application as automating an “local Windows 11 PC”. This is an accurate statement of the current target, but it conflicts with the new intended Windows/macOS/Linux product direction if read as a permanent platform restriction. The product/roadmap docs need an explicit migration-state update after the architecture ADR is approved.
2. [GEMINI.md](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/GEMINI.md) contains a legacy workflow description that requires Publisher Trust fingerprint matching. This conflicts with the Product Owner's later binding decision to disable Publisher Verification. The current `AGENTS.md` decision and [P6-609 decision record](https://github.com/keng-lap/ai-agent-pc-automation/blob/944d50e9be60e399ccaa638ef225678cb0990518/docs/P6-609-PUBLISHER-VERIFICATION-DECISION.md) supersede the stale text. This inventory does not change behavior; a separate documentation reconciliation task should be considered.
3. The `software_install_api.py` proposal docstring also uses wording about publisher identity. Verify the actual code path against the binding decision; do not infer from the docstring. No Publisher Verification check may be reintroduced.
4. Historical Phase 2 documentation contains a static guard against importing subprocess/ctypes/winreg in the early backend. Later, explicitly bounded Windows adapters legitimately use native APIs. Treat the current secure-development standard and approved capability decisions as authoritative; do not apply the historical Phase 2 restriction indiscriminately to the reviewed Windows adapter modules.

## 7. Migration constraints and risks

- Keep OS-native operations behind narrow typed interfaces. The existing `SecureStorageAdapter` is a useful precedent, not a mandate to create generic abstractions for every module.
- Model capability availability explicitly per OS. Avoid silently returning success-shaped empty data when a capability is unsupported.
- Preserve Windows security invariants during refactors: current-user ownership, protected DACLs, reparse-point rejection, DPAPI, exact-action approvals, Authenticode integrity (without Publisher Verification), suspended-process containment, bounded execution, cancellation and fail-closed behavior.
- Do not map Windows UAC elevation directly onto Unix root/sudo semantics. They have different privilege and consent models.
- Do not assume Windows filesystem guarantees map to POSIX permissions or vice versa. Validate symlink, hard-link, mount, ACL, inode/handle and SQLite sidecar behavior on each target OS.
- Package-manager support is a product/security capability, not merely a command adapter. Each OS requires explicit package identity, source trust, version/hash/signature, approval binding, execution containment and post-install verification contracts.
- Cross-platform frontend buildability does not establish backend runtime, secret-storage, process-containment, installer, or desktop packaging support.

## 8. Open questions for architecture ADRs

- What is the supported macOS security primitive for user-scoped secret storage and SQLite file protection, including race-resistant path/handle verification?
- What is the Linux secret-storage contract (e.g. supported desktop secret service) and what is the fail-closed behavior on headless systems?
- Which OS-specific process containment mechanisms can meet the same lifecycle and kill-tree requirements?
- Will package installation remain Windows-only initially, with macOS/Linux capabilities explicitly unavailable, or are separate package-manager adapters in scope for a later phase?
- What are the supported installation modes and per-user state roots on each OS?
- Which OS/version/architecture combinations are release targets, and which are merely development/test environments?
- Which native CI runners and hardware acceptance tests are required for each release target?

## 9. Next work

1. Complete P0-001 review and accept the architecture map; PR #274 CI is green on its current HEAD but remains Draft/unmerged.
2. Finish inspection of remaining native imports/paths and packaging scripts; Windows workflow path filters and test commands have been inspected.
3. Reconcile the stale Publisher Trust wording in a separately scoped documentation task, respecting the Product Owner's explicit no-Publisher-Verification decision.
4. Complete the source-linked inventory and review it against the secure-development standard.
5. Use the verified inventory as input to P0-005 target architecture ADRs; do not begin portability refactors from assumptions.

## 10. Handoff state

- **Branch:** `docs/AWF-P0-002-os-dependency-inventory`
- **Base:** `main` at `944d50e9be60e399ccaa638ef225678cb0990518`
- **Changed files:** This inventory document only.
- **Completed:** Initial source-backed classification and cross-platform gap analysis.
- **Verification:** Source inspection only; no local tests run and no runtime behavior changed.
- **CI:** To be recorded against the PR HEAD after the documentation PR is opened.
- **Remaining:** Finish workflow/test/packaging inspection, review P0-001 acceptance, revise findings as needed, then request review. Do not merge without explicit Product Owner approval.
