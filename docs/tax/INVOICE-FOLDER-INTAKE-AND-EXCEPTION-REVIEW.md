# Invoice Folder Intake and Exception Review Queue

- Status: Isolated local-only foundation; not an end-to-end desktop feature.
- Date: 2026-12-24
- Parent: TAX-009 / #358; reader POC in #359.
- Implementation branch: feat/TAX-010-invoice-folder-intake-review-queue
- Data boundary: selected local folder -> local scanner -> existing InvoiceReader/BatchProcessor -> exception queue projection.
- No cloud filesystem access, document upload, external OCR/LLM, database, or production taxpayer data.

## 1. Product behavior

The folder source supports two selectable modes:

1. **Manual Scan:** a host UI invokes a scan when the user presses Scan Folder.
2. **Auto Watch:** a host UI/background task polls the selected folder and passes the returned cursor into the next poll. The scanner waits for a file to settle (default two seconds) before reading it, then detects new or changed files.

The TAX-011 host integration now provides a native OS folder picker and persistent local folder settings. The backend owns the selected path and invokes this scanner directly; the browser does not enumerate directories or upload file bytes. Auto Watch scheduling, pause/resume controls, and lifecycle remain future host-app responsibilities.

Folder scanning:
- Supports PDF, PNG, JPG/JPEG, TIF/TIFF and WEBP.
- Supports optional recursive subfolder traversal.
- Ignores hidden files, temporary/partial-download suffixes and unsupported extensions.
- Enforces per-file (15 MiB default), per-scan file-count (2,000 default) and aggregate-memory (256 MiB default) limits.
- Rejects a selected root that is a symlink, does not follow symlink/junction files or directories, and rejects resolved paths outside the selected root.
- Reads a stable file snapshot and checks file metadata before/after the read.
- Calculates SHA-256 and marks identical content as a duplicate candidate.
- Does not move, rename, delete, or modify source files.
- Returns per-file queued, duplicate, skipped (still being written) or failed states; one bad file does not stop other files.

## 2. Exception-based review

ExceptionReviewQueue.from_batch() excludes ready items and creates a review queue for:
- Read failures.
- Exact-content duplicate candidates.
- OCR-derived documents requiring human review.
- Amount reconciliation mismatches.
- Invalid issuer/recipient tax IDs.
- Missing required fields.
- Unknown document types.
- Other validation issues.

The queue sorts read failures and material arithmetic/identity exceptions ahead of ordinary OCR review. Each item retains the source hash, filename, source-file ID when available, document kind and issue codes. The queue does not make legal determinations, infer input-tax eligibility, silently correct source values, or approve OCR documents.

Bulk review is a future UI operation over grouped queue items. Corrections must continue to use append-only reviewer events bound to the source file and field.

## 3. Idempotency and lifecycle limits

- Same-content files within a single scan are emitted once and subsequent copies are marked duplicate.
- Callers may supply known SHA-256 values from an approved source registry to avoid re-queuing already processed content.
- Auto Watch uses an in-memory (relative path, size, modified time) cursor to avoid rereading unchanged files during the current process.
- The watch cursor is intentionally not persisted. A process restart causes a rescan; a durable idempotency registry requires a separately approved local storage/retention design.
- Polling schedule, worker concurrency, pause/resume and graceful shutdown are owned by the host app and are not implemented in this isolated library.

## 4. Safety and privacy invariants

- Files are read-only from this component's perspective.
- All path access is local to the selected root; cloud services cannot browse a local path.
- No file bytes, OCR text, tax IDs, invoice numbers, amounts or absolute folder paths should be written to logs.
- OCR remains subject to mandatory human review regardless of confidence.
- The scanner has bounded file count and byte size; production deployment still needs worker-level CPU, memory, page/pixel, time and concurrency limits.
- No user folder is accessed during automated tests; tests use temporary synthetic fixtures only.

## 5. Verification plan

Tests cover:
- Recursive and non-recursive scans.
- Supported file intake and ignored hidden/temporary/unsupported files.
- Source-file immutability.
- Duplicate hashes and caller-supplied known hashes.
- Auto Watch new/changed/unchanged file behavior.
- Invalid roots, configuration limits, empty and oversized files.
- Exception queue filtering, category counts and priority ordering.

Required checks for the implementation branch:
- python -m pytest tests/backend/test_tax_invoice_reader.py tests/backend/test_tax_invoice_folder_source.py -q
- ruff check src/backend/agent_backend/tax_invoice_reader tests/backend/test_tax_invoice_reader.py tests/backend/test_tax_invoice_folder_source.py
- Core GitHub Actions CI for the exact branch HEAD.
- Windows Invoice Folder Intake workflow for the exact branch HEAD, including Windows-specific path/junction behavior.

## 6. Explicit remaining integration work

This PR does **not** claim the full user-facing folder workflow is complete. The following are not present:
- Desktop folder-picker and Folder Settings UI.
- Persisted folder configurations or durable processing ledger.
- Background polling scheduler, pause/resume and watcher lifecycle.
- Review Queue UI with source-document preview, field-level compare/correction and safe bulk actions.
- Per-taxpayer/branch folder mapping and downstream VAT register integration.
- Windows desktop OCR runtime validation and practitioner acceptance.

These require the next bounded integration task and tests. Until then, this branch delivers the local scanner and review-queue domain primitives only. Keep it local-only; do not route local folder paths or document content through the Tax SaaS cloud workspace.
