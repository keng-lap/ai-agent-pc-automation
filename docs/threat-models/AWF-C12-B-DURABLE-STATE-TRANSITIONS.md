# Threat Model — AWF-C12-B Durable Workflow State Transitions

- **Status:** Draft for implementation review
- **Author:** Coding agent
- **Date:** 2026-12-19
- **Base commit:** 70c9a53e7fd30eb32ea9f4e1d2a23826fbbff2cb
- **Branch:** feat/AWF-C12-B-durable-state-transitions
- **Scope:** Owner-scoped transactional persistence of Workflow Run and Node Run state transitions with append-only events. No dispatcher or node handler is included.
- **Authority:** AGENTS.md; AWF-C03 v1.0; ADR-004/005/007; issue #291; PR #336 merged.

## 1. Intended behavior and non-goals

Persist validated state transitions for an existing Workflow Run and its Node Runs. Each mutation must be owner-scoped, optimistic-version guarded, transactionally update the canonical snapshot/row, and append exactly one bounded event. Rejected transitions must leave all rows and events unchanged.

This slice does not queue work, schedule or dispatch nodes, execute any node implementation, invoke capabilities, create Jobs/Bundles, access the OS, or perform machine-changing actions. It adds no public API endpoint and no AI-triggered state mutation.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Workflow Run / Node Run state | Strict enum transitions, owner scope, expected-version compare-and-swap |
| Immutable definition and graph snapshot | Preserve definition identity/digest/nodes/edges; only lifecycle state/version may change |
| Event history | Append-only contiguous sequence, unique event ID, fixed event names/messages, per-run bound |
| Owner identity | Server-supplied owner only; foreign resources remain indistinguishable from missing |
| Existing Jobs/Bundles and PC | No calls, ID reuse, or state coupling |

## 3. Actors and trust boundaries

The store is called by trusted backend orchestration code only. Owner IDs, run IDs, node-run IDs, target states, and expected versions are validated inputs. No browser route or model/provider can call these methods in this slice. SQLite and platform secure-storage lease remain the persistence boundary.

## 4. Data-flow trace

Backend caller → validate owner and opaque identifiers → begin IMMEDIATE transaction → read owner-scoped run/node row → validate persisted snapshot and current version → apply backend-owned transition table → conditional UPDATE with expected version → append fixed event → commit → re-read and validate durable record.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Mitigation / invariant | Test evidence |
|---|---|---|---|
| T-01 | Cross-owner state mutation | Every lookup/update includes owner ID; foreign and missing are same not-found result | Foreign-owner transition tests |
| T-02 | Stale concurrent worker overwrites state | BEGIN IMMEDIATE plus expected-version compare-and-swap; stale version conflicts | Stale version and concurrent mutation tests |
| T-03 | Invalid or terminal state transition | Backend-owned transition maps only; invalid transitions conflict and write no event | Transition matrix tests |
| T-04 | Snapshot/row divergence | Update row and canonical snapshot in one transaction; read-back validates equality | Reopen and snapshot consistency tests |
| T-05 | Event injection or unbounded growth | Fixed event type/message mapping; event cap checked in same transaction | Fixed-message and event-cap rollback tests |
| T-06 | Node from another run is mutated | Query by owner, workflow run ID and node run ID together | Foreign-run node identity tests |
| T-07 | Node progresses after parent is terminal/not running | Require parent run state RUNNING before node transition | Parent-state rejection tests |
| T-08 | Partial write on storage failure | Transaction rollback; committed-but-unverified reported distinctly | Failure-injection and rollback tests |

## 6. Security invariants

- No transition may change definition ID/version/digest, graph nodes or edges.
- No caller-provided free-form event text is accepted.
- Every mutation is one atomic transaction and includes the expected version.
- A rejected mutation MUST append zero events and make zero capability/Job/Bundle calls.
- Workflow SUCCEEDED requires every Node Run to be SUCCEEDED or SKIPPED.
- Workflow FAILED requires at least one FAILED Node Run and no unfinished Node Runs.
- A RUNNING workflow may become CANCELLED only after every Node Run is SUCCEEDED or SKIPPED and at least one Node Run is SKIPPED; active, failed or unknown node outcomes cannot be labelled CANCELLED.
- Node transitions are permitted only while the parent Workflow Run is RUNNING.
- No public API, scheduler, worker, or side-effect dispatcher is added.

## 7. Verification plan

| Test ID | Case | Expected result |
|---|---|---|
| ST-01 | CREATED → QUEUED → RUNNING | Durable row and snapshot versions advance; events sequence contiguously |
| ST-02 | Invalid transition / terminal replay | Conflict; state/version/event count unchanged |
| ST-03 | Stale expected version | Conflict; no mutation |
| ST-04 | Foreign owner or missing run | Same not-found behavior; no mutation |
| ST-05 | PENDING → READY → RUNNING → SUCCEEDED node | Durable node row advances with parent RUNNING |
| ST-06 | Node transition with parent not RUNNING | Conflict; no node/event mutation |
| ST-07 | Wrong workflow_run_id + node_run_id pair | Not found; no mutation |
| ST-08 | Event quota reached | Transaction rolls back state and snapshot update |
| ST-09 | Premature SUCCEEDED / FAILED / CANCELLED | Conflict until node outcomes satisfy the aggregate-state invariant |
| ST-10 | Reopen database | State, versions, snapshots and events remain consistent |
| ST-11 | Inject storage failure | No partial state/event write |

## 8. Privacy, logging, and retention

No new data classes or external destinations. Event messages are fixed backend-authored constants and contain no prompts, outputs, secrets, raw errors, machine paths, or user text. Existing event quota and protected SQLite storage remain authoritative.

## 9. Residual risks and decisions required

No runtime executor exists yet. This slice does not prove crash recovery or execution idempotency; those remain later C12-B work. Capability execution remains disabled until its provider and exact-action approval contracts are separately satisfied.

## 10. Review disposition

- [x] Scope is bounded to persistence state transitions
- [x] Existing platform security and approval boundaries preserved
- [x] Negative tests specified
- [ ] Implementation and tests completed
- [ ] Exact-head CI verified
- **Disposition:** DRAFT — not an independent security review
