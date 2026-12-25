# Threat Model — TAX-012 Local Invoice Intake State

- Status: Draft — review required; no independent review claimed.
- Author: Implementation agent
- Date: 2026-12-26
- Base commit: bf5bcce01cd965727cbe34f50c849d54162dd6b5
- Scope: Proposed local metadata persistence for invoice folder discovery, content identity, processing attempts and watcher checkpoints.
- Applicable decisions: AGENTS.md; TAX-012 #366; TAX-010 #360; TAX-009 #358; TAX Source Data Contract v0.1; TAX Cloud SaaS ADR-001; Secure Development Standard.

## 1. Intended behavior and non-goals

Persist the minimum local metadata needed to resume folder scans after restart, preserve separate extraction attempts, and prevent duplicate source documents or register projections. Preserve original invoice files in place.

No cloud sync/storage, external OCR/LLM, real taxpayer data, invoice-byte storage, automatic tax decisions, e-Filing, payment, remote filesystem access, or changes to original files. Auto Watch remains OFF by default.

## 2. Assets and security objectives

| Asset | Protection |
|---|---|
| Original invoice files | Read-only discovery; never mutate or delete |
| Configured folder references | Access-controlled; never log full paths |
| Content hashes | Stable identity and duplicate evidence; access-controlled |
| Extraction attempts/results | Immutable snapshots; separate re-read IDs |
| Watcher cursor/checkpoint | Transactional update only after durable result |
| Ledger database and journals | App-owned directory, verified ACL and corruption detection |
| Reviewer events / future register refs | Append-only linkage; no silent cascade deletion |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| User configuring folder | Trusted intent; path is untrusted input | Folder selection | Canonicalize and validate opened handle; do not alter ACL on user folder |
| Local filesystem | Untrusted mutable source | Paths, metadata and file bytes | Re-open/read safely; hash actual bytes; handle reparse points and TOCTOU |
| Folder scanner/watcher | Trusted local component | File observations | Read-only; Auto Watch OFF by default; bounded traversal |
| Intake ledger | Security-sensitive local store | IDs, hashes, statuses, cursors | App-owned path; verified ACL; transactional schema; no volatile fallback |
| Invoice Reader/OCR | Fallible parser | Bytes → extraction snapshot | Existing limits; local injected OCR only; result versioned |
| Background worker | Crashable/concurrent process | Attempts and checkpoint updates | Lease/fencing or single-writer transaction; stale workers rejected |
| Diagnostics | Potentially exported | Error/status metadata | Allowlisted codes only; no path, OCR text, tax ID, amount or raw exception |

## 4. Data-flow trace

User-selected folder → source configuration → bounded read-only discovery → safe file open → bytes actually read → SHA-256 → atomic source-document upsert + new attempt ID → local Invoice Reader → immutable result/allowlisted error → durable terminal attempt state → checkpoint advancement.

A restarted process first validates the ledger schema and state. Incomplete work is reconciled against the current file bytes. It does not assume that path, size or modification time proves identity. A new explicit re-read creates a new attempt, while the downstream register projection uses a separate idempotency key.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|
| T12-T01 | File changes after discovery (TOCTOU) | Wrong bytes bound to stale observation | Hash bytes from the opened/read stream; record observation mismatch; handle-based validation | T12-05 | Windows safe-open details require implementation review |
| T12-T02 | Reparse point/path traversal | Read outside selected source | Canonical relative paths, reparse-point policy and handle-based checks | T12-12 | Requires native Windows tests |
| T12-T03 | Crash after processing but before checkpoint | Reprocess or lose result | Commit result/attempt before checkpoint in a transaction | T12-07 | Depends on storage transaction durability |
| T12-T04 | Crash while worker owns item | Stuck or falsely completed item | Lease expiry/fencing; restart to UNKNOWN until reconciled | T12-02 | Clock rollback and lease ownership need tests |
| T12-T05 | Duplicate scans or concurrent watchers | Duplicate extraction/register rows | Unique content identity; atomic claim; separate attempt and projection IDs | T12-03/T12-08 | Cross-process locking is store-specific |
| T12-T06 | Re-read suppressed by dedupe | New reader version or corrected extraction never runs | Explicit re-read creates a new attempt; prior attempts immutable | T12-04 | Reviewer must choose accepted snapshot |
| T12-T07 | Stale worker commits late | Overwrites newer result/state | Single writer or fencing token checked in same transaction | T12-08 | Requires proof against actual store |
| T12-T08 | Ledger corruption or schema downgrade | Duplicate work or lost evidence | Fail closed; preserve corrupt ledger; explicit recovery path | T12-10 | Manual recovery may be required |
| T12-T09 | Sensitive metadata leaks via logs | Disclosure of customer paths/identifiers | Allowlisted error codes; redaction; bounded events | T12-11 | OS diagnostics outside app boundary |
| T12-T10 | Purge removes evidence still referenced downstream | Broken audit trail | Explicit preview/confirmation; dependency-aware retention; no cascade deletion | T12-12 | Retention period unresolved |
| T12-T11 | Auto Watch unexpectedly enabled after restart | Unattended processing | Persist OFF default and explicit opt-in; fail closed on uncertain state | T12-13 | Preference recovery needs UX design |
| T12-T12 | Local scan causes network egress | Unauthorized external data flow | No network clients in scanner/store; outbound-call spy test | T12-14 | OS telemetry outside app boundary |

## 6. Security invariants

1. Original source files MUST NOT be moved, renamed, overwritten or deleted by scan, retry, recovery or purge.
2. SHA-256 of the exact bytes processed MUST be the content identity; path/size/mtime MUST NOT substitute for it.
3. A repeated scan MUST NOT create a second logical source document or register projection for the same accepted source identity.
4. An explicit re-read MUST create a distinct attempt and preserve previous attempts/results.
5. A checkpoint MUST NOT advance before all work in its generation has durable terminal or explicitly recoverable state.
6. A stale worker MUST NOT commit after a newer lease/fencing generation.
7. Missing, corrupt, incompatible or uncertain ledger state MUST NOT silently fall back to volatile state or enable Auto Watch.
8. Auto Watch MUST default OFF and remain OFF after restart unless the user explicitly enabled it.
9. No invoice bytes, OCR text, tax IDs, invoice numbers, amounts, configured paths or raw exception text MUST be written to diagnostics.
10. Local discovery and metadata persistence MUST NOT make outbound network calls.
11. Deleting ledger metadata MUST NOT silently delete source files or erase records referenced by reviewer/register evidence.
12. No cloud, external processor or real taxpayer data flow is authorized by this task.

## 7. Design decisions and alternatives

| Decision | Proposed design | Alternative rejected | Reason |
|---|---|---|---|
| Content identity | SHA-256 of exact processed bytes | Path/mtime/size identity | Mutable and unsuitable as identity |
| Reprocessing | New immutable attempt per explicit read | Dedupe suppresses all re-reads | Accuracy and audit history take priority |
| Persistence | Candidate local SQLite, pending review | Cloud DB / remote store | Preserve local-only boundary; storage choice not approved |
| Concurrency | Single writer or atomic fencing | Best-effort lock | Stale workers must not commit |
| Failure | Fail closed on uncertain ledger | Volatile fallback | Prevent hidden loss/duplicate processing |
| Retention | No automatic expiry until approved | Arbitrary fixed TTL | Retention has legal/product implications |

## 8. Verification plan

See docs/tax/TAX-012-LOCAL-INTAKE-STATE-DESIGN.md, section 7. Tests must use synthetic files and isolated temporary directories. Native Windows ACL, reparse-point, safe-open and file-lock behavior requires Windows CI; mocks alone are insufficient. Negative tests must prove denied or uncertain paths perform zero writes/checkpoint advances.

## 9. Privacy, logging and retention

Persist only opaque IDs, source references, content hashes, state transitions, timestamps and version metadata. These metadata remain sensitive. Do not persist invoice bytes or OCR text in the ledger or diagnostics. Do not set a retention period or automatic deletion until approved. Backups and encryption are not enabled or claimed. Windows ACL and application-owned storage directory must be verified before runtime persistence.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Revisit trigger |
|---|---|---|---|---|
| Storage engine and transaction semantics not selected | High / high | No persistence implementation until review | Product Owner / engineering | Before runtime PR |
| Windows ACL/reparse-point behavior not verified | High / high | Keep design-only; require Windows CI | Engineering | Before runtime PR |
| Retention/deletion policy unresolved | High / high | No automatic purge or backup | Product Owner / legal | Before persistence release |
| Extraction snapshot storage boundary unresolved | High / high | Keep current in-memory reader POC | Product Owner / engineering | Before durable review workflow |
| Clock rollback / worker lease semantics unresolved | Medium / high | Single-writer proposal; fail closed | Engineering | During store selection |

## 11. Review disposition

- [x] Scope and data-flow boundary documented
- [x] Threats and abuse cases documented
- [x] Testable invariants and negative tests defined
- [ ] Storage/retention decisions reviewed
- [ ] Windows-specific implementation details reviewed
- [ ] Independent review performed
- **Disposition:** DRAFT — NOT APPROVED for runtime persistence.
- **Reviewer rationale:** Implementation-agent draft; no independent review or authorization for persistence, cloud access, real data or automatic watch activation is claimed.
