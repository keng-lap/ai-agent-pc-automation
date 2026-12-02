# P6-609-F — Publisher identity verification

- **Status:** Draft
- **Author:** Codex
- **Date:** 2026-12-01
- **Base commit:** `864f875957a80fa3c4f657bb9ccec670201848ec`
- **Scope:** Resolve why Figma's optional GitHub release cross-check is `NOT_CHECKED`; require generic Authenticode signer identity matching to the exact WinGet manifest Publisher; bind the signer subject and certificate SHA-256 to install evidence; emit minimal verification diagnostics.
- **Applicable decisions:** `docs/PHASE-6.md`, `docs/P6-609-C-REAL-INSTALL.md`, `docs/P6-609-D-GENERIC-AI-INSTALL-TRUST.md`.

## 1. Intended behavior and non-goals

The existing bounded proposal path must verify the downloaded installer SHA-256 and Authenticode chain before creating an install proposal. It must also compare the Authenticode signer identity with the exact pinned manifest Publisher. A vendor release API check is optional corroboration; a Publisher URL outside the supported GitHub release format is reported as not applicable with a safe reason code.

This work does not change authentication, TOTP, release authorization, queueing, process containment, WinGet arguments, or installation dispatch. It does not add per-package certificate pins, trust-on-first-use, external scripts, or a live installer test.

## 2. Assets and trust boundaries

| Asset | Protection |
|---|---|
| Exact manifest Publisher and installer hash | Read from immutable pinned WinGet repository commit; compared against staged bytes and signer identity. |
| Downloaded installer bytes | Bounded HTTPS retrieval; SHA-256 compared before Authenticode verification; staged file deleted after proposal creation/failure. |
| Authenticode signer certificate | Windows trust chain must pass; Organization, or CN only when O is absent, must match manifest Publisher; DER SHA-256 fingerprint and subject bind into immutable approval evidence. |
| Approval and existing install authorization | Existing TOTP and release nonce gates remain unchanged; no side effect occurs before evidence is minted and approved. |
| Diagnostics | Fixed status/reason codes and booleans only; no URLs, installer digests, certificate fingerprints, subjects, credentials, or raw exceptions. |

## 3. Data flow

WinGet catalog selection -> exact manifest pinned to commit -> optional official release metadata check -> staged download -> byte SHA-256 comparison -> Windows Authenticode chain validation -> signer identity comparison -> immutable evidence registration -> exact-action TOTP -> existing release authorization and durable queue -> contained WinGet worker -> post-install package/version check.

The selected package, manifest, URL, download, and certificate subject are untrusted until their respective source/hash/chain/match checks pass. The optional release API result is not a substitute for certificate identity matching.

## 4. Threats and invariants

| ID | Threat | Invariant | Regression test |
|---|---|---|---|
| T-01 | A validly signed installer from an unrelated publisher is accepted | Authenticode chain validity alone MUST NOT mint evidence; conflicting O MUST NOT be bypassed by CN | unrelated and conflicting-O rejection tests |
| T-02 | Formatting or equivalent legal suffix differences reject the actual publisher | Conservative canonicalization MUST match equivalent names without accepting different legal entities | `Inc.` / `Incorporated` normalized-match test |
| T-03 | Unsupported vendor release API is mistaken for failed publisher identity | `NOT_CHECKED` MUST name the optional cross-check reason, while certificate identity matching remains mandatory | Figma URL and generic unavailable-source tests |
| T-04 | Hash mismatch reaches signature verification or proposal creation | Actual downloaded SHA-256 MUST match manifest before Authenticode and evidence creation | hash mismatch test asserts zero signature calls |
| T-05 | Diagnostics leak identity or artifact material | Verification events MUST retain only enum reason/status and boolean checks | diagnostics allowlist regression |

## 5. Verification plan

- Positive exact Publisher/signature Organization match creates evidence.
- Positive formatting/legal-suffix variant matches after canonicalization and binds signer subject/fingerprint into approval digest.
- `NOT_CHECKED` optional GitHub release corroboration remains usable only when certificate identity matches.
- Missing, malformed, conflicting, or unrelated signer identity fails closed.
- Invalid hash fails before Authenticode invocation and creates no evidence.
- Authenticode failure and missing certificate fingerprint fail closed.
- Proposal API tests prove staging/evidence verification completes before proposal creation; existing TOTP/release authorization/queue tests remain unchanged.
- Runtime diagnostics tests prove only allowlisted status/reason/boolean fields are emitted.
- Local test/CI verification is required. A real software installation is not part of this test plan; repository policy requires a separate package-level approval and explicit release authorization for any live installation.

## 6. Residual risks

The Windows trust chain establishes cryptographic authenticity, not that a signer is inherently benign. The name matcher is conservative identity consistency against the manifest Publisher, not a vendor certificate pin and not proof of software safety. Independent review and target-Windows acceptance remain separate gates.
