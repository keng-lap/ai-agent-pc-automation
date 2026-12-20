# Threat Model — AWF-C12-E Persistent Workflow Monitor Groups

## Scope and assets

Scope: persist owner-owned Workflow Monitor group definitions and manual memberships in the existing protected Workflow SQLite database; expose bounded authenticated CRUD; restore them in the Angular monitor.

Assets:
- Authenticated owner identity.
- Group ID, name, kind, exact state rule and Workflow Run ID memberships.
- Existing protected Workflow SQLite database, WAL and sidecar files.
- Existing Workflow Run records and C12-D diagnostics, which must not be copied or mutated.

Actors:
- Authenticated local user.
- Unauthenticated or cross-owner API caller.
- Browser/UI, treated as untrusted.
- Backend API and SQLite store.
- Local process with access to the application data directory.
- Native OS storage adapter.

## Trust boundaries and data flow

1. Browser submits a strict typed group request to authenticated local API.
2. API derives owner exclusively from `SessionPrincipal.owner_sub`; client owner fields are forbidden.
3. API validates the discriminated group shape, bounds, normalized name and membership IDs.
4. Store checks every membership against `workflow_runs(owner_id, workflow_run_id)` inside the same SQLite transaction.
5. Store writes only the allowlisted group metadata and membership identifiers to schema v5 under the existing SecureStorageAdapter lease.
6. Read API returns only the owner's typed group records; Angular renders fields as text and applies groups to the currently loaded monitor list.

No external provider, network destination, cloud service, browser storage or telemetry is involved.

## Security invariants

1. Owner identity is server-derived and immutable. Every SELECT/INSERT/UPDATE/DELETE is scoped by owner ID; composite primary/foreign keys include owner ID.
2. Missing and foreign group IDs are indistinguishable 404. Missing and foreign membership run IDs are indistinguishable 404.
3. Group names are NFC-normalized, bounded and unique per owner after casefold. Reject control characters and malformed Unicode.
4. Only `manual` and `state` kinds are accepted. Manual requires 1–100 unique valid owned run IDs and no state. State requires one exact enum value and no run IDs.
5. Unknown keys, operators, types and over-limit payloads are rejected; no arbitrary expressions or SQL fragments are interpreted.
6. Create idempotency is bound to owner, key and canonical request digest. Replaying the same request is safe; same key with different request is rejected.
7. Updates require expected_version and are atomic; stale writes cannot overwrite newer state.
8. Storage lease verification and existing WAL/foreign-key/synchronous guarantees remain in force. Storage failure returns 503, never an empty success.
9. Group operations are presentation-only. They cannot call runtime, worker, Job, Bundle, capability, approval or machine-changing handlers.
10. No run details, events, diagnostics, prompts, secrets, node data, raw logs, paths or provider output are copied into group rows or DTOs.
11. Group data persists until explicit owner deletion. No archive, export, external copy or automatic retention extension is introduced.
12. macOS remains unsupported by the current secure storage factory; fail closed rather than use weaker permissions.

## Abuse cases and controls

| Threat | Control | Required test |
|---|---|---|
| Client spoofs owner ID | Strict extra-forbid model; principal-derived owner only | owner field rejected; other owner rows untouched |
| Cross-owner group ID probing | Owner-scoped lookup; indistinguishable 404 | compare missing and foreign responses |
| Cross-owner run ID inserted into manual group | Same-transaction owner lookup and composite FK | rejected request writes zero rows |
| SQL/DSL injection | Fixed enum fields and parameterized SQL; no user expressions | hostile names/values and unknown fields rejected |
| Duplicate/replay creates extra groups | Owner-scoped idempotency key + canonical digest | same request replay returns same group; changed body 409 |
| Concurrent edits lose updates | expected_version CAS update | stale writer receives 409 |
| Resource exhaustion | quotas for groups, memberships, name/body lengths and query limits | exact boundary and over-boundary tests |
| DB/schema corruption or migration failure | transactional migration, schema version gate, secure lease verification | rollback leaves v4 intact; unsupported version fails closed |
| Storage path/sidecar replacement | existing platform SecureStorageAdapter unchanged | existing native adapter suites remain green |
| Stale manual references | FK cascade on run deletion; UI explains references outside current list | deletion cascade and stale-list UI tests |
| XSS through group name | Angular text interpolation; reject controls; no innerHTML | markup-like label is rendered as text |
| Workflow side effect via group operation | dedicated store methods; no runtime dependencies | spy asserts zero runtime/job/bundle calls |
| Persistence leaks operational data | narrow SQL columns and DTOs | inspect rows/DTO keys; inject prohibited data and prove absent |

## Resource and lifecycle bounds

- Maximum 50 groups per owner.
- Maximum 100 run memberships per manual group.
- Maximum 60 Unicode code points per group name.
- One SQLite transaction per create/update/delete; use BEGIN IMMEDIATE and optimistic version checks.
- No background worker, timer, network call, retry loop or scheduler is added.
- Group rows have no TTL; they remain until explicit delete. Run deletion removes only matching membership rows.

## Platform decision

Windows and Linux use their existing native SecureStorageAdapter implementations and must pass their matching CI. macOS is explicitly rejected by the storage factory until native protections exist. This card does not change platform adapters or weaken their guarantees.

## Verification status

Implementer-authored threat model, not an independent security review. Required before merge: migration, ownership, spoofing, idempotency, concurrency, validation, resource-bound, storage-failure, no-side-effect and regression tests; exact-head CI; local verification reported separately from native runner verification.
