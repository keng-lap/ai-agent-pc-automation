# P6-609-C — Real WinGet install path

## Goal

Move `software.install` from the legacy preview-only approval flow to a real,
Windows-local WinGet execution path. `software.remove` and unrelated preview
flows remain unchanged.

## Request path

1. The user describes the requested software in natural language. Gemini returns
   a schema-constrained proposal; its package/source/method hints are untrusted.
2. The frontend/backend independently discover the exact package ID and version
   from the WinGet catalog. The backend reads and validates the exact manifest.
3. On Windows, the proposal endpoint stages the exact manifest-declared installer
   temporarily, verifies its SHA-256, validates Authenticode, and checks that
   the Authenticode signature and certificate chain are valid. Publisher identity is not compared.
4. Publisher/developer release APIs are not queried. The pinned WinGet manifest is the sole source for the exact installer URL and expected SHA-256.
5. The backend creates a separate immutable `SoftwareInstallPlan`. It is not a
   `DryRunPlan` and does not authorize execution by itself.
6. The user reviews the exact package/version and evidence, then completes a
   one-use TOTP challenge bound to the plan and evidence digests.
7. Approval is atomically persisted as a durable queue reservation.
8. Immediately before the side-effect boundary, the worker consumes a one-use
   Product Owner release nonce bound to task P6-609-C, the exact package/version,
   and the approval digest. The authorization expires within 15 minutes.
9. The Windows-local worker validates the approved binding and executes the
   approved WinGet manifest through the contained process executor.
10. The worker verifies the exact package ID and version after execution.
11. Timeout, nonzero WinGet exit, lease loss, or ambiguous verification never
    becomes a false success and is never automatically retried.

## API surface

- `GET /api/software/install/readiness` — non-secret platform and
  bounded real-install release authorization readiness.
- `POST /api/software/install/proposals` — backend discovery, staging,
  SHA-256/Authenticode integrity verification without Publisher Verification, evidence registration, and
  immutable install proposal creation.
- `POST /api/plans/{plan_id}/software-approval` — create an exact-action TOTP
  challenge for the evidence bound to that proposal.
- `POST /api/plans/{plan_id}/software-approval/confirm` — consume TOTP and
  persist the queue reservation.
- `GET /api/software/install/jobs/{reservation_id}` — return an owner-scoped
  lifecycle summary without exposing the approved binding or worker lease.
- `GET /api/plans/{plan_id}/software-approval/reservation` — recover the
  owner-scoped committed reservation after a client timeout without creating or
  dispatching another job.

No `software.install` action receives a legacy `DryRunPlan` from
`POST /api/plans`. Single-package install requests are routed into the WinGet
catalog flow. Multi-package development-environment planning remains
non-executable and does not mint an install preview. The generic
`/api/plans/{plan_id}/step-up` and `/approve` routes reject stale
`software.install` plans; they remain for legacy preview use cases such as
software removal.

## Installer execution policy

- MSI/MSIX/AppX installers use WinGet silent mode.
- EXE installers are accepted only when the selected WinGet manifest declares a
  valid `InstallerSwitches.Silent` value. That value is copied into immutable
  approval evidence and the generated local manifest; Gemini and the frontend
  cannot provide or override it. EXE candidates without it are rejected.
- Exact installed-package verification treats WinGet `NO_APPLICATIONS_FOUND`
  as confirmed absence. Successful but unparseable inventory output remains
  ambiguous and cannot trigger an install or report success.

## Installer integrity — Publisher Verification disabled (2026-12-04)

The Product Owner explicitly decided that this install path must not perform Publisher Verification:

- Do not call publisher/developer release APIs to corroborate versions, URLs, or hashes.
- Do not compare the WinGet manifest Publisher field with the Authenticode signer subject or certificate organization.
- Publisher metadata is informational only. Missing, unavailable, or mismatched Publisher data does not block an install proposal.
- Continue to require the exact pinned WinGet manifest Package ID, version, architecture, scope, installer URL, and SHA-256.
- Continue to enforce HTTPS host/redirect restrictions, exact SHA-256 matching, and a valid Authenticode signature/certificate chain.
- Bind the observed certificate fingerprint into immutable evidence, but do not use it to verify Publisher identity.

See `docs/P6-609-PUBLISHER-VERIFICATION-DECISION.md` for the binding Product Owner decision.

## Windows inspection-only command

Run the installer-integrity acceptance workflow on Windows:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\acceptance\\P6-609-C\\verify_installer_integrity.ps1
```

It downloads the exact WinGet manifest installers to temporary directories, checks SHA-256 and Authenticode signature validity, and confirms the certificate fingerprint is bound into immutable evidence. It does not perform Publisher Verification, execute an installer, or install software.

## Current acceptance gates

- Installer integrity verification has passed on a GitHub-hosted Windows runner
  for GitHub Desktop and Discord. No installer was executed.
- The target Windows machine still needs end-to-end acceptance of DBeaver
  proposal creation, TOTP confirmation, durable queue insertion, contained
  WinGet execution, and exact post-install verification.
- The first live package is DBeaver Community. It must be reviewed and
  explicitly authorized at the package/version level before execution.
- No live installation is authorized by CI or by merging this PR. A local
  operator must explicitly run `scripts/authorize-real-install.ps1` for the
  exact package/version, then approve that exact artifact with TOTP.
- The Windows secure-storage adapter still requires its documented independent
  native security review before release; native integration CI alone does not
  satisfy that review gate.
- PR #170 and stacked PR #171 remain Draft and unmerged until review, the
  Windows storage gate, and target-Windows acceptance are complete.
