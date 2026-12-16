# AWF-C06 — macOS Foundation POC

**Status:** POC merged; permission-status end-to-end validation remains pending; no production macOS support claim  
**Base:** e09f030e80d328d0147dbfee1242920159e77f57  
**Runner:** GitHub-hosted macos-26 (Apple Silicon arm64); exact OS/Xcode identity is recorded by CI  
**Related:** #284, #285, #272, #280, #282, #283  
**Threat model:** docs/threat-models/AWF-C06-MACOS-KEYCHAIN-POC.md

## 1. Objective and boundary

Prove a bounded native macOS foundation without requiring the Product Owner to purchase or borrow a Mac for this engineering POC. The POC uses a standalone Swift package to exercise Apple Security.framework and CryptoKit on a native macOS runner.

It is not wired into the Python/FastAPI backend, authenticator store, production composition, Windows behavior, or the existing PC automation paths. A green hosted runner means **CI Verified (native runner)** only. Physical-device acceptance remains **Not Tested / Pending**.

## 2. Keychain findings and candidate

The preferred production candidate remains Apple's Security.framework SecItem API targeting the data-protection Keychain from a correctly signed app in a logged-in user context.

The initial native CI attempt tried to use the data-protection Keychain directly from an unsigned command-line Swift test process. macOS rejected it with errSecMissingEntitlement (-34018). The failure is retained as platform evidence.

For the bounded command-line POC only, the test harness now uses an isolated temporary file-based Keychain:
- Store one random 256-bit master key as a generic-password item under a fixed service and validated internal key slot.
- Use the isolated Keychain's default caller access policy for the normal POC key.
- Map the Keychain OSStatus values `errSecInteractionNotAllowed` and `errSecAuthFailed` to `NEEDS_PERMISSION` using a deterministic unit test. This mapping test does not lock a live Keychain or prove prompt suppression end to end.
- Use CryptoKit AES-GCM with exact-purpose authenticated associated data.
- Require explicit one-time provisioning. Protect/unprotect never create, reset, rotate, unlock, migrate, or fall back to plaintext/files/environment variables.
- CI creates and deletes a disposable Keychain; it does not touch the runner's persistent login Keychain.

This is not the final production choice. Apple describes the file-based Keychain as legacy/on the path to deprecation and recommends the data-protection Keychain for most app contexts. The data-protection implementation uses access groups derived from code-signing entitlements and requires a signed app/provisioning strategy. The next production-focused decision must therefore be made against the actual app bundle identity, not inferred from this command-line POC.

References:
- [Apple Keychain Services](https://developer.apple.com/documentation/security/keychain-services)
- [Apple TN3137 — On Mac keychain APIs and implementations](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains)
- [Apple Keychain Access Control Lists](https://developer.apple.com/documentation/security/access-control-lists)
- [Apple kSecAttrAccess](https://developer.apple.com/documentation/security/ksecattraccess)

## 3. Permission behavior

The current deterministic permission test verifies that `errSecInteractionNotAllowed` and `errSecAuthFailed` map to `NEEDS_PERMISSION`. It does not lock the temporary Keychain, exercise a denied SecItem request, or prove that authentication UI is suppressed. End-to-end locked-Keychain behavior remains NOT VERIFIED. The deprecated `SecKeychainSetUserInteractionAllowed` API is not used by this test; the production data-protection Keychain path should use `LAContext.interactionNotAllowed` after its signed-app entitlement strategy is proven.

## 4. Process and desktop lifecycle

The test suite exercises a fixed /bin/sleep child process through Foundation Process, observes it running, terminates it, and waits for exit. No shell, user command, process-tree containment, or privilege escalation is involved.

Apple Service Management exposes LoginItems, LaunchAgents and LaunchDaemons:
- LoginItems and LaunchAgents operate in the logged-in user's context and are candidates for a local desktop host.
- LaunchDaemons run in the system context (typically root) and are not a valid way to host a process that depends on the data-protection Keychain.
- This POC does not register, enable, or install any launch service.

Reference: [Apple Service Management](https://developer.apple.com/documentation/servicemanagement).

## 5. Packaging, signing and distribution

The POC is a Swift Package, not a signed app, package installer, or disk image. CI performs a release build but does not sign or notarize a distributable.

A production distribution path will need:
1. A chosen app bundle and helper layout.
2. A stable code-signing identity and Keychain access-group / entitlement design.
3. Hardened Runtime and secure timestamp.
4. Developer ID signing for direct distribution.
5. Apple's notarization workflow (using notarytool) and stapling where supported.
6. Verification on a physical Mac after installation and first launch.

Apple states that Developer ID-distributed software needs valid code signatures and notarization, and that notarization is not App Review. No Developer ID certificate, Apple account secret, provisioning profile, or notarization submission is used by this POC.

Reference: [Notarizing macOS software before distribution](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution/).

## 6. Test matrix

| Area | POC evidence | Status |
|---|---|---|
| Keychain read/write | Explicit key provision/read in isolated file-based Keychain on macOS 26 arm64 | CI pending |
| Purpose binding | AES-GCM round trip and wrong-purpose rejection | CI pending |
| Tamper handling | Modified ciphertext rejected | CI pending |
| Permission behavior | Deterministic OSStatus-to-NEEDS_PERMISSION mapping only; no locked-Keychain integration test | Mapping CI pending; end-to-end behavior NOT VERIFIED |
| No implicit key creation | Missing key remains degraded after failed protect | CI pending |
| Process lifecycle | Fixed child start/observe/terminate/wait | CI pending |
| Release build | Swift package release build | CI pending |
| Data-protection Keychain entitlement | Unsigned CLI rejected with errSecMissingEntitlement | Observed; production follow-up |
| App bundle, Developer ID, notarization | Not part of POC | Not Tested |
| Physical Mac / Touch ID / real locked session | No physical Mac available | Not Tested / Pending |

## 7. Operational costs and limitations

- Hosted macOS CI provides repeatable native API execution without local Mac hardware; it is not equivalent to end-user hardware acceptance.
- macOS runner minutes may consume GitHub Actions included compute or billed usage depending on repository visibility and plan.
- Production direct distribution requires Apple Developer ID signing and a managed notarization credential workflow. This POC intentionally does not create or store those credentials.
- The command-line CI test does not settle the final signed app-group/access-group configuration. The current permission test is a deterministic status-mapping unit test, not an end-to-end locked-Keychain or UI-suppression test.
- Secure Enclave, Touch ID enrollment, biometric fallback, app update migration, uninstall retention and physical locked-session behavior remain outside this POC.

## 8. Production stop conditions

Do not integrate this provider into production until:
- a signed app/helper identity and entitlement strategy is selected and the data-protection Keychain is proven from that app;
- a non-interactive locked-Keychain integration test proves permission denial without prompting;
- Python-to-native bridging and packaging are demonstrated;
- user-session lifecycle and permission UX are tested on a physical Mac;
- key provisioning, recovery, rotation, upgrade and uninstall behavior are designed;
- native provider conformance is added without weakening Windows/Linux behavior.

No product-wide macOS support claim follows from this POC.
