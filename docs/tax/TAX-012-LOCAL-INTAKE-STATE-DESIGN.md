# TAX-012 — Restart-Safe Local Invoice Intake State Design

- Status: Draft for review; no persistence implementation authorized by this document alone.
- Date: 2026-12-26
- Base commit: bf5bcce01cd965727cbe34f50c849d54162dd6b5
- Branch: docs/TAX-012-local-intake-state-design
- Related: TAX-010 #360 / PR #361; TAX-009 #358; TAX-012 #366; TAX-013 #367; TAX-002 #350.
- Product Owner clarification (2026-12-25): correctness takes priority over storage minimization; preserve evidence and distinct extraction attempts; idempotency prevents duplicate documents/register rows, not legitimate reprocessing. User's private sample set is reserved for final UAT.

## 1. Objective and boundary

Replace the scanner's process-memory-only cursor with restart-safe local metadata so Manual Scan and optional Auto Watch can resume after application restart without losing discovered work or duplicating logical source documents.

This design is local-only. It does not authorize cloud storage, network sync, external OCR/LLM, real taxpayer documents, new credentials, or a remote filesystem/control channel. Auto Watch remains OFF by default. Original files remain in their configured folders and are never moved, renamed, overwritten, or deleted.

This card first delivers the lifecycle and threat-model design. Runtime persistence must wait for review of this design and explicit approval of any unresolved storage/retention decision.

## 2. Identity model — source identity and processing attempts are distinct

| Concept | Proposed identity | Invariant |
|---|---|---|
| Folder source | Random opaque source ID | Path is configuration, not a durable identity or authorization token. |
| Discovered file observation | Source ID + canonical relative path + observation metadata | Path/size/mtime only help rediscovery; they are not duplicate identity. |
| Source document content | SHA-256 of exact bytes | Authoritative content identity; same hash in a scope is a duplicate candidate, not another accepted document. |
| Extraction attempt | New random attempt ID per explicit processing attempt | Re-reading creates a new attempt and preserves prior results/errors. |
| Extraction result | Attempt ID + reader/schema/normalizer versions | Immutable snapshot; never overwrite a prior attempt's evidence. |
| Review event | Append-only event ID bound to exact source document, attempt and field | Corrections do not mutate raw evidence or prior attempts. |
| Register projection | Future source transaction / projection identity | Must be idempotent separately from extraction; repeated extraction must not create another register row. |

A changed file at the same path is a new content identity. Identical bytes at different paths or in repeated scans are surfaced as duplicate candidates according to the selected taxpayer/establishment/period scope; the system must not silently discard them. A deliberate re-read of identical bytes creates a new extraction attempt, while downstream acceptance must explicitly select the accepted snapshot and remain unique by source transaction/projection identity.

## 3. Minimal durable state proposal

Persist metadata only; do not copy invoice bytes or OCR text into the ledger.

- Folder source: opaque ID, configured path reference, enabled state, Manual Scan / Auto Watch mode, recursive-scan setting, created/updated timestamps and last successful scan cursor.
- File observation: source ID, relative path, observed size/mtime, last observed timestamp and current content hash when safely read.
- Source document: opaque document ID, SHA-256, first-seen timestamp, duplicate relationship/status and source reference.
- Processing attempt: attempt ID, document ID, requested/started/completed timestamps, reader/schema/normalizer versions, terminal state and allowlisted error code. Do not persist raw exception text.
- Result pointer/metadata: only the minimum reference needed to locate an approved local extraction snapshot; the snapshot's own storage and protection policy must be decided before implementation.
- Watcher checkpoint: source ID, last completed scan generation/cursor and checkpoint timestamp. A checkpoint is advanced only after all observations in that generation have been committed.

The ledger must distinguish discovered, queued, processing, needs_review, completed, duplicate_candidate, failed and unknown/reconciliation-required states. It must not claim a file completed merely because it was discovered or queued.

## 4. Restart and idempotency protocol

1. On startup, load only the local ledger and validate its schema/version before enabling a source.
2. Treat persisted processing state without a valid live worker lease as interrupted/unknown; reconcile the source file and content hash before retrying.
3. Re-discover files from the configured source. Never trust size/mtime as proof that bytes are unchanged.
4. Read a file through a bounded, safe open/read path; calculate SHA-256 from the bytes actually processed.
5. Atomically upsert the source-document identity and create a new attempt record. A unique constraint prevents duplicate source-document identities within the defined scope; it must not prevent explicit new attempts.
6. Commit the result and terminal attempt state before advancing the scan checkpoint. A crash before commit leaves work retryable; a crash after commit is recovered as completed.
7. If the file changed between discovery and read, bind the attempt to the hash of bytes actually read and record the observation mismatch; do not bind a stale path observation to new content.
8. A failed file does not block later independent files. Retry is explicit/bounded and creates a new attempt with a link to the prior attempt.
9. Downstream register creation must consume a selected accepted source snapshot under its own unique idempotency key; intake deduplication alone is not a tax-register control.

Concurrency requires a single-writer transaction or equivalent atomic lease/fencing mechanism. A stale worker must not commit after a newer attempt has taken ownership. If this cannot be guaranteed by the selected storage backend, concurrent scanning must be disabled rather than made best-effort.

## 5. Storage and protection decision — proposed, not yet approved

Candidate: a local SQLite metadata ledger in an application-owned data directory, with schema migrations, transactions, integrity checks and a single-writer policy. This is a candidate only; it is not selected until the following are verified:

- Windows ACL is restrictive to the current user and inherited permissions are understood; POSIX mode bits are not evidence of Windows protection.
- The directory is application-owned, not an arbitrary user-selected invoice folder. Do not change ACLs on user folders.
- Reparse points, path canonicalization and handle-based access are considered for configured folder discovery.
- Database journal/WAL, temporary files and backups receive the same protection and deletion treatment as the primary ledger.
- No encryption claim is made until key ownership, DPAPI use, recovery and backup semantics are designed and tested.
- Storage unavailability, corruption, migration failure or ACL uncertainty fails closed for Auto Watch; Manual Scan may report a safe actionable error but must not silently fall back to volatile state.

No database, encryption, backup, key-management or filesystem permission change is implemented in this design PR.

## 6. Retention, deletion and recovery

- Do not persist invoice bytes, OCR text, full extracted field values, tax IDs, invoice numbers or amounts in diagnostic logs.
- The ledger may contain paths, hashes, opaque IDs, statuses, timestamps and version metadata; these can still be sensitive and must be access-controlled.
- Retention periods for source configuration, hashes, attempts and review references remain a product/legal decision; do not invent an automatic expiry period.
- Provide a future explicit source removal / metadata purge operation with preview and confirmation. It must not delete or modify original files.
- A purge must define how dependent attempts, review events and future register references are handled; never cascade-delete evidence silently.
- Backups are not enabled by this design. If later approved, backup retention and deletion must be consistent with the primary ledger and recovery-tested.
- On database corruption or incompatible schema, preserve the damaged file for controlled recovery; do not overwrite it automatically or recreate an empty ledger that could cause duplicate processing.

## 7. Test plan before implementation

| ID | Category | Required assertion |
|---|---|---|
| T12-01 | Restart | Completed and pending observations survive process restart with state intact. |
| T12-02 | Interrupted worker | Processing without a valid lease becomes UNKNOWN/reconciliation-required, not completed. |
| T12-03 | Duplicate scan | Repeated scan of identical bytes does not create a second source document or register projection. |
| T12-04 | Legitimate re-read | Explicit re-read creates a distinct attempt and preserves previous result/error. |
| T12-05 | Changed path content | Same path with changed bytes creates a new content identity. |
| T12-06 | Same bytes, different path | Duplicate candidate is visible; no silent deletion or automatic tax acceptance. |
| T12-07 | Crash windows | Crash before result commit is retryable; crash after commit recovers as completed. |
| T12-08 | Concurrency | Stale lease/fencing token cannot commit after a newer attempt. |
| T12-09 | Partial failure | One unreadable file does not prevent later files from completing. |
| T12-10 | Storage failure | Corrupt/unavailable/incompatible ledger fails closed; no volatile fallback. |
| T12-11 | Privacy | Logs contain no bytes, OCR text, tax IDs, invoice numbers, amounts or raw exception text. |
| T12-12 | Original immutability | Scan/retry/purge never moves, renames, overwrites or deletes original files. |
| T12-13 | Watcher default | Auto Watch is OFF after first install and after recovery unless explicitly enabled. |
| T12-14 | Network boundary | Local discovery and persistence make zero outbound network calls. |

Use synthetic files and isolated temporary directories only. Windows-specific ACL/reparse-point behavior requires Windows CI; mocks alone are insufficient.

## 8. Dependencies and blockers

- TAX-010 #360 / PR #361 scanner is the prerequisite; verify its current source and tests before implementation.
- TAX-002 #350 remains open. This design does not rely on or authorize cloud processing.
- TAX-013 #367 depends on an approved persistence/data-lifecycle design.
- TAX-021 #376 remains downstream of strict schemas, human review, register/report implementation and practitioner-validated form mapping. It must not be marked complete by mock-only arithmetic tests.
- No implementation begins until this design receives review and storage/retention decisions are resolved.

## 9. Acceptance for this design stage

- [x] Local-only boundary and original-file immutability stated.
- [x] Source identity, content identity, extraction attempts and downstream projection idempotency are distinct.
- [x] Product Owner priority for correctness and evidence-preserving re-reads is incorporated.
- [x] Restart, crash, concurrency, duplicate and privacy invariants are testable.
- [ ] Storage protection, retention/deletion and recovery decisions reviewed.
- [ ] Windows ACL/reparse-point implementation plan reviewed.
- [ ] Product Owner approves design before persistence implementation.

## 10. Handoff

This PR is documentation-only. No runtime behavior, schema, database, API, UI, file permission or network behavior changes. Next action: review the design and decide the outstanding storage/retention controls; only then implement the ledger and its deterministic restart/failure tests.


## 11. Implementation feasibility review (2026-12-26)

Repository inspection found an existing storage contract that can be reused rather than introducing a second filesystem-security implementation:

- `create_platform_secure_storage()` selects the existing `SecureStorageAdapter`.
- Linux and Windows adapters expose a connection-scoped `protect_database(path)` lease. The lease remains held until the SQLite connection is closed and verifies the database plus `-wal`, `-shm` and rollback-journal entries.
- Existing stores configure SQLite foreign keys, a bounded busy timeout, `synchronous=FULL`, and require WAL mode on normal connections.
- The Windows adapter uses a dedicated sibling state directory, current-user TokenUser SID, protected owner-only DACL, reparse-point rejection, pinned directory handles and a directory-identity mutex. Existing entries are rejected rather than repaired.
- The platform factory explicitly rejects macOS secure SQLite storage. TAX-012 must therefore remain unavailable on macOS until a reviewed native provider exists; it must not fall back to weaker permissions.

**Candidate implementation layout (not yet enabled):**

- Dedicated database: `<default_state_directory sibling>-Tax/intake.sqlite3`, following the existing Jobs/Workflows sibling-directory convention.
- Reuse `create_platform_secure_storage()` and the full-connection protection lease. Do not use the current `SQLiteTaxInvoiceFolderStore` connection helper for the intake ledger; it does not provide this protection contract.
- Use WAL, foreign keys, `busy_timeout=5000`, `synchronous=FULL`, explicit schema versioning and transactional migrations. Run `PRAGMA integrity_check` during controlled recovery; never auto-recreate a corrupt database.
- Keep only opaque source/document/attempt IDs, content hashes, bounded relative-path observations, state codes, UTC timestamps, version identifiers and allowlisted error codes. Do not persist extracted field values or OCR text in the ledger.
- Reuse the existing configured folder settings as the source of the selected path; do not copy absolute folder paths into the new ledger.
- Linux and Windows are candidate supported platforms subject to exact-head native CI. macOS fails closed. No cloud or outbound network path is introduced.

**Proposed data-lifecycle defaults for Product Owner decision:**

1. No automatic expiry or retention TTL for source identities, hashes, attempts or status history.
2. No automatic purge, backup, export or synchronization. A future manual purge must show a preview and require explicit confirmation, and must not delete source files or silently cascade-delete downstream review/register evidence.
3. No encryption-at-rest claim for the metadata database in this slice. The design relies on the existing platform storage access-control lease; a future encryption requirement needs a separate key lifecycle and recovery design. Do not attempt whole-database DPAPI wrapping because SQLite WAL/sidecars require a coherent storage design.
4. The database contains sensitive metadata (including content hashes and relative source references) and is protected as a dedicated per-user local database.
5. Auto Watch remains OFF and is not started by backend startup. This slice only supports explicit/manual operations until a separate user-facing opt-in lifecycle is implemented.

**Remaining gates before runtime writes:** Product Owner approval of the defaults above; exact implementation of schema, transactional attempt lifecycle and checkpoint ordering; tests for crash windows, stale attempts, duplicates, explicit rereads, corruption, and no-network behavior; Windows/Linux native storage tests on the exact PR head. A macOS run must prove the expected fail-closed response.

This review reuses existing repository mechanisms; it does not claim Windows 11 Home physical-device acceptance or introduce a separate security-review prerequisite.


## 12. Runtime implementation slice (2026-12-26)

The first runtime slice is now implemented on `feat/TAX-012-restart-safe-intake-ledger`:

- A dedicated `SQLiteTaxInvoiceIntakeLedger` uses the repository's platform secure-storage adapter and holds its protection lease for the complete SQLite connection lifetime.
- It requires WAL, foreign keys, a five-second busy timeout, `synchronous=FULL`, a supported schema version and a successful `PRAGMA integrity_check`. Schema creation/migration is transactional. Unsupported platform storage, ACL/lease failure, corruption and incompatible schema fail closed.
- Source identity is owner-scoped SHA-256 of the exact bytes read. Folder identity is a SHA-256 of the canonical selected folder path; raw absolute folder paths are not copied into the ledger. Relative-path observations are folder-scoped, so identical content at another path is recorded as a duplicate candidate and changed bytes at the same path create a new source identity.
- Per-folder/per-file checkpoints persist the content hash, bounded file metadata hints, state and latest attempt. `get_folder_cursor` hydrates the scanner cursor from terminal checkpoints after restart; DISCOVERED/UNKNOWN/RUNNING rows are excluded so interrupted work is re-read. File size/mtime/ctime never establish content identity or authorize a skip: the scanner reads and hashes bytes before deciding content is unchanged.
- Repeated manual scans of the same content with a terminal checkpoint return `skipped/already_processed` without starting another extraction attempt. A request with `force_reread=true` explicitly creates a new attempt while preserving prior attempt history.
- Attempts have monotonic per-source numbers and bounded terminal states; a newer attempt fences an older worker. Attempt terminal state and its folder checkpoint update in the same SQLite transaction. On store initialization, interrupted `RUNNING` attempts and their checkpoints are reconciled to `UNKNOWN/process_interrupted`, never success; a later manual scan can safely retry an UNKNOWN checkpoint.
- The folder-scan API writes the source observation and RUNNING checkpoint before extraction. A ledger write/verification failure returns 503 and stops the scan safely. Per-document reader failures are recorded and do not block later files.
- The ledger stores no invoice bytes, OCR text, extracted field values, tax IDs, invoice numbers or amounts. The existing scan response still returns extracted fields to the authenticated local caller; they are not copied into this ledger.
- The ledger lives in a dedicated sibling `*-Tax` state directory beside the configured Jobs state directory. Auto Watch is not started or enabled by this change.

**Deliberate limits of this slice:** scanning remains explicit/manual; no background watcher is started and Auto Watch remains OFF. There is no automatic retention expiry, purge, backup, cloud sync, external OCR/LLM, encryption-at-rest claim, or macOS fallback. Exact-head backend, Ruff, frontend, CodeQL and native Windows/Linux CI are required before acceptance. Windows 11 Home target-machine acceptance remains separate from hosted Windows CI. TAX-012 stays open until the final acceptance checklist is complete; TAX-013 remains gated.
