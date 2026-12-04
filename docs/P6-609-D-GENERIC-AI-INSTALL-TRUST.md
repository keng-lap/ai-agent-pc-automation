# P6-609-D — Generic AI-driven install integrity

## Product direction

Gemini is the planning layer: it interprets the user's request and proposes an exact package/version and installation approach. Gemini does not supply trusted installer bytes, hashes, executable paths, or arbitrary commands. The backend independently resolves the exact WinGet package and remains the only execution authority.

DBeaver is an acceptance example, not a hard-coded product boundary.

## Binding Product Owner decision (2026-12-04)

The Product Owner explicitly decided that software installation must not perform Publisher Verification. This supersedes the earlier publisher trust and signer-identity requirements in this document.

- Do not query publisher/developer release APIs for version, installer URL, or hash corroboration.
- Do not compare the manifest Publisher text with the Authenticode signer subject or certificate organization.
- Do not block a proposal because Publisher data is missing, unavailable, or mismatched. Publisher metadata is informational only.
- Do not apply package-specific publisher exceptions.

## Required installer-integrity workflow

1. Gemini proposes a package ID, exact version, architecture, and human-readable rationale.
2. The backend independently resolves the exact package/version from Microsoft's WinGet catalog and pinned manifest revision. AI-provided URLs, hashes, Publisher claims, commands, and arguments are ignored.
3. The backend uses the exact manifest-declared installer URL over bounded HTTPS and enforces the existing host and redirect restrictions.
4. The downloaded file's SHA-256 must match the exact pinned manifest digest.
5. Windows Authenticode must validate the signature and certificate chain. Record the signer subject and certificate DER SHA-256 fingerprint as evidence, but never compare them with the manifest Publisher.
6. The backend creates an immutable exact-package install proposal. The user reviews package, version, Publisher metadata (informational only), scope, and integrity evidence, then confirms with TOTP.
7. The durable queue and contained WinGet worker execute only the approved manifest. The worker verifies exact package ID/version after installation and never retries an ambiguous result automatically.

## Integrity and execution boundaries

- No per-package certificate fingerprint pin or user-managed environment variable is required. The Windows Authenticode chain is the platform trust decision; the backend binds the observed certificate DER SHA-256 fingerprint to the immutable approval digest for audit and substitution resistance.
- Keep Package ID/version, architecture, scope, manifest URL/hash, installer type, silent switches, dependency policy, and redirect validation backend-enforced.
- The WinGet community manifest is package metadata, not proof that Microsoft authored or guarantees the software. Do not describe it as Microsoft-vetted.
- Do not execute Gemini-generated scripts or commands. WinGet remains the only enabled installer adapter in this slice.
- Keep exact-action TOTP, durable queue, process containment, and post-install verification. The backend/agent remains unelevated.

## Acceptance and tests

Tests must prove that:
- Publisher mismatch or missing Publisher metadata does not block discovery, staging, or proposal creation.
- The publisher/developer release APIs are never called by the install discovery path.
- Invalid Authenticode signatures/certificate chains are rejected.
- SHA-256 mismatch, Package ID/version/architecture/scope mismatch, unsafe HTTPS origins, and disallowed redirects remain rejected.
- The observed certificate fingerprint is bound into immutable evidence without a Publisher identity comparison.
- Exact-action TOTP, durable queue, process containment, and post-install verification remain unchanged.

Windows acceptance is defined by `scripts/acceptance/P6-609-C/verify_installer_integrity.ps1`. It checks actual WinVerifyTrust behavior and manifest SHA-256 for signed installers, records the fingerprint binding, does not perform Publisher Verification, and does not execute or install software.

The script does not authorize live installation. Exact package approval and all existing execution controls remain mandatory.
