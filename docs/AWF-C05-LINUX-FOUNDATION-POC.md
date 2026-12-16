# AWF-C05 — Linux Foundation POC (Ubuntu 24.04)

**Status:** POC in progress; no production support claim  
**Target environment:** GitHub-hosted native `ubuntu-24.04` runner; record exact image/architecture in each run  
**Base commit:** `05ba83adda429eb49d39aaae5e7d99ffcd2228a4`  
**Related:** #283, #285, #272, #280, #282  
**Scope:** Linux-only proof of concept. No runtime wiring into existing Windows flows.

## 1. Objective and observable acceptance

Prove a bounded Linux foundation without requiring a physical Linux machine or a full VM on the Product Owner's 8 GB Windows 11 laptop.

- Demonstrate Linux native secret protection using a real Secret Service provider on a native Ubuntu runner.
- Demonstrate private local SQLite state permissions and symlink/sidecar rejection using the existing Linux adapter.
- Record process lifecycle, desktop lifecycle and packaging findings; mark any behavior not demonstrated as a release blocker.
- Keep the provider isolated from production composition until separate platform conformance and release gates pass.

Evidence labels are kept distinct: `CI Verified (native runner)`, `WSL2 Smoke Tested`, and `Physical Device Verified`. This POC can establish only the first label. WSL2 and physical Linux device evidence are not claimed.

## 2. Candidate evaluation

### Selected POC candidate: Secret Service over D-Bus

- Provider: GNOME Keyring Secret Service on the Ubuntu 24.04 CI runner.
- Client: Python `SecretStorage` 3.5.x (BSD-3-Clause), declared only for Linux.
- Protocol: Freedesktop Secret Service API over the user's D-Bus session bus.
- Secret protection: a random 256-bit data-encryption key stored as a secret item in the default collection; application payloads are encrypted with AES-256-GCM and purpose-bound associated data before leaving the process.
- Collection selection: use only the existing `default` alias. Do not create a collection or silently select the temporary `session` collection.
- Unlock behavior: never call `unlock()` from a background path. A locked collection reports `NEEDS_PERMISSION`; missing service, missing default collection, unavailable D-Bus, or unsupported encrypted sessions fail closed.
- Transport: require SecretStorage's encrypted DH session. SecretStorage can fall back to a plain session when a service does not support DH; this POC rejects that mode before transferring the master key or protected payload.
- Attributes: store only stable, non-sensitive lookup metadata (application ID, key purpose, key version). Never store usernames, tokens, passwords, or user-provided data in lookup attributes.
- Initialization: explicit POC/setup operation only. `protect()` and `unprotect()` never auto-create, rotate, reset, or migrate the master key.

### Independent usage evidence

- Python `keyring` maintains a Secret Service backend that uses SecretStorage for D-Bus access and keyring item operations.
- Mistral Vibe declares `secretstorage==3.5.0` for Linux in its application dependencies.
- These demonstrate independent use of the client library, not proof that this repository's intended workflow works. The local POC must still pass the native Ubuntu end-to-end test.

### Alternatives and disposition

| Candidate | Disposition | Reason |
|---|---|---|
| Secret Service / GNOME Keyring | PILOT | Standard D-Bus contract; available across GNOME, KWallet and KeePassXC providers; user-session and unlock behavior must be handled explicitly. |
| KWallet direct API | DEFER | Adds a KDE-specific integration; prefer the Secret Service compatibility surface first. |
| KeePassXC Secret Service | DEFER | Supported provider option, but requires user configuration and an unlocked vault; not the default provider assumption. |
| Encrypted file fallback | REJECT for this secret path | Would introduce a second key-management mechanism and risk silently weakening the native provider requirement. |
| Plaintext file / environment fallback | REJECT | Violates the fail-closed secret protection contract. |

## 3. Existing Linux state-storage evidence

`agent_backend.platform_storage.LinuxSecureStorage` already:
- rejects symlinked parent/database entries;
- requires current-user ownership;
- creates/validates a private parent directory (mode 0700);
- verifies the database and SQLite WAL/SHM/journal entries without following symlinks;
- re-verifies sidecars for the protection lease lifetime.

The existing Linux-specific tests run on the native Ubuntu Core CI runner. This proves the narrow SQLite state-storage path only; it does not prove secret protection, process containment, desktop lifecycle or package distribution.

## 4. Threat model

### Assets and security objectives

| Asset | Required protection |
|---|---|
| Secret Service master key | Stored only in the native secret collection; never logged or copied to ordinary files |
| Protected application secrets | AES-256-GCM confidentiality/integrity and exact-purpose binding |
| D-Bus session | Same-user session only; require encrypted Secret Service session before transferring secret material |
| Key lookup metadata | Non-sensitive, fixed, application-owned attributes only |
| SQLite operational state | Current-user ownership, private directory/file modes, symlink and sidecar checks |
| Existing Windows data and behavior | No change; no cross-platform runtime wiring in this POC |

### Actors and trust boundaries

- Application backend: trusted to supply a fixed purpose and stable application metadata; must not accept model-controlled key IDs or purpose values.
- Local user/session: owns the D-Bus session and Secret Service collection; may lock the collection at any time.
- Secret Service provider: OS/user-session service; provider-specific access control and unlock semantics are outside the client's control.
- Other same-user processes: may be able to access the same unlocked collection depending on provider policy. The Secret Service API does not mandate application-level access control.
- CI runner: disposable Ubuntu 24.04 environment with synthetic test-only secrets; never receives production credentials.

### Testable security invariants

1. Missing D-Bus, missing Secret Service, missing default collection, locked collection/item, malformed key, duplicate key records, unsupported encrypted-session mode, and provider errors MUST fail closed.
2. The adapter MUST NOT invoke collection unlock/prompt APIs from background operations.
3. The adapter MUST NOT create or rotate a key during `protect()` or `unprotect()`.
4. A wrong purpose or modified ciphertext MUST fail AES-GCM authentication.
5. No plaintext secret, master key, or raw provider exception is written to logs, lookup attributes, or ordinary files.
6. The adapter MUST NOT fall back to plaintext, environment variables, a local key file, or a weaker provider.
7. Secret Service lookup attributes are metadata, not secret storage.
8. Capability discovery remains read-only and is not authorization.
9. Existing Windows DPAPI, TOTP, WinGet, process containment and approval flows MUST remain unchanged.

### Abuse cases and mitigations

| Threat | Mitigation / verification |
|---|---|
| Secret Service absent or D-Bus unavailable | Return sanitized unavailable error; negative integration test |
| Collection locked during startup or operation | Check lock state; do not prompt; fail with permission-needed/unavailable result |
| Provider silently uses plain D-Bus secret transfer | Require encrypted DH session before any secret transfer |
| Wrong purpose or ciphertext tampering | AES-GCM associated data binds fixed domain and exact purpose; negative tests |
| Master key missing or duplicated | No automatic recreation/selection; explicit initialization; reject zero or multiple matches |
| Concurrent first-time initialization | POC documents single-writer setup assumption; duplicate detection fails closed; production adoption blocked until provisioning serialization is designed |
| Secret leakage through metadata/logging | Fixed non-sensitive attributes; sanitized errors; tests assert attributes do not contain test secret |
| Unlocked same-user process accesses key | Record as provider/session trust limitation; do not claim app-level isolation |
| Secret Service locks during a call | Treat provider errors as failure; never retry through a weaker path |

## 5. Process, desktop and packaging findings

- Process lifecycle: POSIX process groups and `start_new_session` can support bounded launch/termination smoke tests, but are not equivalent to Windows Job Objects and are not a security boundary against a child that daemonizes or changes session. Stronger containment requires a separate C09 design (for example, cgroup v2/systemd user-scope evaluation). No generic shell execution is authorized.
- Desktop lifecycle: the hosted runner is headless and cannot prove GNOME/KDE desktop shutdown, restart, notification or permission UX. Physical desktop validation remains Pending.
- Packaging: evaluate native `.deb` packaging and AppImage/Flatpak trade-offs after the core POC. This task does not select a desktop host (ADR-006 remains deferred), sign packages, or claim launch/upgrade/uninstall acceptance. Package install/upgrade/uninstall are documented blockers until an isolated package fixture and desktop-capable Linux environment are available.

## 6. Verification plan

- Pin the POC workflow to `ubuntu-24.04`; log `/etc/os-release`, kernel, architecture and Python version.
- Install GNOME Keyring and D-Bus in the ephemeral runner; start an isolated D-Bus session and unlock a disposable test keyring with a synthetic test-only passphrase.
- Run native Secret Service integration tests (initialization, protect/unprotect round trip, wrong-purpose rejection, tamper rejection, missing-key rejection, duplicate-key rejection, locked/missing-service fail-closed behavior).
- Run existing Linux SQLite state-storage tests on the same native runner.
- Run Core CI backend tests and Ruff; preserve all existing Windows-specific workflows.
- Upload JUnit and runner identity evidence with bounded retention. No production secrets or user data are used.

## 7. Current limitations / decision gate

- POC only; do not wire this adapter into authenticator storage or production composition.
- No migration from Windows DPAPI or existing envelopes.
- No physical Linux device test is available; the Product Owner has one Windows 11 laptop with 8 GB RAM.
- No claim of Linux-wide support: Ubuntu 24.04 evidence does not generalize to other distributions, desktop environments, Secret Service providers, architectures or packaging formats.
- Production adoption remains blocked on provider-specific access-control behavior, key provisioning serialization/recovery, key rotation, uninstall/data-retention behavior, desktop UX, process containment and physical-device acceptance.

## 8. External evidence

- Freedesktop Secret Service API: https://specifications.freedesktop.org/secret-service/latest/
- SecretStorage 3.5.0 documentation: https://secretstorage.readthedocs.io/en/latest/
- SecretStorage PyPI metadata and license: https://pypi.org/project/SecretStorage/
- Python keyring Secret Service backend: https://github.com/jaraco/keyring/blob/main/keyring/backends/SecretService.py
- Mistral Vibe Linux dependency declaration: https://github.com/mistralai/mistral-vibe/blob/main/pyproject.toml
- Headless GNOME Keyring / D-Bus operational guidance: https://github.com/git-ecosystem/git-credential-manager/blob/main/docs/secretservice-headless.md
