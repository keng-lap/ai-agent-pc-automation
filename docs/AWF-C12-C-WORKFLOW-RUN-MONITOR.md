# AWF-C12-C — Workflow Run Monitor Contract

- **Issue:** #292
- **Parent Epic:** #263 (Phase P4)
- **Status:** Implementation contract for the owner-scoped, read-only Workflow Run Monitor.
- **Base:** `9a88c522c4e6d154098116c207e7dc5fee60f713`
- **Dependencies:** C12-B #291 (merged PR #338), C03 #281 (closed), monitor discovery #270 (closed / PR #276).
- **Authority:** AGENTS.md; accepted ADR-001–005 and ADR-007 in `docs/AWF-P0-005-CROSS-PLATFORM-ARCHITECTURE-ADRS.md`; AWF-C03 v1.0; C12-B run store/runtime contract; UI Quality Gate v1.0.

## 1. Objective and boundary

Provide truthful, owner-scoped visibility into Workflow Runs, their Node Runs, and persisted lifecycle events. Integrate the new Workflow Run view into the existing Job Monitor workspace without changing the meaning or behavior of PC install/uninstall jobs or Bundle monitoring.

This is a read-only monitor. It must not create, queue, cancel, retry, resume, publish, activate, or otherwise mutate workflows. It does not execute workflows or create new operational data.

## 2. Source of truth and state semantics

The backend Workflow Run / Node Run store is authoritative. The UI must never infer a state from elapsed time, browser state, process exit, missing records, or a stale response.

Workflow Run states are exactly:
- `CREATED` — a durable run snapshot exists; it has not been queued.
- `QUEUED` — explicitly queued and waiting for the local runtime worker.
- `RUNNING` — the runtime worker has started the run.
- `SUCCEEDED`, `FAILED`, `CANCELLED`, `UNKNOWN` — terminal outcomes from the backend.

There is no Workflow Run `WAITING` state in contract v1.0. Node Run states are `PENDING`, `READY`, `RUNNING`, `SUCCEEDED`, `FAILED`, `SKIPPED`, and `UNKNOWN`. The UI may describe PENDING/READY nodes as waiting/ready, but must not invent a run-level WAITING state.

A `workflow.cancel_requested` event is a request marker, not a terminal state. The UI may show “Cancellation requested” while the authoritative Workflow Run state remains RUNNING.

## 3. Read-only API

### List

`GET /api/workflow-runs?limit=25`

- Authenticated via the existing `require_session`; owner identity comes only from `SessionPrincipal.owner_sub`.
- `limit` is an integer from 1 through 25 (default 25).
- Results are ordered by `updated_at DESC, workflow_run_id DESC` for deterministic ties.
- The response is a safe summary only: run ID, definition ID/version/name, run state/version, created/updated timestamps and node count.
- No owner ID, definition digest, correlated Job ID, node config, input/output, prompt, provider response, or raw log is returned.
- Unknown/foreign resources are not enumerated; the query is owner-filtered in the database.

### Detail

`GET /api/workflow-runs/{workflow_run_id}/monitor`

- Same authentication and owner scope.
- Returns the run summary, safe workflow metadata, node descriptors (`node_id`, registered `type_id`, bounded display `label`), Node Run IDs/states/versions (without correlated Job IDs), and at most the latest 100 persisted lifecycle events in chronological order.
- Does not return node config, graph edge payloads, inputs, outputs, prompts, provider responses, secrets, arbitrary logs, local paths or machine inventory.
- The detail DTO includes an explicit `events_truncated` indicator when older events exist outside the returned window.
- Event messages originate only from the fixed C12-B store lifecycle messages. Event type must be in the monitor allowlist; unknown event types fail the response rather than being rendered as trusted activity.

### Errors

- Missing and cross-owner run IDs return indistinguishable 404 responses.
- Storage unavailable/uncertain returns 503; it must not be converted into an empty successful list.
- Invalid limits/IDs fail validation.
- GET endpoints have no side effects and make no Job, Bundle, worker, approval, or capability calls.

## 4. Frontend behavior

- Add a standalone Workflow Run Monitor component under the existing Job Monitor workspace.
- Keep generic Job, software install/uninstall, and Bundle resources in their existing views and APIs. Never reuse IDs or map one resource's state onto another.
- Show run summary, state, timestamps, definition version, node-level state, and a chronological lifecycle timeline.
- Render only safe DTO fields. Use Angular interpolation/text bindings; never render backend strings as HTML.
- Show no inputs/outputs/raw logs because contract v1.0 does not persist them. Do not fabricate placeholders that imply the data exists.
- Initial load, unavailable, empty, stale, and successful states are explicit. On refresh failure retain the last successful snapshot with a visible stale/unavailable marker and its last-checked timestamp.
- Prevent overlapping polls. Poll active runs/details every 5 seconds; reduce list polling to 30 seconds when no run is active; stop detail polling after a terminal state. Manual refresh remains read-only.
- Selection changes cancel the previous detail subscription; late responses for an old selection must not replace the current selection.
- Events are de-duplicated by sequence, kept in chronological order, and bounded to the latest 100.
- Thai and English labels are required. State meaning must not rely on color alone. Keyboard and screen-reader semantics follow the existing monitor patterns.

## 5. Monitor groups

C12-C supports manual and rule-based groups in the UI:
- Manual groups contain explicitly selected Workflow Run IDs.
- Rule-based groups match one exact Workflow Run state from the v1.0 state enum.
- Group names and memberships exist only in component memory for the current page session.
- No localStorage, browser database, backend table, API, or other persistence is introduced. Groups reset when leaving the Job Monitor or reloading the page; the UI must disclose this.
- Group actions are local presentation/filter operations only and never change Workflow Run state.
- Durable/shared organization groups require a separate card and an explicit data-retention/persistence decision.

## 6. Test matrix

- API: authenticated owner list, default/max/min limit, stable ordering, empty list, foreign owner not listed, foreign/missing detail 404 equivalence, storage unavailable 503.
- Safe DTO: no owner ID, digest, config, input/output, or arbitrary log fields; only allowlisted event types/messages; latest 100 events chronological and truncation flag accurate.
- Node correlation: every Node Run belongs to the selected Workflow Run and maps to one safe node descriptor; inconsistent store data fails closed.
- UI: exact state labels (including CREATED and cancellation-requested event); no fabricated WAITING state; run selection/detail; node states; event timeline ordering and bounds; empty/loading/unavailable/stale states; Thai/English; manual/rule group creation, filtering, deletion, and session-only disclosure.
- Polling: non-overlap, active/idle intervals, stop on terminal detail, selection changes ignore old responses, and failed refresh retains stale snapshot.
- Regression: existing Job Monitor, install/uninstall monitor, Bundle Monitor, and their APIs remain unchanged.
- E2E: desktop/mobile monitor navigation, state details, groups, keyboard use, and API unavailable behavior.

## 7. Limits and exclusions

- No database migration, persistent group storage, raw logs, node inputs/outputs, external providers, cloud/LAN services, push/WebSocket infrastructure, notifications, workflow mutation controls, capability execution, or changes to Jobs/Bundles.
- The monitor does not claim live progress percentages or ETA.
- No independent security review task is created by this contract; implementation threat-model status and any review limitations are reported accurately.
