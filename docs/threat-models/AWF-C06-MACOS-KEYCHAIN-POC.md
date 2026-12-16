# Threat Model — AWF-C06 macOS Keychain Foundation POC

- **Status:** Draft for implementation evidence; not a production security approval
- **Author:** AI coding agent
- **Date:** 2026-12-16
- **Base commit:** e09f030e80d328d0147dbfee1242920159e77f57
- **Scope:** Isolated Swift package using Security.framework Keychain Services and CryptoKit on a native macOS GitHub-hosted runner.

## 1. Intended behavior and non-goals

Demonstrate explicit provisioning and purpose-bound authenticated encryption with a random 256-bit key stored in an isolated macOS file-based Keychain for command-line CI. Demonstrate read-only capability observation, deterministic mapping of Keychain permission-related OSStatus values, and a bounded child-process lifecycle test. The current permission test does not lock a Keychain or prove prompt-free denial end to end.

This is a test-only native POC. It is not a Python/FastAPI provider, not wired into application composition or authenticator storage, and not a production packaging or signing implementation.

No physical Mac, Apple Developer credentials, notarization submission, user secrets, production Keychain records, app installation, service registration, or user PC mutation is used.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Keychain master key | Random 256-bit key; stored only in the isolated test Keychain; no file/env/plaintext fallback |
| Protected payload | AES-GCM confidentiality/integrity; exact-purpose associated-data binding |
| Keychain access | No automatic unlock or interactive prompt in unattended operations |
| Test data | Synthetic values and unique per-test service/account identifiers |
| Existing Windows data and behavior | No source/runtime change to Windows paths |

## 3. Actors and trust boundaries

- **Test/application process:** supplies fixed service name, validated internal key slot and purpose. No model-selected key identifier or purpose is introduced.
- **CI Keychain:** a temporary file-based Keychain created, unlocked and deleted by the workflow. It is not the runner user's persistent login Keychain.
- **Security.framework / Keychain:** native OS boundary for item storage and access decisions.
- **Other processes:** file-based Keychain access policy is enforced by the OS. The POC does not claim isolation from a compromised process running as the same user.
- **GitHub-hosted macOS runner:** ephemeral native CI environment. Its result is not physical-device acceptance.

## 4. Data-flow trace

1. The workflow creates an isolated temporary Keychain and sets it as the only user search/default Keychain for the test job.
2. Explicit test/setup code calls initialize(); normal protect/unprotect never provision a key.
3. The provider validates a fixed-format key slot and uses a fixed application-owned service identifier.
4. A random 256-bit key is added as a generic-password item to the isolated Keychain using the default caller access policy.
5. Reads use SecItemCopyMatching. A deterministic unit test verifies that `errSecInteractionNotAllowed` and `errSecAuthFailed` map to `NEEDS_PERMISSION`. It does not issue a denied read against a locked Keychain and does not prove prompt suppression.
6. Payloads are sealed with CryptoKit AES-GCM. The AAD includes a domain-separated fixed prefix and exact UTF-8 purpose.
7. The envelope contains a version marker and CryptoKit combined nonce/ciphertext/tag. Authentication failure is rejected.
8. Test teardown deletes only the synthetic item matching that test's unique service/account tuple. Workflow cleanup deletes the entire temporary Keychain.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Mitigation / invariant | Test / evidence | Residual risk |
|---|---|---|---|---|
| T-01 | Missing key causes silent key recreation or data loss | Explicit initialize(); protect/unprotect never provision | Missing-key test | Production lifecycle/rotation policy remains undecided |
| T-02 | Ciphertext replayed under another purpose | Exact purpose is authenticated as AES-GCM AAD | Wrong-purpose test | Backend must supply trusted purpose constants if integrated |
| T-03 | Ciphertext or tag modified | AES-GCM authentication failure | Tamper test | Depends on CryptoKit implementation |
| T-04 | Locked Keychain triggers an unattended UI prompt | Map permission-related OSStatus values; production path must disable interaction and fail closed | Deterministic OSStatus mapping unit test only | End-to-end locked-Keychain denial and prompt suppression are NOT VERIFIED |
| T-05 | Invalid key slot or purpose broadens lookup or AAD | Strict bounded validation before Keychain operation | Invalid slot/purpose tests | Callers still must use fixed internal purpose values |
| T-06 | Key is copied into an ordinary file or environment variable | Key material is stored in Keychain; no fallback path exists | Source inspection and CI | Same-user process access depends on app identity/ACL design |
| T-07 | Data-protection Keychain is used without required app entitlement | CI does not claim data-protection Keychain support; production signed-app entitlement work is a release blocker | First CI run returned errSecMissingEntitlement (-34018) | Requires signed app identity and authorized access-group entitlements |
| T-08 | Test child process escapes or arbitrary shell is introduced | Fixed executable and fixed argument list; no shell | Process lifecycle test | This is not a process-tree containment provider |

## 6. Security invariants

- Key material MUST NOT be written to ordinary files, environment variables, logs, or CI artifacts.
- Key creation MUST be an explicit setup operation; protect/unprotect MUST NOT create, rotate, reset, unlock, or migrate keys.
- A purpose mismatch or modified ciphertext MUST fail authentication.
- The current CI permission test MUST assert the deterministic mapping from permission-related OSStatus values to `NEEDS_PERMISSION`. It does NOT prove locked-Keychain behavior or UI suppression. A production data-protection Keychain adapter MUST use `LAContext.interactionNotAllowed` and have a separate non-interactive integration test.
- Permission uncertainty MUST fail closed; it MUST NOT trigger plaintext or file fallback.
- The POC MUST NOT be wired into production composition or existing Windows paths.
- Process tests MUST use fixed executable paths and MUST NOT invoke a shell.
- CI MUST create and delete an isolated temporary Keychain; it MUST NOT use the runner's persistent login Keychain.

## 7. Design decisions

- Use Apple's SecItem API. The first attempt to target the data-protection Keychain from the unsigned command-line test process failed with errSecMissingEntitlement (-34018). This is recorded as a real entitlement boundary, not worked around by claiming data-protection support.
- For the command-line CI POC only, use the file-based Keychain inside a temporary Keychain created for that job. Apple documents this implementation as legacy/on the path to deprecation; it is not selected as the final production provider.
- The current permission test does not lock/unlock a Keychain or call `/usr/bin/security`; it tests only status mapping. No biometric prompt or user's login Keychain is involved.
- The preferred production candidate remains the data-protection Keychain, which requires a correctly signed app identity and authorized access-group entitlements. A standalone CLI without those entitlements is not representative of the eventual signed app.
- Use CryptoKit AES-GCM with purpose-bound AAD. This proves a cryptographic primitive and binding pattern, not a completed Python bridge.
- Do not claim end-to-end prompt suppression from the current status-mapping test. The production data-protection Keychain path should use `LAContext.interactionNotAllowed` after signed-app entitlement requirements are met.
- Do not adopt Secure Enclave for this symmetric data key. It requires a separate design.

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
| Permission status mapping | errSecInteractionNotAllowed and errSecAuthFailed map to NEEDS_PERMISSION; locked-Keychain integration NOT VERIFIED |
| Fixed child process | Start, observe and terminate without shell |
| Native CI | macOS 26 arm64 runner identity and test/build evidence recorded |

## 9. Privacy, logging, and retention

No secret values, plaintext, ciphertext, Keychain item contents, account names from the host, or credentials are printed. CI artifacts contain test output only and are retained for 14 days. Test item names use a fixed service and random synthetic key slots; teardown deletes the matching test item. The workflow deletes the temporary Keychain.

## 10. Residual risks and decisions required

- The file-based Keychain implementation is not the preferred long-term macOS design; it is used only because the unsigned CLI runner lacks data-protection Keychain entitlements.
- The data-protection Keychain path is not yet proven. A signed app bundle, app identity, access-group entitlement and provisioning strategy are required.
- The Swift POC does not establish a production Python/native bridge or final application bundle identity.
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
