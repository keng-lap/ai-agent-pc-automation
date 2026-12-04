# P6-612-F6 — Bundle Status, Events API, and Read-only Monitor

## Scope

F6 exposes backend-owned bundle execution progress and a read-only UI. It does not create approval challenges, dispatch install jobs, retry work, or change outcomes.

## Status API

`GET /api/software/install/bundles/{bundle_id}` remains owner-scoped and status-only. For approved bundles it now includes:

- `execution_state`: backend-derived aggregate state from the F5 coordinator
- `current_item_id`: current child identifier, when present
- per-item `state` and fixed `result_code`

The existing approval lifecycle `state` remains separate for backward compatibility. The response never includes persisted approval bindings, installer URLs, digests for child evidence, command lines, stdout/stderr, or exception text.

## Append-only events API

`GET /api/software/install/bundles/{bundle_id}/events?after_sequence={n}&limit={n}`

- Owner-scoped through the authenticated principal.
- Cursor is a monotonically increasing SQLite sequence; page size is bounded to 1–100.
- Returns only fixed event categories, item identifiers, previous/current state, allowlisted result-code-shaped values, and timestamps.
- Event rows are append-only; update/delete triggers reject mutation.
- No credentials, TOTP values, approval binding JSON, process output, executable paths, or raw errors are recorded.

The store records approval, child-state, and aggregate-state transitions in the same protected SQLite database used by the bundle execution records.

## UI

`BundleMonitorComponent` displays:

- Bundle aggregate state and current item
- Each program's package name, version, architecture, scope, dependency list, state, and result code
- A chronological event timeline

It polls status/events every 2 seconds while the bundle is active, requests only events after the last received sequence, and stops polling after terminal outcomes or `PAUSED_REBOOT`. A temporary read failure displays a generic message and the next poll may recover. The UI is read-only: it has no retry, resume, force-success, cancel, or state-edit controls.

`SetupListComponent` accepts an optional `bundleId` input and renders the monitor when the parent supplies a valid identifier. The current setup-list review flow still does not create or confirm a bundle; wiring the bundle approval response into this input remains an integration step for the later end-to-end phase.

## Reboot behavior

`PAUSED_REBOOT` is shown as waiting for post-reboot verification. F6 does not implement reboot detection, verification, or resume. It stops polling this paused bundle and does not offer a manual override. The F5 global queue hold remains in force.

## Validation

Synthetic backend tests cover append-only event history, owner scoping, bounded pagination, and status response shape. Frontend CI validates the standalone monitor component and Setup List integration. No live WinGet process, installer, UAC prompt, elevation, or PC mutation is invoked.

## Gates and limitations

- The owner-scoped in-app live-execution setting is persisted and OFF by default. The read-only monitor does not change that setting or dispatch work; enabling/disabling is handled by the authenticated application control without a separate TOTP prompt.
- F6 does not change bundle approval/TOTP semantics or F5 dispatch.
- F6 does not claim the independent A4 review was performed.
- Live acceptance remains gated on the separately controlled enablement decision and end-to-end test phase.
