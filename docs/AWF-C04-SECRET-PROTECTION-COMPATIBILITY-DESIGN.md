# AWF-C04 — Secret Protection Compatibility Design

**Status:** Design proposal — NOT IMPLEMENTED; native Windows verification required  
**Base:** e239cde9ab72ce3ba72e87ff01b340dfe36bb10c  
**Related:** #282; `src/backend/agent_backend/platform_ports.py`; `src/backend/agent_backend/authenticator.py`; `tests/backend/test_authenticator.py`; `.github/workflows/windows-authenticator.yml`

## 1. Source-backed findings

There are two distinct contracts in the current tree:

1. C02's OS-neutral `platform_ports.SecretProtector` requires `protect(plaintext, *, purpose)` and `unprotect(ciphertext, *, purpose)`.
2. The authenticator module has its own legacy local `SecretProtector` protocol with no purpose parameter. `WindowsDpapiProtector` implements that protocol and calls `CryptProtectData` / `CryptUnprotectData` with a null optional entropy pointer.

The authenticator file store currently writes a JSON envelope with exactly `version` and `ciphertext`, and only accepts `version == 1`. The ciphertext is Base64-encoded DPAPI output. Existing Windows tests exercise the no-entropy round trip. The file store also binds the decrypted payload to `owner_sub`, and file creation uses exclusive-create semantics.

Therefore, a mechanical wrapper that discards `purpose` would falsely claim conformance. Changing the existing DPAPI calls to pass entropy would make previously written ciphertext undecryptable through that changed call path. Changing the envelope without a read-compatibility path would also break existing enrolled authenticators.

## 2. Security and compatibility requirements

- Existing v1 envelope bytes and no-entropy DPAPI ciphertext MUST remain readable by the legacy path.
- New purpose-aware protection MUST bind the supplied purpose cryptographically; it MUST NOT merely store purpose as unauthenticated JSON metadata.
- A ciphertext protected for one purpose MUST fail closed when unprotected under a different purpose.
- Unknown envelope versions, malformed Base64, malformed payloads, and DPAPI errors MUST fail closed.
- There MUST be no plaintext fallback, automatic reset, destructive rewrite, or silent re-enrollment.
- Existing owner binding, exclusive creation, WindowsSecretFile ACL/handle checks, TOTP replay protection, and enrollment lifecycle MUST remain unchanged.
- The adapter MUST NOT be wired into the authenticator store until its migration/read-compatibility behavior is explicitly tested on native Windows.

## 3. Proposed implementation boundary

Keep `WindowsDpapiProtector` as the legacy v1 no-entropy implementation. Add a separate purpose-aware Windows adapter implementing the C02 protocol. Its DPAPI calls use a deterministic, domain-separated entropy value derived from a fixed prefix and the exact non-empty purpose string (UTF-8, strict validation, bounded length). The purpose is supplied by trusted backend code, not by model/user-controlled metadata.

The purpose-aware adapter is independently testable and does not silently replace the legacy authenticator protector. A versioned envelope may use it only after a separately reviewed migration plan defines:
- the exact v2 envelope schema and fixed authenticator purpose;
- v1 read compatibility using no entropy;
- v2 read using the authenticated purpose-bound DPAPI call;
- atomic and recoverable transition semantics if existing enrolled files are ever migrated;
- rollback behavior that never overwrites or discards the only valid ciphertext.

No in-place migration is authorized by this design. The current exclusive-create store has no safe replacement path, and adding one would change security-sensitive file lifecycle semantics. Until that separate design is approved and implemented, existing v1 storage remains on the legacy protector.

## 4. Required tests before integration

### Purpose-aware adapter
- Protect/unprotect round trip for a valid purpose on Windows.
- Wrong purpose fails closed.
- Empty, whitespace-only, overlong, non-string purpose fails before native API invocation.
- Empty/non-bytes payload fails before native API invocation.
- DPAPI protect/unprotect failure is surfaced as a sanitized failure.
- Native output buffers are freed on success and failure.

### Legacy compatibility
- A fixture representing the existing v1 envelope is successfully read through the legacy no-entropy protector on native Windows.
- v1 continues to reject malformed envelope, malformed Base64, invalid payload, and wrong owner.
- The legacy protector's no-entropy behavior is unchanged.

### Integration guardrails
- No plaintext is written when protect fails or returns invalid output.
- No automatic fallback from purpose-aware DPAPI to legacy DPAPI, or from DPAPI to plaintext.
- No migration/replacement occurs during load.
- Existing Windows ACL/handle and enrollment/replay tests remain green.

## 5. Verification

- Run focused authenticator tests and Ruff locally.
- Run the complete backend suite required by Core CI.
- The changed authenticator paths must trigger `windows-authenticator.yml`; require its DPAPI tests to complete on native Windows for the exact PR HEAD.
- Linux mocks do not establish DPAPI entropy semantics or v1 ciphertext compatibility.
- Independent security review remains NOT VERIFIED until a reviewer other than the implementer examines the design, code, tests, and Windows evidence.

## 6. Decision / stop conditions

This document authorizes design work only. It does not authorize changing the existing envelope, migrating enrolled secrets, replacing the legacy protector, or enabling new capabilities.

Stop before runtime integration if:
- a known-good v1 ciphertext cannot be decrypted through the unchanged legacy path;
- purpose binding is not enforced by DPAPI entropy;
- the proposed envelope allows purpose metadata to be altered without authentication;
- any migration would risk loss of the only valid secret file;
- native Windows CI evidence is unavailable.

**Current disposition:** DESIGN BASELINED; IMPLEMENTATION NOT STARTED; MIGRATION NOT AUTHORIZED.
