# Threat Model — AWF-C06 macOS Keychain Foundation POC

- **Status:** Draft for implementation evidence; not a production security approval
- **Author:** AI coding agent
- **Date:** 2026-12-16
- **Base commit:** e09f030e80d328d0147dbfee1242920159e77f57
- **Scope:** Isolated Swift package using Security.framework Keychain Services and CryptoKit on a native macOS GitHub-hosted runner.

## 1. Intended behavior and non-goals

Demonstrate explicit provisioning and purpose-bound authenticated encryption with a random 256-bit key stored in the macOS data-protection Keychain. Demonstrate read-only capability observation, prompt-free fail-closed behavior for a user-presence-protected item, and a bounded child-process lifecycle test.

This is a test-only native POC. It is not a Python/FastAPI provider, not wired into application composition or authenticator storage, and not a production packaging or signing implementation.

No physical Mac, Apple Developer credentials, notarization submission, user secrets, production Keychain records, app installation, service registration, or user PC mutation is used.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Keychain master key | Random 256-bit key; stored only in the user-context Keychain; no file/env/plaintext fallback |
| Protected payload | AES-GCM confidentiality/integrity; exact-purpose associated-data binding |
| Keychain access | No automatic unlock or interactive prompt in unattended operations |
| Test data | Synthetic values and unique per-test service/account identifiers |
| Existing Windows data and behavior | No source/runtime change to Windows paths |

## 3. Actors and trust boundaries

- **Test/application process:** supplies fixed service name, validated internal key slot and purpose. No model-selected key identifier or purpose is introduced.
- **Logged-in macOS user:** owns the user-context data-protection Keychain and may lock it or restrict item access.
- **Security.framework / Keychain:** native OS boundary for item storage and access decisions.
- **Other same-user processes:** may be able to access items depending on Keychain access groups, code-signing identity and item access controls. The POC does not claim isolation from a compromised process running as the same user.
- **GitHub-hosted macOS runner:** ephemeral native CI environment. Its result is not physical-device acceptance.

## 4. Data-flow trace

1. Explicit test/setup code calls initialize(); normal protect/unprotect never provision a key.
2. The provider validates a fixed-format key slot and uses a fixed application-owned service identifier.
3. A random 256-bit key is added as a generic-password item with WhenUnlockedThisDeviceOnly accessibility in the data-protection Keychain.
4. Reads use SecItemCopyMatching with authentication UI disabled. A prompt-required or denied item returns a permission failure; no unlock or fallback is attempted.
5. Payloads are sealed with CryptoKit AES-GCM. The AAD includes a domain-separated fixed prefix and exact UTF-8 purpose.
6. The envelope contains a version marker and CryptoKit combined nonce/ciphertext/tag. Authentication failure is rejected.
7. Test teardown deletes only the synthetic item matching that test's unique service/account tuple.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Mitigation / invariant | Test / evidence | Residual risk |
|---|---|---|---|---|
| T-01 | Missing key causes silent key recreation or data loss | Explicit initialize(); protect/unprotect never provision | Missing-key test | Production lifecycle/rotation policy remains undecided |
| T-02 | Ciphertext replayed under another purpose | Exact purpose is authenticated as AES-GCM AAD | Wrong-purpose test | Backend must supply trusted purpose constants if integrated |
| T-03 | Ciphertext or tag modified | AES-GCM authentication failure | Tamper test | Depends on CryptoKit implementation |
| T-04 | Locked or protected Keychain item triggers an unattended UI prompt | kSecUseAuthenticationUIFail; map permission failures; never unlock | User-presence item test | Physical Touch ID / user prompt UX not tested |
| T-05 | Invalid key slot or purpose broadens lookup or AAD | Strict bounded validation before Keychain operation | Invalid slot/purpose tests | Callers still must use fixed internal purpose values |
| T-06 | Key is copied into an ordinary file or environment variable | Key material is stored in Keychain; no fallback path exists | Source inspection and CI | Same-user process access depends on app identity/ACL design |
| T-07 | Data-protection Keychain is used from a daemon/root context | Target user-session process only; LaunchDaemon is not an allowed deployment path | Apple TN3137 and Service Management docs | Final desktop host and login lifecycle remain deferred |
| T-08 | Test child process escapes or arbitrary shell is introduced | Fixed executable and fixed argument list; no shell | Process lifecycle test | This is not a process-tree containment provider |

## 6. Security invariants

- Key material MUST NOT be written to ordinary files, environment variables, logs, or CI artifacts.
- Key creation MUST be an explicit setup operation; protect/unprotect MUST NOT create, rotate, reset, unlock, or migrate keys.
- A purpose mismatch or modified ciphertext MUST fail authentication.
- Keychain queries MUST NOT display interactive authentication UI.
- Permission uncertainty MUST fail closed; it MUST NOT trigger plaintext or file fallback.
- The POC MUST NOT be wired into production composition or existing Windows paths.
- Process tests MUST use fixed executable paths and MUST NOT invoke a shell.

## 7. Design decisions

- Use Apple's SecItem API and the data-protection Keychain from a logged-in user context. Apple recommends SecItem and the data-protection Keychain for most app contexts; this Keychain is unavailable to launchd daemons running outside a user context.
- Use WhenUnlockedThisDeviceOnly for this POC. Do not enable iCloud synchronization or key export.
- Use CryptoKit AES-GCM with purpose-bound AAD. This proves a cryptographic primitive and binding pattern, not a completed Python bridge.
- Use kSecUseAuthenticationUIFail for unattended reads. The POC deliberately does not request Touch ID or user-presence on normal secret operations.
- Do not adopt Secure Enclave for this symmetric data key. Apple's Secure Enclave restrictions and key-generation model require a separate design; this POC does not need to export or wrap a pre-existing symmetric key.

## 8. Verification plan

| Test | Expected result |
|---|---|
| Missing key status | DEGRADED; no implicit provisioning |
| Protect before initialize | Fails with key-not-provisioned |
| Explicit initialize twice | First creates; second preserves existing key |
| Round trip | Plaintext matches |
| Wrong purpose | Authentication failure |
| Modified ciphertext | Authentication failure |
| Invalid purpose / key slot | Rejected before Keychain operation |
| User-presence-protected item | NEEDS_PERMISSION with authentication UI suppressed |
| Fixed child process | Start, observe and terminate without shell |
| Native CI | macOS 26 arm64 runner identity and test/build evidence recorded |

## 9. Privacy, logging, and retention

No secret values, plaintext, ciphertext, Keychain item contents, account names from the host, or credentials are printed. CI artifacts contain test output only and are retained for 14 days. Test item names use a fixed service and random synthetic key slots; teardown deletes the matching test item.

## 10. Residual risks and decisions required

- The Swift POC does not establish a production Python/native bridge or final application bundle identity.
- Data-protection Keychain access groups and permission behavior depend on the final signed app, entitlements and provisioning model. A command-line Swift test target is not equivalent to the future signed desktop app.
- Physical Mac / Touch ID / locked-session behavior remains Not Tested.
- LaunchAgent/LoginItem lifecycle, app bundle packaging, Developer ID signing, hardened runtime and notarization are documented but not executed.
- Same-user malware and compromised-process access are not solved by Keychain alone.
- Key rotation, recovery, uninstall retention and cross-version migration require a separate design.

## 11. Review disposition

- [x] Bounded scope and explicit non-goals recorded
- [x] Trust boundaries and data flow recorded
- [x] Positive and negative tests defined
- [x] No live machine mutation or credentials
- [ ] Native macOS CI evidence complete
- [ ] Production signing/access-group strategy decided
- [ ] Physical-device acceptance
- **Disposition:** POC implementation only; production adoption BLOCKED pending residual decisions.
