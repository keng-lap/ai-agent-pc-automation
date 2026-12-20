# AWF-C12-B — Durable Workflow Run and Node Run Store

- **Status:** Complete and merged in PR #338 (main commit `9a88c522c4e6d154098116c207e7dc5fee60f713`). Durable snapshots, guarded transitions, fixed core-node registry, sequential executor, queue/cancel lifecycle, timeout and crash reconciliation are in main.
- **Issue:** #291
- **Base main for initial slice:** 67024c98a72ca6ebcdd2f300c98ff65456510c06
- **Initial PR:** #336, merged as `70c9a53e7fd30eb32ea9f4e1d2a23826fbbff2cb`
- **Merged PR:** #338 — https://github.com/keng-lap/ai-agent-pc-automation/pull/338
- **Merged PR head:** `76a803223f5694008ef1529819f64bd350d1a955`
- **Merge commit:** `9a88c522c4e6d154098116c207e7dc5fee60f713`
- **Contract:** AWF-C03 v1.0, with the complete immutable graph (nodes and edges) captured in each run snapshot.
- **Storage:** Existing protected Workflow SQLite database; schema migration v2 → v3.

## Node Registry metadata boundary

AWF-E02 / issue #345 adds the versioned read-only Node Registry catalog described in `docs/AWF-E02-NODE-REGISTRY-CATALOG.md`. C12-B continues to own the fixed runtime handlers and executor; the metadata catalog does not create a second dispatch table, plugin system or authorization source. Runtime preflight validates each node's explicit `node_version` against the same fixed catalog before execution. Capability-backed nodes remain unavailable.

## 1. Delivered boundary

This slice creates durable, owner-scoped Workflow Run and Node Run records from an exact ACTIVE Workflow Definition version. It stores the immutable definition graph, version and digest; creates distinct backend-generated Node Run IDs; and appends a bounded creation event.

It deliberately stops short of execution: the initial PR #336 persists `CREATED` runs and exposes read APIs only. PR #337 adds guarded durable Workflow Run / Node Run state transitions and bounded events. The current #291 continuation adds explicit authenticated queue/cancel operations and a single-process local worker. Only fixed, pure control nodes (`core.start`, `core.end`, `core.condition`) are executable. `core.condition` compares two finite JSON scalar literals with a fixed operator set; runtime input expressions are not part of v1. `capability.request` is registered as unavailable and is rejected before queueing. The worker never calls capability providers, creates Background Jobs/Bundles, launches processes, performs PC actions, or infers authorization from provider availability.

## 2. Storage model

Schema v3 adds three tables to the existing protected Workflow database:

- `workflow_runs`: owner/run identity, exact definition identity/version/digest, canonical immutable definition and run snapshot, initial state/version, idempotency binding and timestamps.
- `workflow_node_runs`: one distinct PENDING Node Run per node in the immutable graph; separate from Workflow Run, Job and Bundle identities.
- `workflow_run_events`: append-only, contiguous per-run event sequence with unique event IDs, optional Node Run correlation and bounded allowlisted event text.

Foreign keys keep Node Runs and events attached to the same owner/run. Unique constraints prevent duplicate node identity and duplicate owner-scoped idempotency keys. The migration is transactional; an unsupported/failing migration leaves the prior schema version intact. Existing Job and Bundle stores are unchanged.

Run creation is performed in one `BEGIN IMMEDIATE` transaction against the definition lifecycle row. The exact requested version must be ACTIVE at the time of insertion. This closes the race between a separate ACTIVE check and concurrent deactivation. A repeated idempotency key with the same definition/version returns the existing run; reuse with a different payload conflicts.

## 3. API

All routes require the existing authenticated application session. Owner identity comes only from the server-side SessionPrincipal.

| Method | Route | Behavior |
|---|---|---|
| POST | `/api/workflow-runs` | Create a CREATED snapshot from an exact ACTIVE definition version; requires Idempotency-Key |
| GET | `/api/workflow-runs/{workflow_run_id}` | Read owner-scoped run, full immutable graph snapshot and bounded events |
| GET | `/api/workflow-runs/{workflow_run_id}/nodes` | Read owner-scoped Node Run records |
| POST | `/api/workflow-runs/{workflow_run_id}/queue` | Explicitly queue an owner-scoped run after fixed-registry and current-ACTIVE-version preflight; requires JSON body {} |
| POST | `/api/workflow-runs/{workflow_run_id}/cancel` | Cancel an unstarted run immediately or persist a cancellation request for a running run; requires JSON body {} |

Draft/unpublished/inactive versions cannot create runs. Foreign-owner and missing resources share 404 semantics. Stale or conflicting idempotency requests return 409. Storage uncertainty returns 503 and instructs the caller to read before retrying.

## 4. Limits and privacy

- At most 100 Workflow Runs per owner in this initial bounded slice.
- At most 100 Node Runs per run, matching the graph contract.
- At most 500 events per run; event text is at most 240 characters.
- Snapshot/definition payloads retain existing bounded graph limits.
- No prompts, model responses, secrets, arbitrary node output, machine inventory or raw logs are persisted.
- The existing platform secure-storage lease protects the SQLite database and sidecars; unsupported providers remain unavailable with no plaintext fallback.

## 5. Test matrix

- Fresh schema and v2 → v3 migration.
- Transaction rollback on a failed v2 → v3 migration.
- ACTIVE-only exact-version run creation; draft and inactive versions rejected.
- Owner isolation and 404 equivalence.
- Idempotent replay and changed-payload conflict.
- Full graph/digest snapshot immutability across reopen.
- Distinct Workflow Run / Node Run identities and PENDING initial state.
- Contiguous initial event sequence and event bounds.
- Workflow Run / Node Run transition maps, stale-version conflicts, owner isolation and parent RUNNING precondition.
- Aggregate terminal-state invariants: SUCCEEDED requires all nodes SUCCEEDED/SKIPPED; FAILED requires a failed node and no unfinished nodes; RUNNING cancellation requires all nodes SUCCEEDED/SKIPPED and at least one SKIPPED node.
- Atomic row/snapshot/event updates, rollback on event-write failure, and persistence across database reopen.
- API authentication, strict request fields, idempotency header and no Job Store calls.
- Fixed registry validation, explicit queue gating, condition true/false traversal and skipped unselected branches.
- Capability-node rejection before queue mutation; deactivated-version queue rejection.
- Owner-scoped cancellation, queued cancellation, running cancellation events and terminal node failure.
- Monotonic timeout, shutdown boundary, transient worker storage recovery and crash-to-UNKNOWN reconciliation; UNKNOWN is never re-queued.
- Existing C12-A migration, lifecycle, Job and Bundle regression suites.

## 6. Rollback

Remove only schema-v3 run tables, run routes and run-store methods from a forward corrective migration/PR. Do not downgrade or delete existing C12-A definitions/lifecycle data. Do not modify Job or Bundle stores. A code revert is safe only when no run records need preservation; otherwise retain the additive tables and disable run creation while preserving reads.

## 7. Runtime execution boundary

- Only the authenticated owner can queue or cancel a run. CREATED runs do not execute until an explicit queue request.
- Queue preflight validates the complete immutable graph against the fixed backend registry and rechecks that the exact workflow version is still ACTIVE inside the same SQLite transaction as CREATED → QUEUED.
- The fixed registry implements only `core.start`, `core.end`, and `core.condition`. Condition nodes use literal finite JSON scalar operands and one of the fixed comparison operators; no user-defined expression, variable lookup, script, or dynamic handler is evaluated.
- `capability.request` is unavailable. A graph containing one is rejected before queue state changes. No Jobs/Bundles/provider/process/installer calls occur.
- The single-process worker polls durable QUEUED runs, transitions them through RUNNING, executes nodes sequentially, follows the selected condition edge, and marks unselected branch nodes SKIPPED. A run is SUCCEEDED only when every Node Run is SUCCEEDED or SKIPPED.
- Cancellation before execution settles the run as CANCELLED and skips every node. Cancellation during execution is recorded as an event and takes effect at the next node boundary; an already-running pure control node is not force-killed.
- Fixed node and overall run deadlines use a monotonic clock. Timeout, shutdown interruption, unexpected execution uncertainty, and startup recovery of a RUNNING run settle unfinished Node Runs and the Workflow Run as UNKNOWN. UNKNOWN is terminal and is never auto-retried. Durable QUEUED runs may be picked up after restart because execution had not begun.
- A node failure is terminal for that run; remaining nodes are skipped. No automatic retry or rollback is performed.
- Capability/side-effect nodes remain unavailable until separate provider, policy and exact-action approval gates exist. No AI-generated draft may self-publish, self-approve, queue, or start a run.

## 8. C12-B verification record

- Core CI on exact PR head: PASS — Backend 1,021 passed / 41 skipped; Ruff all checks passed; Frontend Unit, Desktop/Mobile E2E, UI Quality Evidence and Build passed.
- Windows Process Containment: PASS.
- Windows Authenticator DPAPI: PASS.
- Dynamic CodeQL: JavaScript/TypeScript, Python and Actions PASS; Swift remained queued on a macOS runner and no Swift files changed in PR #338.
- Local tests/Ruff: NOT VERIFIED in the GitHub-only session.
- PR #338 was merged after separate Product Owner approval. No independent security review was added.
