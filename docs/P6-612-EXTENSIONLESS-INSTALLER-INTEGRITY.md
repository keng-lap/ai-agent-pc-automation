# P6-612 — Extensionless Installer URL Integrity

- **Status:** Implementation record / verification pending
- **Author:** Coding agent
- **Date:** 2026-12-06
- **Base commit:** `56eed17ab8078a5f3a3a0554919a3ba8560bfa1b`
- **Scope:** Allow an extensionless installer URL from the pinned WinGet manifest to pass local-manifest construction without weakening installer integrity checks.
- **Applicable decisions:** `AGENTS.md`; `docs/PHASE-6.md`; `docs/P6-609-PUBLISHER-VERIFICATION-DECISION.md`.

## 1. Intended behavior and non-goals

An absent URL path suffix is not treated as proof of the downloaded file type and is not treated as a security signal. The immutable, pinned WinGet manifest remains authoritative for InstallerType, URL, and SHA-256. The local manifest may retain an extensionless URL only when the manifest's InstallerType is supported.

An explicit URL suffix that conflicts with InstallerType remains rejected. HTTPS, host/redirect policy, exact package/version binding, SHA-256 verification, Windows Authenticode trust verification, exact-action approval/TOTP, and worker execution gates remain mandatory.

This task does not add publisher verification, vendor release API calls, AV exclusions, Defender configuration changes, SmartScreen bypasses, AMSI bypasses, or any other security-control bypass. It does not claim that the application can guarantee the host's antivirus configuration or health.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Downloaded installer bytes | Exact SHA-256 equality with pinned WinGet manifest |
| Installer authenticity/integrity | Windows Authenticode trust verification and certificate chain |
| Package identity | Exact package ID, version, architecture, scope, and immutable approval binding |
| Host security controls | Application must not disable or bypass Windows Defender, SmartScreen, or other endpoint protection |

## 3. Actors and trust boundaries

| Component | Trust level | Boundary control |
|---|---|---|
| WinGet manifest snapshot | Trusted only after pinned-commit validation | Exact manifest metadata and digest |
| Installer URL / HTTP response | Untrusted transport input | HTTPS, allowlisted host/redirect, bounded response |
| Downloaded file | Untrusted until verified | Size bound, SHA-256, Authenticode verification |
| Local WinGet manifest | Backend-generated | Exact immutable approval binding and tamper checks |
| WinGet / Windows | OS execution boundary | Existing one-use release authorization, TOTP, process containment |

## 4. Data flow

Pinned WinGet manifest -> normalized installer candidate -> bounded HTTPS download -> exact SHA-256 comparison -> Windows Authenticode verification -> verified evidence -> exact-action approval/TOTP -> generated local WinGet manifest -> contained WinGet worker.

The local-manifest adapter does not download or execute the file. It serializes the exact approved URL and hash. The staging path independently derives a local filename suffix from the pinned InstallerType, rejects explicit URL-suffix conflicts, verifies the downloaded SHA-256, and invokes Windows Authenticode verification before evidence can be registered.

## 5. Threats and abuse cases

| ID | Threat | Mitigation / invariant | Regression coverage |
|---|---|---|---|
| T-01 | Extensionless URL is incorrectly assumed malicious or incorrectly rejected | Accept only when the pinned manifest supplies a supported InstallerType; retain URL unchanged | Extensionless EXE/MSI adapter tests |
| T-02 | Attacker uses extensionless URL to disguise a different artifact | URL suffix is not used as file-type proof; downloaded bytes still require exact manifest SHA-256 and Authenticode trust validation | Existing staging hash/signature rejection tests |
| T-03 | URL suffix conflicts with declared installer type | Reject explicit suffix mismatch | Existing unsupported/mismatched evidence test |
| T-04 | HTTP or untrusted redirect used to deliver installer | HTTPS and existing redirect-host restrictions remain mandatory | Existing staging redirect tests |
| T-05 | App disables endpoint protection to make installation succeed | No Defender/SmartScreen/AMSI bypass or endpoint-protection configuration is introduced | Source review / CI |
| T-06 | Approved manifest is changed after approval | Existing exact-content validation and Windows manifest locks remain in place | Existing manifest tamper and lock tests |

## 6. Security invariants

- A missing URL suffix MUST NOT weaken any content-integrity or authorization check.
- The pinned WinGet manifest MUST remain the authority for InstallerType, URL, and SHA-256.
- A present URL suffix MUST match the declared installer type.
- A downloaded artifact MUST match the pinned SHA-256 and pass Windows Authenticode trust validation before it can be registered as verified evidence.
- Any missing, failed, or inconclusive integrity result MUST fail closed before install dispatch.
- The application MUST NOT disable, exclude, or bypass Windows Defender, SmartScreen, AMSI, or host endpoint-protection controls.
- No publisher/developer identity matching or publisher release API corroboration may be reintroduced.

## 7. Verification plan

| Test | Expected result |
|---|---|
| Extensionless EXE URL with supported manifest type | Local manifest retains URL and exact SHA-256 |
| Extensionless MSI URL with supported manifest type | Local manifest retains URL and exact SHA-256 |
| Explicit URL suffix mismatch | Rejected |
| HTTP URL | Rejected |
| Downloaded SHA-256 mismatch | Rejected before Authenticode/evidence registration |
| Invalid Authenticode signature or chain | Rejected; no staged artifact remains |
| Untrusted redirect | Rejected; no staged artifact remains |
| Windows WinGet adapter workflow | Must pass on Windows runner |
| Windows installer integrity workflow | Must pass on Windows runner |

## 8. Privacy, logging, and retention

No new telemetry, external data flow, or persistent user data is introduced. Existing sanitized failure codes and diagnostics remain in force.

## 9. Residual risks and limitations

- The application does not manage or attest to the host's Windows Defender configuration, endpoint security product, policy, or real-time protection health. Those remain host/administrator-managed controls.
- A passing mock signature verifier is not proof of native Windows Authenticode behavior. The Windows installer-integrity workflow remains required.
- This change does not perform Publisher Verification and does not claim signer identity matches the WinGet Publisher field.

## 10. Review disposition

- Scope and approved decisions reconciled: YES
- Threats and invariants documented: YES
- Automated verification: PENDING
- Native Windows CI: PENDING
- Product Owner merge approval: REQUIRED
