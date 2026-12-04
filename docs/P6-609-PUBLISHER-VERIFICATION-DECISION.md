# Product Owner Decision — Publisher Verification Disabled

**Decision date:** 2026-12-04  
**Scope:** WinGet-backed `software.install` discovery, staging, evidence registration, and proposal creation.

## Decision

The Product Owner explicitly decided that the application must not perform Publisher Verification for software installation.

This means:

- Do not call publisher/developer release APIs to corroborate available versions, release URLs, or installer hashes.
- Do not compare the WinGet manifest `Publisher` value with the Authenticode signer subject, certificate organization, or certificate identity.
- Do not reject a package because Publisher metadata is missing, unavailable, mismatched, or not checked.
- Publisher metadata may remain visible as descriptive catalog metadata, but it is not an install eligibility condition.

## Required integrity controls that remain

Disabling Publisher Verification does **not** disable installer integrity checks. The implementation must continue to:

1. Resolve the exact package ID, version, architecture, scope, installer URL, and expected SHA-256 from the pinned WinGet manifest.
2. Enforce HTTPS installer URLs and the existing host/redirect restrictions.
3. Download the installer and require its actual SHA-256 to match the exact manifest digest.
4. Require a valid Authenticode signature and certificate chain using the existing Windows trust verification.
5. Record and bind the observed certificate fingerprint as evidence, without using it to match Publisher identity.
6. Preserve exact-action approval/TOTP, replay and expiry protections, queue ownership, process containment, post-install verification, and all other existing execution boundaries.

## Rationale and regression case

The Product Owner previously encountered false blocking caused by differences between the manifest Publisher text and the Authenticode signer identity. Diagnostics Run ID `3524f8e2-111c-4b97-9726-3cda76b218ae` showed Canva proposal creation rejected with `publisher_identity_mismatch`.

The approved policy is to remove Publisher Verification throughout the path, rather than add package-specific exceptions. Tests must prove that a Publisher mismatch does not block a candidate while invalid Authenticode signatures, incorrect SHA-256 values, package/version/architecture mismatches, and unsafe installer origins remain rejected.

## Change control

This decision supersedes earlier P6-609 requirements for Publisher Trust, publisher-release corroboration, and manifest-Publisher-to-signer identity matching. Do not restore any of those checks without a new explicit Product Owner decision.
