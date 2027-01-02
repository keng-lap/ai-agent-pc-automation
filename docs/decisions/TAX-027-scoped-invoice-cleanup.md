# TAX-027: Scoped invoice import cleanup

Status: Accepted for implementation

**Retention decision:** When the user confirms a cleanup, the selected records are permanently deleted. There is no archive or recovery bin. The impact preview and explicit confirmation are mandatory.

## User-facing behavior

The user chooses one cleanup scope before deletion:

1. **This import** — remove only records created by one scan/import batch.
2. **Tax month** — remove all invoice records whose confidently parsed issue date belongs to the selected YYYY-MM period, across import batches.
3. **Company** — remove all records assigned to the selected company identity, across periods and imports.

Before confirmation, the API returns a preview with the exact scope label and counts for source documents, extraction attempts, review snapshots, and review events. The confirmation UI must show those counts. The delete request must repeat the scope type and identifier; the server must re-resolve and validate it rather than trusting preview counts.

## Data model

The existing schema is owner-partitioned and has no import, period, or company association. A scan attempt is not an import identifier: the same source may be scanned in multiple imports, and a single folder scan may contain invoices from multiple tax months.

Add durable import-batch identity and per-attempt scope metadata:

- `import_id`: unique ID for one explicit scan/import run.
- `period_id`: `YYYY-MM` only when the invoice issue date is confidently and unambiguously normalized; otherwise NULL (unassigned).
- `company_id`: stable opaque identifier derived from the user-confirmed taxpayer ID (not branch code), so company-wide cleanup includes every branch. Assign it only to attempts whose OCR issuer or recipient taxpayer ID exactly matches the confirmed ID; unrelated or unreadable documents remain unassigned.

The import-to-attempt association must be per attempt, not per source hash, because the same source file can be imported again in a later batch. Review snapshots and events are selected through the associated attempt IDs.

## Legacy migration

- Add nullable scope columns/tables with an automatic, versioned SQLite migration at application startup.
- Preserve all existing rows and database files.
- Do not infer legacy import IDs, periods, or companies from timestamps, paths, names, or OCR values.
- Legacy records remain explicitly unassigned until the user maps them; they must not appear as deletable under a guessed month/company. A separate **Legacy unassigned data** cleanup choice allows the user to explicitly purge this bucket without assigning it to a guessed import/month/company.
- Existing folder settings and original source files are never part of cleanup.

## Permanent deletion semantics

- This is irreversible deletion of the selected imported records and their OCR/review/correction history; no archive copy is retained.
- The confirmation must state that the selected records and review evidence will be permanently deleted.
- The user's original files on disk and configured source-folder settings are never deleted, moved, renamed, or modified.
- Deleting one scope must not remove company identity or records belonging to another scope unless those are explicitly part of the selected scope and shown in the preview.

## Deletion safety

- Preview and delete are owner-scoped and validate the exact selected identifier.
- A cleanup lock prevents concurrent scans and other cleanup operations for the same owner.
- Cleanup is resumable/idempotent across the separate protected SQLite stores. A durable cleanup operation record prevents re-import from starting until all affected stores have completed.
- Delete only the selected attempt IDs, their review snapshots/events, and matching intake checkpoints. Do not delete a shared source identity or observation if it is still referenced by another import.
- Keep normal review history immutable/append-only. Any explicit purge mechanism must be narrowly scoped and tested for rollback and trigger restoration.
- If any store fails, do not start re-import; retain a visible retryable cleanup state.

## Validation requirements

- Migration tests prove all legacy rows survive and are marked unassigned.
- Isolation tests prove cleaning one import/month/company cannot affect another scope or another owner.
- Shared-source tests prove one file imported in two batches remains available after cleaning only one batch.
- Failure-injection tests prove cleanup can resume safely and re-import remains blocked until completion.
- API tests verify preview counts, stale preview handling, invalid IDs, owner isolation, and scan/cleanup races.
- Frontend tests verify the three choices, impact counts, explicit confirmation, and no automatic import after cancellation/failure.
