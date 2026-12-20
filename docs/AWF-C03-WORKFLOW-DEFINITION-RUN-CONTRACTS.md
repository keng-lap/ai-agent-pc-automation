# AWF-C03 — Workflow Definition, Run and Node Run Contracts

- **Status:** C12-A and C12-B are merged. C12-B fixed pure-control registry, sequential runtime, timeout/cancellation and crash-to-UNKNOWN reconciliation were merged via PR #338 (main commit `9a88c522c4e6d154098116c207e7dc5fee60f713`).
- **Issue:** #281
- **ADR authority:** ADR-004 (accepted); ADR-007 (accepted for operational data classes and retention principles).
- **Contract version:** `1.0`
- **Implementation:** `agent_backend.workflow_contract`

## 1. Resource identities

| Resource | Identity | Meaning |
|---|---|---|
| Workflow Definition | `definition_id` + `version` | Immutable, owner-scoped graph revision |
| Workflow Run | `workflow_run_id` | One requested execution of one exact definition revision |
| Node Run | `node_run_id` | One node's participation in one Workflow Run |
| Background Job | existing `job_id` | A bounded asynchronous capability operation |
| Bundle | existing `bundle_id` | Existing multi-program orchestration resource |

All IDs are backend-generated opaque identifiers. Workflow Run ID, Node Run ID, Job ID and Bundle ID are different identities. Correlation is explicit; IDs are never aliases. A node may correlate to a Background Job only when a future approved adapter creates that relationship.

## 2. Definition contract

A Workflow Definition is versioned, immutable after validation, and remains `DRAFT` in this contract. Editing creates a new version; a run snapshot captures the exact definition version and SHA-256 digest.

The v1.0 graph contract contains:
- one backend-generated definition ID, owner ID, positive version, name and UTC update timestamp;
- 2–100 nodes and at most 200 edges;
- registry-controlled node types with explicit `node_version` and fixed ports (`core.start`, `core.end`, `core.condition`, `capability.request`); the backend-owned v1.0 catalog defines typed input/output JSON Schemas, implementation status, side-effect class and platform metadata in `docs/AWF-E02-NODE-REGISTRY-CATALOG.md`;
- unique node/edge IDs, valid source/output and target/input ports, at most one edge per input, and an acyclic graph;
- bounded JSON configuration with execution-bearing fields (shell, command, executable, script, credentials/secrets and similar fields) rejected.

The registry is metadata, not a dynamic plugin or dispatch mechanism. A capability node is a typed request only; it does not contain a command, executable, path, handler name or arbitrary script.

## 3. Run and Node Run contracts

A Workflow Run snapshot records:
- a new Workflow Run ID;
- owner ID;
- definition ID, version and immutable digest;
- immutable full graph snapshot (nodes and edges);
- UTC creation time and a versioned lifecycle state;
- optional explicit Job/Bundle correlation identifiers, never reused as the Workflow Run ID.

Workflow Run states:
`CREATED → QUEUED → RUNNING → SUCCEEDED | FAILED | CANCELLED | UNKNOWN`.
Cancellation is only a state in the contract; no cancellation endpoint or process termination is implemented here. `UNKNOWN` is terminal until a separately designed reconciliation operation exists. Never auto-retry an UNKNOWN outcome.

Node Run states:
`PENDING → READY → RUNNING → SUCCEEDED | FAILED | UNKNOWN`, with `PENDING/READY → SKIPPED`.
Node Run has its own ID, parent Workflow Run ID, node ID, optimistic version and optional correlated Job ID. Node Run state is not inferred from Background Job state.

State transitions require an expected version. This rejects stale concurrent updates. Event sequence numbers are contiguous and monotonic per Workflow Run; event IDs are unique; event messages and event count are bounded.

## 4. Ownership and privacy

All resources carry an owner identity. Cross-owner lookup must be indistinguishable from a missing resource (`404` semantics); do not reveal that another owner's resource exists. C12-B's run store enforces owner-scoped reads and internal state transitions. Public lifecycle operations are limited to explicit owner-authenticated queue and cancellation requests; no arbitrary state mutation is exposed.

Operational run data is distinct from Chat transcripts, prompts, raw model responses and secrets. This contract stores none of those. Apply ADR-007 retention classes when persistence is separately designed; Chat retention remains a separate Product Owner decision.

## 5. API envelope and implementation status

C12-A mounts authenticated, owner-scoped Workflow Definition endpoints:
- `POST /api/workflows` — create a DRAFT definition (requires an Idempotency-Key).
- `GET /api/workflows` — list caller-owned workflow definitions.
- `GET /api/workflows/{definition_id}` — retrieve the caller-owned current or exact version.
- `POST /api/workflows/{definition_id}/versions` — create a new immutable DRAFT version (requires expected version and Idempotency-Key).
- `POST /api/workflows/{definition_id}/versions/{version}/publish` — explicit DRAFT-to-PUBLISHED transition.
- `POST /api/workflows/{definition_id}/versions/{version}/activate` — explicit PUBLISHED-to-ACTIVE transition.
- `POST /api/workflows/{definition_id}/versions/{version}/deactivate` — explicit ACTIVE-to-PUBLISHED transition.

Publish and activation update lifecycle metadata only; they do not create a Workflow Run or execute nodes. See `docs/AWF-C12-A-WORKFLOW-DEFINITION-STORAGE.md` for the storage and API contract.

C12-B's first durable run slice now implements:
- `POST /api/workflow-runs` — create a CREATED run snapshot only from an exact caller-owned ACTIVE definition version; requires an Idempotency-Key.
- `GET /api/workflow-runs/{workflow_run_id}` — read one owner-scoped immutable run/graph snapshot and bounded events.
- `GET /api/workflow-runs/{workflow_run_id}/nodes` — read owner-scoped Node Run records.
- `POST /api/workflow-runs/{workflow_run_id}/queue` — explicitly queue a CREATED run after full fixed-registry validation and an atomic current-ACTIVE-version check; requires an empty JSON object body.
- `POST /api/workflow-runs/{workflow_run_id}/cancel` — cancel a CREATED/QUEUED run or persist a cancellation request for a RUNNING run; requires an empty JSON object body.

Run creation is record-only: it does not queue or execute nodes, publish or activate definitions, dispatch capabilities, or invoke Jobs/Bundles/processes/installers. Every run is bound to the exact ACTIVE definition version and digest in one SQLite transaction. Run and Node Run IDs remain distinct. PR #337 adds internal transactional state-transition methods with optimistic versions and append-only events. The #291 runtime continuation adds a local sequential worker and only the bounded queue/cancel endpoints. No caller can select a handler or set an arbitrary state. Do not add workflow endpoints to the existing `/api/jobs` surface or expose an endpoint that turns an AI draft directly into an executable workflow.

## 6. Migration and compatibility note

- Existing `/api/jobs`, `JobRecord`, Job Monitor and Bundle APIs retain their current meaning and behavior.
- Existing Job IDs remain Background Job IDs. No backfill or reinterpretation as Workflow Run IDs is permitted.
- Existing Workflow Builder local graph fixtures remain prototype-only until a separately reviewed API/persistence integration is delivered.
- C12-A adds the definition schema and lifecycle API. C12-B adds separate Workflow Run, Node Run and Workflow Run Event tables in the same protected Workflow database; they remain distinct from Job and Bundle tables. C12-B state transitions update run/node rows, canonical run snapshots and bounded events in a single transaction. The #291 continuation adds a single-process sequential worker for fixed pure-control nodes only; it does not call Jobs, Bundles, processes, installers or any machine-changing capability.
- Any future persistence migration must define owner-scoped foreign keys, immutable definition revisions, run snapshots, unique event sequence constraints, bounded retention and crash/UNKNOWN recovery before implementation.
- The existing Windows installation and approval flows are unchanged. No Publisher Verification check is introduced.

## 7. AI draft and execution safety

AI-generated workflow output is untrusted draft content. The lifecycle is:
**AI proposes → user reviews → user edits → backend validates → save DRAFT**.

This contract does not implement auto-publish, AI approval, or scheduling. C12-A implements explicit owner lifecycle requests; C12-B run creation accepts only ACTIVE versions and records a CREATED snapshot. Execution begins only after an authenticated owner explicitly queues the run. The current registry executes only pure `core.start`, `core.end`, and `core.condition` nodes. `capability.request` is unavailable and rejected before queueing; future side-effecting nodes require capability-specific policy, exact-action approval, and platform adapter readiness. AI must never publish, approve or start a run on its own. Capability discovery is never authorization.

## 8. Verification matrix

The accompanying backend tests cover:
- strict versioned schema and DRAFT-only definitions;
- registry type/port enforcement and rejection of execution-bearing configuration;
- duplicate IDs, dangling edges, invalid input fan-in and graph cycles;
- immutable run snapshots and distinct resource identifiers;
- owner-boundary behavior;
- valid/invalid state transitions and optimistic version conflicts;
- terminal UNKNOWN behavior;
- monotonic event ordering, run correlation and bounded event messages;
- rejection of unknown fields;
- fixed Node Registry catalog metadata, node-version compatibility and authenticated read-only catalog API;
- fixed registry and sequential conditional execution;
- explicit queue and current-ACTIVE-version revalidation;
- capability-node rejection and zero Job/Bundle calls;
- cancellation, timeout, shutdown, failure and crash recovery to terminal UNKNOWN without automatic retry.

This document records the C12-B contract and implementation boundary. PR #338 merged the queue/cancel routes, fixed registry, sequential local worker, timeouts, cancellation boundaries and startup crash reconciliation. Its Core CI, Windows Process Containment, Windows Authenticator DPAPI, and CodeQL JavaScript/TypeScript, Python and Actions checks passed on exact HEAD `76a803223f5694008ef1529819f64bd350d1a955`; CodeQL Swift was queued but no Swift files changed. Local checks were not verified in that GitHub-only session.
