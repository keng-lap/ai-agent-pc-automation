# AWF-C03 — Workflow Definition, Run and Node Run Contracts

- **Status:** Contract foundation implemented; API/persistence/dispatch remain out of scope for this change.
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
- registry-controlled node types and ports (`core.start`, `core.end`, `core.condition`, `capability.request`);
- unique node/edge IDs, valid source/output and target/input ports, at most one edge per input, and an acyclic graph;
- bounded JSON configuration with execution-bearing fields (shell, command, executable, script, credentials/secrets and similar fields) rejected.

The registry is metadata, not a dynamic plugin or dispatch mechanism. A capability node is a typed request only; it does not contain a command, executable, path, handler name or arbitrary script.

## 3. Run and Node Run contracts

A Workflow Run snapshot records:
- a new Workflow Run ID;
- owner ID;
- definition ID, version and immutable digest;
- immutable node snapshot;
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

All resources carry an owner identity. Cross-owner lookup must be indistinguishable from a missing resource (`404` semantics); do not reveal that another owner's resource exists. The current contract module provides the owner-boundary rule for future stores/APIs; no HTTP route or persistent store is added by this change.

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

The following Workflow Run endpoints remain future work for C12-B/C:
- `POST /api/workflow-runs` — create a Workflow Run snapshot from an exact caller-owned definition version.
- `GET /api/workflow-runs/{workflow_run_id}` — read one owner-scoped run and bounded events.
- `GET /api/workflow-runs/{workflow_run_id}/nodes` — read bounded Node Run records.

Every mutation requires an expected version or idempotency key as appropriate. Do not add workflow endpoints to the existing read-only `/api/jobs` surface. Do not expose an endpoint that turns an AI draft directly into an executable workflow.

## 6. Migration and compatibility note

- Existing `/api/jobs`, `JobRecord`, Job Monitor and Bundle APIs retain their current meaning and behavior.
- Existing Job IDs remain Background Job IDs. No backfill or reinterpretation as Workflow Run IDs is permitted.
- Existing Workflow Builder local graph fixtures remain prototype-only until a separately reviewed API/persistence integration is delivered.
- No database schema, migration, worker, scheduler, node dispatcher, publish operation or machine-changing side effect is introduced by this contract foundation.
- Any future persistence migration must define owner-scoped foreign keys, immutable definition revisions, run snapshots, unique event sequence constraints, bounded retention and crash/UNKNOWN recovery before implementation.
- The existing Windows installation and approval flows are unchanged. No Publisher Verification check is introduced.

## 7. AI draft and execution safety

AI-generated workflow output is untrusted draft content. The lifecycle is:
**AI proposes → user reviews → user edits → backend validates → save DRAFT**.

This contract does not implement publish, approve, execute, schedule, or auto-activate. A future execution engine requires a separate Product Owner authorization, capability-specific policy and approval checks, independent security review, and platform adapter integration. Capability discovery is never authorization.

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
- rejection of unknown fields.

This document is a contract and migration note, not evidence that the proposed HTTP routes or execution lifecycle are live.
