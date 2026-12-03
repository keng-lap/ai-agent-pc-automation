# P6-612-D — Bundle Job Monitor Contract

- **Status:** Reconciled design contract proposal; read-only UI/API contract, not runtime authorization
- **Parent:** P6-612-A accepted 2026-12-03
- **Predecessor:** P6-612-B Setup List & Plan Review (PR #178, Draft/unmerged)
- **Orchestration dependency:** P6-612-C (PR #179, Draft/unmerged; no runtime orchestration authorized by that document)
- **Branch:** `docs/P6-612-D-bundle-job-monitor-contract`
- **Base:** `docs/P6-612-C-bundle-orchestration-contract` at `94dfb981b95eb7290ffd22abfbe300dd4dac67e9`
- **Scope:** Parent/child bundle status presentation, event timeline, truthful progress, partial outcomes, and read-only reconciliation guidance.
- **Non-goal:** Starting, approving, advancing, retrying, cancelling, resuming, or otherwise mutating a bundle or child job.

## 1. Purpose

Provide one trustworthy operational view for a multi-program setup. The user must be able to understand the parent bundle, each included/excluded child, dependency order, exact child state, recent lifecycle events, partial completion, and what must be reconciled after interruption.

The monitor is a presentation of backend-owned durable state. It is not an execution controller and must never infer success from a missing job, elapsed time, process exit code, browser state, or a stale response.

## 2. Existing implementation and gap

The existing Job Monitor has separate read-only views for `GET /api/jobs` and `GET /api/software/install/jobs`. It already distinguishes active/history, displays normalized job events, and warns on UNKNOWN. It does not yet have a parent bundle record, child-to-parent correlation, bundle dependency/status summary, or a bundle-level event stream.

P6-612-C proposes backend-owned bundle summary and event resources. P6-612-D consumes those resources only after their contract and implementation are separately authorized and available. This document does not claim those routes currently exist.

## 3. User experience

### Bundle list and detail

- Add a Bundle section to Job Monitor; preserve the existing single-job views and behavior.
- List at most 25 owner-visible bundles, sorted by most recently updated with a stable tie-break.
- Each row shows environment/bundle name, opaque Bundle ID (copyable only if existing UI conventions allow), aggregate state, included item count, verified successes, blocked/not-started count, creation/update times, and last status-check time.
- Selecting a bundle opens a detail view with an aggregate summary, dependency-ordered child list, and event timeline.
- Included and excluded items are visually distinct. Excluded items do not count toward completion, but remain visible as excluded.
- Child rows show display name, canonical package ID, exact version, source, architecture, scope, dependency state, bundle-authorization membership/dispatch eligibility, child job state, normalized result code, and timestamps only when the backend supplies them.
- Do not display reservation secrets, TOTP, approval tokens, raw installer output, raw command lines, local paths, or certificate/private key material.

### Truthful aggregate progress

The UI may show counts such as `3 of 5 included items verified`; it MUST NOT manufacture a percentage or time estimate. The aggregate state is supplied by the backend and must be consistent with child states.

- `REVIEW_REQUIRED`: bundle is not execution-ready.
- `AWAITING_BUNDLE_APPROVAL`: the immutable bundle revision is ready for its single TOTP approval; no child is authorized yet.
- `APPROVED`: one valid one-use authorization is bound to the exact bundle digest; no child is implied queued or running.
- `QUEUED`: one child has a durable queue record.
- `RUNNING`: one child is claimed/running/verifying.
- `PAUSED_REBOOT`: a child needs restart and post-restart verification.
- `COMPLETED_WITH_FAILURES`: all eligible independent work is complete; one or more children definitively failed or were blocked by dependency, with no unresolved UNKNOWN.
- `COMPLETED_WITH_UNKNOWN`: eligible independent work is complete and at least one child remains UNKNOWN; this takes precedence over failure.
- `SUCCEEDED`: every included executable child is independently verified SUCCEEDED.
- `FAILED`: no included executable child succeeded and all attempted children failed definitively, with no UNKNOWN.
- `PAUSED_REBOOT`: a child requires reboot and post-reboot verification.
- `UNKNOWN`: bundle/child state cannot be established safely; no new child dispatch may occur until reconciled.
- `BLOCKED`: validation, policy, evidence, dependency, or storage precondition prevents progression.
- `CANCELLED`: only when the backend confirms cancellation before any child started.

The frontend must validate enum values and cross-field consistency. Unknown values or contradictory aggregates render as unavailable/inconsistent, never as success.

### Child state dimensions

Readiness, approval, queue, execution, and outcome are separate. Display them as separate labels or a compact state breakdown; never collapse READY into approved or QUEUED into running.

Allowed child lifecycle values follow P6-612-C: PROPOSED, RESOLVING, READY, BLOCKED, EXCLUDED, QUEUED, CLAIMED, RUNNING, VERIFYING, REBOOT_REQUIRED, SUCCEEDED, FAILED, UNKNOWN, BLOCKED_DEPENDENCY. Bundle approval is shown at parent level; child approval display is a derived authorization-membership/dispatch state, not a separate TOTP.

### Event timeline

- Show backend-recorded lifecycle events in deterministic order (oldest first in the visible timeline).
- Each event has a monotonic per-bundle sequence, UTC timestamp, allowlisted event code, normalized level, optional item reference, and bounded redacted message.
- Events are append-only from the monitor's perspective. The client does not create, edit, or delete events.
- Fetch a bounded page (maximum 100 events) and use an opaque backend cursor/sequence for subsequent pages. Reject duplicate or out-of-order sequence values; de-duplicate by sequence.
- Clearly distinguish event time from the browser's local display time.
- Missing event history is shown as “No events recorded”; never synthesize events from observed state changes.

## 4. Read-only API contract (proposal)

The exact routes are subject to P6-612-C backend API design and implementation approval:

- `GET /api/software/install/bundles?limit=25` — owner-bound bounded bundle summaries.
- `GET /api/software/install/bundles/{bundle_id}` — owner-bound parent plus bounded child summaries.
- `GET /api/software/install/bundles/{bundle_id}/events?limit=100&after={cursor}` — owner-bound event page.

All are read-only. They MUST NOT create proposals, approvals, reservations, jobs, dispatch worker work, consume TOTP, resume work, or mutate state. Unknown and cross-owner IDs use indistinguishable not-found behavior. Authentication and loopback protections match existing protected APIs. Invalid limits/cursors fail closed.

The bundle detail response includes:
- `checked_at`, `bundle_id`, owner-safe display metadata, revision, review digest fingerprint (non-authorizing display only), aggregate state, included/excluded counts, created/updated timestamps;
- ordered child summaries with item ID, dependency references, readiness, approval state, execution state, normalized outcome/result code, child job reference, and timestamps;
- `next_action_state` as descriptive backend state only, never an executable command or authorization token.

The event response includes a bounded event array, stable sequence, and opaque next cursor. It does not return raw logs or arbitrary event payloads.

## 5. Refresh, stale data, and reconciliation

- Poll active bundles at a bounded interval no faster than every 5 seconds; use a single in-flight request per resource and avoid overlapping polls.
- Poll less frequently or stop automatic polling for terminal bundles; manual refresh remains read-only.
- On request failure, show an explicit unavailable/stale indicator and retain the last successful snapshot only with its timestamp and a clear stale label. Do not clear a known result and do not relabel stale data as live.
- On successful refresh, replace the snapshot atomically. Ignore responses for a previously selected bundle after selection changes.
- A browser disconnect does not cancel or fail a job.
- After backend restart, the monitor displays only backend-reconciled state. If reconciliation is pending or ambiguous, display UNKNOWN/RECONCILIATION_REQUIRED; do not infer that queued work can safely resume.
- For UNKNOWN, show a clear warning: no automatic retry. Provide read-only guidance to inspect the existing child job and package post-condition through the approved reconciliation procedure. No “Retry”, “Run again”, “Resume”, “Skip”, or “Force success” control is included.
- For REBOOT_REQUIRED, explain that the child is not successful until backend post-restart verification confirms it. The monitor itself does not request or initiate reboot.

## 6. Security and privacy invariants

1. Every response is scoped to the authenticated owner/session by the backend; client-side filtering is not access control.
2. Read operations never cause side effects, approval consumption, worker claims, or state transitions.
3. The frontend never manufactures bundle/item/job IDs, states, event sequences, progress percentages, outcomes, or timestamps.
4. No action control is presented for approval, dispatch, retry, cancellation, resume, rollback, or reconciliation mutation.
5. All display strings are bounded and escaped; event codes and levels are allowlisted.
6. No secrets, TOTP, tokens, raw Gemini output, raw command lines, raw installer output, or unrestricted machine inventory are returned or persisted for this monitor.
7. Storage/API errors remain visible as errors; they are never converted to an empty successful list.
8. Cross-owner and unknown identifiers are non-enumerable.
9. A stale or contradictory response cannot overwrite a newer selected-bundle snapshot.
10. A bundle is successful only when backend state and every included child independently prove SUCCEEDED.

## 7. Accessibility and localization

- Thai is the default language; provide equivalent English labels.
- State is conveyed by text and icon/structure, not color alone.
- Timeline and child list are keyboard navigable with visible focus.
- Announce meaningful state changes through restrained live regions; do not announce every poll.
- Use semantic headings, tables/lists, and time elements; provide accessible labels for opaque IDs and refresh controls.
- Mobile layout must preserve parent-child association without horizontal-only interaction.

## 8. Acceptance criteria for D UI/API integration

- [ ] Existing single-job and single-install monitor views remain unchanged in meaning.
- [ ] Bundle list is bounded, owner-scoped, and sorted deterministically.
- [ ] Parent summary and child rows display backend state without client-derived outcomes.
- [ ] Excluded children are visible but excluded from success counts.
- [ ] Dependency order and BLOCKED_BY_DEPENDENCY are clear.
- [ ] COMPLETED_WITH_FAILURES and COMPLETED_WITH_UNKNOWN are distinct; UNKNOWN takes precedence when both unknown and failure outcomes exist.
- [ ] FAILED/UNKNOWN block dependent descendants but do not hide independent continuation; REBOOT_REQUIRED pauses the bundle. The UI explains safe next steps without offering retry/resume.
- [ ] Timeline ordering, pagination, deduplication, and bounded redacted fields are validated.
- [ ] Polling is non-overlapping, bounded, selection-safe, and stale-aware.
- [ ] Read-only API tests prove zero calls to proposal, approval, reservation, worker, or mutation handlers.
- [ ] Cross-owner, unknown ID, malformed cursor, oversized limit, unknown enum, and contradictory state tests fail closed.
- [ ] Desktop/mobile accessibility and localization tests pass.
- [ ] Existing single-install and P6-612-B tests remain passing.
- [ ] Runtime API/storage changes satisfy the existing P6-601 persistence/security gates before enablement.
- [ ] Separate Product Owner authorization is recorded before runtime implementation; a phase continuation does not authorize bundle execution or live PC actions.

## 9. Explicit exclusions

No install/approval action controls, no worker orchestration, no schema migration, no new persistence, no new package source, no active cancellation, no retry, no resume, no rollback, no scheduling, no notifications, no cloud/LAN access, no raw logs, and no live PC testing.

P6-612-D is a read-only operational experience over backend-authoritative P6-612-C state. It does not make P6-612-C runtime authorization effective.
