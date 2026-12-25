# TAX-011 — Persistent Local Invoice Folder Configuration

- Status: Implementation in review; not production-ready until CI and UI quality gates pass.
- Parent: Tax Report AI / ภ.พ.30, epic #348, issue #365.
- Data boundary: native OS folder picker -> local FastAPI process -> per-user local SQLite settings -> TAX-010 FolderScanner -> local InvoiceReader.
- No cloud filesystem access, file upload, external OCR/LLM, or e-Filing.

## Product behavior

1. User clicks **Choose folder** in the Invoice Reader workspace.
2. The local backend opens the operating system's native folder dialog.
3. The backend retains the selected absolute path in memory behind a random, one-use selection ID bound to the authenticated session for five minutes.
4. The UI receives only the folder name and selection ID. It never receives or submits an arbitrary path.
5. On Save, the backend consumes the selection ID and stores the absolute path and recursive preference in a per-user local SQLite database beside the existing local job state database.
6. Later visits load only the configured folder name and preferences. The absolute path stays on the local backend.
7. Manual Scan calls the backend scanner directly. Browser code does not enumerate folders, read file bytes, or upload invoice documents.

## Safety requirements

- Manual Scan is the only enabled scan mode.
- Recursive traversal defaults OFF. Auto Watch remains OFF.
- Every save and scan validates the selected root; the TAX-010 scanner rechecks the root and rejects symlink/junction roots, does not follow symlink/junction entries, and rejects paths resolving outside the selected root.
- The original files are read-only. No move, rename, delete, or overwrite operation is performed.
- Per-file size, total scan size, and file-count limits remain enforced by TAX-010.
- One malformed document must not stop later documents; responses expose only safe error codes, not parser exceptions or logs.
- Folder path and invoice bytes remain on the user's machine. No external OCR/LLM or cloud storage is used.
- Text-based PDFs are supported by the current reader. Scanned PDFs and images remain blocked until a local OCR runtime is separately approved and integrated.

## Local persistence

- Settings are keyed by authenticated owner ID in a SQLite database stored under the existing per-user local app state directory.
- The database stores the absolute folder path and recursive flag only.
- The API does not return the absolute path to the browser.
- Folder picker selections are ephemeral, session-bound, expire after five minutes, and can be consumed once.
- If the saved folder is removed, moved, or becomes a symlink/junction, scanning fails closed and the user must select a valid folder again.

## Verification

- Backend: folder settings, one-time selection, session binding, persistence, scan results, symlink/junction behavior, failure isolation, and default request-size security tests.
- Frontend: native picker endpoint, save/update flow, scan request, and no browser filesystem access.
- Run full backend/frontend CI and the documented UI Quality Gate on the exact PR HEAD before merge.
