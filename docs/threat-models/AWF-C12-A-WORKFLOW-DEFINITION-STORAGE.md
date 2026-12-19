# Threat Model — AWF-C12-A Workflow Definition Storage

- **Status:** Draft; implementation and CI evidence required
- **Author:** AI coding agent
- **Reviewer:** NOT VERIFIED
- **Date:** 2026-12-19
- **Base commit:** a515ecebf7099b67e79d942967e947368a3370fe
- **Scope:** Owner-scoped versioned Workflow Definition persistence and explicit draft/publish/activate lifecycle APIs.
- **Applicable decisions:** ADR-004, ADR-005, ADR-007; AWF-C03 contract v1.0; C02 platform ports; Product Owner decision to omit Publisher Verification.

## 1. Intended behavior and non-goals

Persist validated workflow definitions as immutable owner-scoped versions. Editing creates a new DRAFT version. Publishing and activation are separate, explicit owner actions with optimistic concurrency and append-only lifecycle events. Re-activating an older published version is the supported rollback mechanism.

This task does not create Workflow Runs, execute nodes, schedule work, dispatch capabilities, invoke Jobs/Bundles, publish AI output automatically, or change PC installation/uninstallation behavior. No arbitrary shell/script node is introduced. Chat prompts, model output, credentials and machine inventory are not persisted.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Workflow graph and configuration | Strict schema, bounded JSON, immutable versions |
| Owner identity | Derived only from authenticated server session; owner-scoped queries |
| Lifecycle state | Transactional state transitions with expected version |
| Lifecycle audit events | Append-only, bounded, minimal metadata |
| Local database and sidecars | Existing platform secure-storage protection lease; fail closed |
| Existing Jobs/Bundles | Separate stores and APIs; no ID/state reuse |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Boundary controls |
|---|---|---|
| Browser / Workflow Studio | Untrusted | Strict request schemas; client owner/status ignored |
| Authenticated backend session | Trusted identity source | require_session; owner ID from SessionPrincipal |
| Workflow API | Trusted policy boundary | Fixed routes and typed models; no dispatch |
| Workflow contract models | Validation boundary | C03 v1.0 registry, graph and size constraints |
| Workflow SQLite store | Trusted persistence boundary | Separate DB, transactions, owner-scoped keys, secure storage lease |
| AI-generated draft | Untrusted data | Always saved as DRAFT; never auto-published or activated |
| OS secure-storage adapter | Platform boundary | Native provider lease; unsupported platform fails closed |

## 4. Data-flow trace

Browser request → local API security middleware → authenticated session → server-derived owner ID → strict request model → C03 WorkflowDefinition validation → canonical bounded JSON + digest → dedicated Workflow Store → SQLite transaction and secure-storage lease → response with lifecycle state and bounded audit events.

Publish/activate requests follow the same path, then check the exact owner, definition version, lifecycle version and legal transition inside BEGIN IMMEDIATE. Activation only changes metadata; it never invokes a node, Job, Bundle, process or installer.

## 5. Threats and abuse cases

| ID | Threat | Mitigation / invariant | Test |
|---|---|---|---|
| T-01 | Caller forges another owner ID | Owner comes only from authenticated session; no owner field in write requests | API foreign-owner 404 and owner-isolation tests |
| T-02 | Cross-owner ID enumeration | Every read/write query includes owner ID; foreign resource returns same 404 | API get/publish/activate isolation tests |
| T-03 | Graph contains arbitrary execution payload | C03 registry and forbidden config validation; no dispatch code in this task | Invalid node/config tests |
| T-04 | Concurrent edits overwrite newer version | BEGIN IMMEDIATE, expected current version and unique version key | Stale version conflict tests |
| T-05 | Concurrent publish/activate races | Transactional lifecycle version check and one-active-version index | Stale lifecycle and activation race tests |
| T-06 | AI draft self-publishes | Create/version endpoints always DRAFT; lifecycle routes require an authenticated owner request and expected lifecycle version; no AI tool route is mounted | Draft-only and lifecycle endpoint tests |
| T-07 | Retry after lost response creates duplicate | Owner-scoped idempotency keys for create/version operations | Same-key replay and changed-payload conflict tests |
| T-08 | Corrupt/newer schema silently opens | Explicit schema version; unsupported versions fail closed; migrations are transactional | Migration, rollback and future-version tests |
| T-09 | DB path/sidecar is replaced or insecure | Reuse SecureStorageAdapter.protect_database for entire SQLite connection; no weaker fallback | Lease tests plus native platform CI |
| T-10 | Lifecycle audit leaks content/secrets | Store only event code, owner, version and timestamp; no graph/config/log payload | Event redaction/bounds tests |
| T-11 | Activation accidentally executes work | Store/API contain no dispatcher and do not call Jobs/Bundles or process providers | API test proves Jobs unchanged |
| T-12 | Owner exhausts local storage with unbounded versions/events | Per-owner workflow, per-definition version, event and payload quotas | Store quota tests |

## 6. Security invariants

1. The authenticated session is the only source of owner_id.
2. Every resource lookup and mutation is owner-scoped.
3. A Workflow Definition version is immutable after creation.
4. A new edit creates a new DRAFT version; prior versions are retained.
5. Publish and activation require explicit authenticated owner requests and expected lifecycle versions; no AI-generation route invokes them.
6. At most one version per owner/definition may be ACTIVE.
7. Activation and rollback change metadata only; they MUST NOT start a Workflow Run or call a side-effect handler.
8. Unknown schema versions, storage failures, invalid graphs and concurrency conflicts fail closed.
9. Workflow storage is a dedicated store and database, not the Job Store or Bundle Store.
10. Unsupported native storage providers remain unavailable; no plaintext or weaker fallback is permitted.
11. Per-owner workflows, per-definition versions, lifecycle events and definition payloads are bounded.

## 7. Design decisions

| Decision | Chosen design | Reason |
|---|---|---|
| Storage boundary | Dedicated SQLiteWorkflowDefinitionStore and database path | Preserve ADR-004/007 separation from Jobs and Bundles |
| Graph version | Reuse immutable C03 v1.0 WorkflowDefinition | Avoid a second graph schema |
| Lifecycle metadata | Separate DRAFT/PUBLISHED/ACTIVE columns | Keep the immutable C03 graph model draft-only |
| Rollback | Explicitly reactivate an older PUBLISHED version | No destructive version rewrite |
| Concurrency | SQLite immediate transaction + expected versions | Reject stale concurrent writes |
| Platform support | Existing secure storage adapter; fail closed where unavailable | Preserve ADR-005 |

## 8. Verification plan

- Store tests: create/reopen, immutable version creation, idempotency, owner isolation, lifecycle transitions, rollback, event ordering and bounded data.
- Migration tests: v0→v1→v2, v1→v2 rollback on failure, unsupported future schema rejection.
- API tests: authentication, server-derived owner, foreign-owner 404, invalid graph 422, explicit publish/activate, stale versions, no Job/Bundle dispatch.
- CI: Core backend/frontend and any path-filtered Windows/Linux/macOS workflows triggered by changed files. Native platform support is reported only for matching runner evidence.
- No live PC actions or installer invocation.

## 9. Privacy, logging and retention

Only validated workflow definitions, lifecycle metadata and minimal lifecycle event codes are persisted locally. Do not persist prompts, model responses, secrets, arbitrary logs, or machine inventory. Use the existing secure-storage lease and fail closed on unsupported platforms. Retention/backup policy must remain aligned with ADR-007 and be finalized before production retention claims.

## 10. Residual risks and decisions required

- macOS secure SQLite storage remains disabled by the current platform adapter; the API must return storage unavailable there until C08 native storage is accepted.
- C12-A does not implement a separate human-presence approval token. Lifecycle endpoints are authenticated HTTP routes and are not exposed as AI tools; C12-B/C must keep them out of automated agent tools and invoke them only from explicit user UI actions. If agents later gain direct API access, add a one-use human-approval gate first.
- Independent security review is NOT VERIFIED; no separate A4 review task is created under the Product Owner's project direction.
- Physical Windows 11 acceptance is not replaced by hosted CI.

## 11. Review disposition

- [x] Scope and governing decisions identified
- [x] Trust boundaries and data flow defined
- [x] Threats and security invariants defined
- [x] Positive, negative, concurrency and migration tests planned
- [ ] Implementation and exact-head CI verified
- [ ] Independent review
- **Disposition:** DRAFT — do not treat as an approval or security certification.
