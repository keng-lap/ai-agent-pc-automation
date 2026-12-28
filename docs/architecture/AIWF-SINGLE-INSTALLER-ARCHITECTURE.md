# AI Workforce Single-Installer Architecture

**Status:** Architecture discovery and product constraints; implementation is tracked by #387 and TAX-009 bundling #386.

## Product requirement

AI Workforce is delivered as one Windows installer. After installation, the user can launch the application and use its local capabilities without installing Python, Node.js, OCR engines, language packs, or model files separately. Runtime assets are bundled into the installer and remain local. App startup performs no downloads.

The first supported distribution is a per-user Windows 11 installation. The backend must remain unprivileged; no self-elevation or UAC helper is introduced. Machine-wide installation is out of scope unless separately approved.

## Repository baseline (verified 2026-12-28)

The current repository does not yet contain a distributable Windows product installer.

- `scripts/setup.ps1` is a developer setup script: creates `.venv`, installs backend Python dependencies with pip, and runs `npm ci`.
- `scripts/dev.ps1` is a developer launcher: starts Uvicorn and Angular's development server separately.
- Angular production build is configured in `src/frontend/angular.json`, but there is no checked-in production static-serving integration for the FastAPI app.
- Backend has an optional PyInstaller build dependency in `src/backend/pyproject.toml`, but no PyInstaller spec/build pipeline is checked in.
- No Inno Setup, WiX, MSIX, or equivalent AI Workforce product installer definition was found.
- Current app config requires a generated `LOCAL_AGENT_TOKEN` and optionally loads a repository-root `.env`; product packaging must replace developer-only setup assumptions with secure per-user first-run provisioning without exposing secrets.
- Per-user operational state is already rooted under `%LOCALAPPDATA%\AI-Agent-PC-Automation` and related sibling directories. Installer upgrade/uninstall must not remove user documents, authentication material, SQLite ledgers, workflow data, or diagnostics unless a clearly scoped user-requested data removal is implemented.
- Existing backend enforces loopback binding, single-worker mode, and non-elevated execution. These are invariants, not packaging options.
- Windows folder selection currently launches Windows PowerShell with `System.Windows.Forms.FolderBrowserDialog`; a packaged deployment must verify this dependency remains available and does not require an elevated process.

## OCR baseline (verified 2026-12-28)

- `TesseractOCRProvider` exists, but its constructor requires an explicit executable path. It invokes `tesseract.exe -l tha+eng`; it does not locate or bundle Tesseract or traineddata.
- The main-branch folder-scan API currently constructs `InvoiceReader()` without an OCR provider, so scanned images cannot complete OCR through the default runtime.
- PR #385 adds optional PaddleOCR model-path configuration. This is not the selected product installation path and must not make PaddleOCR or separately downloaded models a prerequisite.
- The intended product runtime is Tesseract with `tha` and `eng` traineddata included in the one offline installer. The app resolves paths from its installed bundle internally. No user-supplied PATH, environment variables, model directories, or post-install scripts.

## Packaging decision

**Recommended: NSIS for the first Windows installer.** This is a product decision based on the current zero-budget requirement and future commercial distribution intent, subject to the initial build proving the required per-user and upgrade/uninstall behavior.

- NSIS documentation describes it as open source and free for any use, including commercial use, and it generates self-contained executable installers. See [NSIS introduction](https://nsis.sourceforge.io/Docs/Chapter1.html) and [NSIS applicable licenses](https://nsis.sourceforge.io/License).
- Inno Setup supports non-administrative installs and single-EXE packaging, but its official site states commercial users are requested to purchase a commercial license. That is an unnecessary future cost risk for a product intended to be sellable. See [Inno Setup](https://jrsoftware.org/isinfo.php) and [FAQ](https://jrsoftware.org/isfaq.php).
- WiX is capable of creating setup bundles, but its current binary distribution has an Open Source Maintenance Fee for revenue-generating use. This does not fit the zero-budget constraint without a later explicit budget decision. See [WiX maintenance-fee policy](https://docs.firegiant.com/wix/osmf/).
- MSIX remains a possible future alternative, but the current product is a FastAPI + Angular desktop-local web app rather than a native packaged Windows UI app. Its package identity, data lifecycle and runtime integration need separate evaluation before replacing the simpler NSIS path.

NSIS implementation requirements:
1. Per-user installation under LocalAppData; explicitly set user-level execution and never request elevation for the normal install path.
2. One offline EXE containing the complete runtime payload; no web bootstrapper or post-install downloads.
3. Reproducible CI build and deterministic artifact manifest.
4. Install, upgrade, rollback, and uninstall behavior that preserves per-user state.
5. Support for a bundled backend runtime and Angular production assets.
6. Support for bundled Tesseract executable and Thai/English traineddata.
7. Include notices for NSIS and all compression modules actually selected; validate every redistributable component license.
8. Compatibility with loopback-only launch, Google OIDC callback, TOTP, DPAPI, and current ports.

## Target runtime layout (logical contract)

The exact physical layout is to be finalized with the selected packaging technology. The logical separation is mandatory:

- **Application payload (read-only):** backend runtime, frontend production assets, Tesseract executable, `tessdata/tha.traineddata`, `tessdata/eng.traineddata`, notices, pinned component manifest.
- **Per-user mutable state:** generated local authorization secret, DPAPI-protected auth state, SQLite operational stores, workflow state, diagnostics, and user preferences. Store under the existing per-user state root or an explicitly migrated equivalent.
- **User source documents:** remain in the user-selected invoice folder; never copy them into installer directories or upload them to CI/cloud services.

## Build and validation sequence

1. Complete runtime/production startup inventory and choose installer technology.
2. Make the backend serve the Angular production build while preserving development proxy behavior.
3. Create a reproducible frozen backend build and verify native dependencies (including Windows DPAPI and folder picker).
4. Acquire pinned Tesseract and `tha`/`eng` assets at build time; verify vendor-published signatures/checksums where available. If upstream does not publish a checksum, record that limitation and independently pin a reviewed artifact hash in source control. Never describe a locally computed hash as vendor-authenticated.
5. Include all assets in one offline installer; startup must never download OCR assets.
6. Add clean Windows 11 standard-user install, launch, upgrade, uninstall, and network-disconnected OCR acceptance.
7. CI uses synthetic invoices only and publishes aggregate pass/fail metadata, never OCR transcripts or invoice bytes.

## Non-goals and safety boundaries

- No separate OCR/model installer or manual post-install PowerShell.
- No runtime download of OCR assets.
- No external OCR/LLM or cloud processing of invoice contents.
- No real taxpayer documents in tests or CI.
- No automatic tax approval; OCR-derived fields remain subject to human review.
- No paid build, signing, hosting, or distribution service without explicit approval.
- No self-elevation; no change to existing authorization gates for unrelated software installation.
- No claim of a completed product installer until a clean-machine installation test passes.
