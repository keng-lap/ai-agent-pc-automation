# AWF-C12-A — Versioned Workflow Definition Storage and Lifecycle API

- **Status:** Implementation on branch; exact-head CI pending
- **Issue:** #290
- **Base:** main at a515ecebf7099b67e79d942967e947368a3370fe
- **Branch:** feat/AWF-C12-A-versioned-workflow-definitions
- **Contract authority:** AWF-C03 v1.0; ADR-004, ADR-005 and ADR-007
- **Storage schema:** SQLite user_version 2

## 1. Delivered boundary

This slice adds a dedicated Workflow Definition store and authenticated API. It persists immutable graph revisions, lifecycle metadata and minimal lifecycle events. It does not create Workflow Runs or Node Runs, schedule work, execute nodes, call capability providers, create Background Jobs/Bundles, or perform machine-changing actions.

The C03 WorkflowDefinition graph remains immutable and DRAFT-only. Publish/activation state is stored separately as lifecycle metadata; it does not mutate the graph contract.

## 2. Resources and lifecycle

- A workflow has a backend-generated 32-character definition ID and an owner-scoped current version.
- Every version stores a canonical validated C03 definition and SHA-256 digest.
- Editing creates a new version in DRAFT. Existing versions are never overwritten or deleted.
- DRAFT → PUBLISHED requires an explicit authenticated request.
- PUBLISHED → ACTIVE requires a separate explicit authenticated request.
- ACTIVE → PUBLISHED is available through explicit deactivation.
- Only one version per owner/definition may be ACTIVE.
- Rollback means explicitly activating an older PUBLISHED version. The previously active version is demoted to PUBLISHED.
- Publish, activate and rollback only change metadata. They do not start execution. C12-A does not implement a separate human-presence approval token, so automated agents must not be given direct access to these lifecycle routes.

Every lifecycle mutation requires the expected lifecycle version. Version creation requires the expected current definition version and an Idempotency-Key. Create and version-create requests are idempotent for the same owner/key/payload; reusing a key with a different payload returns a conflict. C12-A does not expose lifecycle operations as AI tools; future Workflow Studio work must invoke publish/activate only from direct user actions.

## 3. API

All endpoints require an authenticated application session. Owner identity is read from the server-side SessionPrincipal; request bodies cannot set owner_id or lifecycle status.

| Method | Route | Behavior |
|---|---|---|
| POST | /api/workflows | Create version 1 as DRAFT; requires Idempotency-Key |
| GET | /api/workflows | List caller-owned workflows, bounded to 25 |
| GET | /api/workflows/{definition_id}?version=N | Read current or exact owner-owned version |
| POST | /api/workflows/{definition_id}/versions | Create next immutable DRAFT version; requires expected_version and Idempotency-Key |
| POST | /api/workflows/{definition_id}/versions/{version}/publish | Explicit DRAFT → PUBLISHED |
| POST | /api/workflows/{definition_id}/versions/{version}/activate | Explicit PUBLISHED → ACTIVE, demoting any previous active version |
| POST | /api/workflows/{definition_id}/versions/{version}/deactivate | Explicit ACTIVE → PUBLISHED |

Foreign-owner resources return the same 404 as missing resources. Stale versions and invalid lifecycle transitions return 409. Invalid graph data returns 422. Storage faults return 503; a write that committed but could not be verified tells the caller to read the resource before retrying.

There is intentionally no POST /api/workflow-runs route in this slice.

## 4. Persistence and migrations

Workflow data lives in a separate local workflows.sqlite3 database, not in the Job Store or Bundle Store. The configured path is WORKFLOW_STORE_PATH; the default is a dedicated per-user -Workflows state directory.

The database reuses the existing platform SecureStorageAdapter protection lease for the entire SQLite connection, requires WAL, foreign keys and synchronous=FULL, and fails closed on storage faults. Schema migrations are transactional:
- user_version 0 → 1 creates workflow heads and immutable version tables.
- user_version 1 → 2 adds lifecycle columns, append-only events and a unique one-active-version index.
- Unknown future schema versions are rejected without downgrade.

Storage growth is bounded to 100 workflows per owner, 100 versions per definition, 500 lifecycle events per definition, and 64 KiB per canonical definition. API responses include at most 50 recent lifecycle events. Events contain only event codes, owner, definition/version identity and timestamps. Workflow prompts, model responses, secrets, arbitrary logs and machine inventory are not stored.

## 5. Platform support and limitations

The store uses the reviewed platform storage factory. Windows and Linux use their current secure SQLite adapters and must pass their applicable native CI. macOS secure SQLite storage remains disabled by ADR-005 until C08 delivers and validates the native provider; the API returns storage unavailable rather than falling back to weaker permissions. Hosted CI evidence is not physical-device acceptance.

## 6. Verification and remaining work

- Store tests cover reopen, immutable versions, idempotency, owner isolation, lifecycle transitions, rollback, event history and migration failure behavior.
- API tests cover authentication, owner boundaries, draft-only creation, explicit lifecycle requests, stale versions and no Job Store calls.
- Exact-head CI is pending; do not describe this feature as production-ready until the applicable checks pass.
- Workflow execution, run monitoring, scheduling, node dispatch, retries and crash reconciliation belong to later C12-B/C work.
