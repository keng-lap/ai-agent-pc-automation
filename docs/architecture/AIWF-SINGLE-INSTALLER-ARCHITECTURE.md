# AI Workforce Single-Command Setup

**Decision:** Keep the existing repository architecture. The user should run one Windows setup script once:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

The setup script is the single entry point. It may call focused helper scripts internally, but users should not need to discover or run them separately.

## Scope

- Keep `scripts/setup.ps1` as the single Windows setup entry point.
- It provisions the repository's required Python environment/dependencies and frontend dependencies.
- It also provisions local Tesseract and Thai + English language data through the same setup flow (#386).
- Setup is idempotent: a second run verifies existing components and repairs missing/incomplete ones.
- Setup reports concise progress and a final pass/fail summary with actionable errors.
- The app resolves local OCR executable and language-data paths internally. Users do not edit PATH, set PaddleOCR model environment variables, or locate files manually.
- Runtime launch does not download OCR engines, models, or language data.
- Tesseract OCR is local; OCR-derived invoice fields remain `NEEDS_REVIEW`.

## Verified repository baseline

- `scripts/setup.ps1` already creates a Python virtual environment, installs backend dependencies, and runs `npm ci` for the frontend.
- `scripts/dev.ps1` is a separate developer launcher; it is not necessary to combine all app launch behavior into setup unless the existing workflow requires it.
- `TesseractOCRProvider` exists in the backend, but currently requires an explicit executable path.
- Main-branch folder-scan API currently constructs `InvoiceReader()` without an OCR provider; the setup task must be paired with application-side automatic local provider resolution/wiring.
- PR #385's PaddleOCR model directories are not required for the supported path. Users must not be asked to set `TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR` or `TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR`.
- The current setup is a developer/repository setup, not a packaged end-user EXE installer. The user has clarified that a packaged installer is not required now.

## Implementation sequence

1. Inspect current `scripts/setup.ps1` and preserve its existing Python/frontend setup behavior.
2. Add Tesseract provisioning as an automatically invoked step; pin the upstream release and verify artifact integrity. Do not invent vendor checksums.
3. Install/validate `tha` and `eng` traineddata automatically.
4. Implement application-side Tesseract discovery using a stable known install location/configuration created by setup; no user path input.
5. Wire the default folder-scan InvoiceReader to Tesseract while preserving native PDF text extraction.
6. Add idempotency, missing-file recovery, and synthetic Thai OCR smoke tests to Windows CI.
7. Document one command only and a concise setup result.

## Constraints

- No EXE product installer, NSIS, WiX, MSIX, PyInstaller packaging, production deployment redesign, or installer-signing work in this scope.
- No separate OCR/model setup command or manual post-setup PowerShell.
- No manual PATH or PaddleOCR environment-variable configuration.
- No runtime downloads after setup.
- No real taxpayer documents in CI; no external OCR/LLM/cloud document processing.
- Preserve auth, DPAPI, port 4200, and existing privilege boundaries; setup must not self-elevate.
- No automatic tax approval.
