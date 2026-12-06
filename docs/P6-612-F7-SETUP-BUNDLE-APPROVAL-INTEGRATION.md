# P6-612-F7 — Setup List to Bundle Approval Integration

## Scope

F7 connects the existing Setup List review surface to the F4 bundle-wide approval API and the F5 coordinator, then attaches the F6 read-only monitor after successful confirmation. It does not create a second installation engine.

## User workflow

1. The user discovers a WinGet candidate and explicitly selects version, architecture, and scope for each program.
2. Every included program must reach the backend-resolved `RESOLVED` state. Excluded items are not included.
3. The user may explicitly mark dependencies between included programs. Items have no implicit dependencies by default. The UI rejects cycles and the backend remains authoritative for DAG validation.
4. The user reviews the complete list. The UI creates one exact install proposal per included program, sequentially, then submits the resulting plan IDs and dependency edges to `POST /api/software/install/bundles/approval`.
5. The backend creates one immutable bundle digest and one TOTP challenge for the entire bundle. The UI freezes the list while the challenge is pending and displays the digest prefix and item count.
6. The F6 monitor is attached as soon as the immutable challenge exists, so an uncertain confirmation can be reconciled by reading the same bundle ID. The user enters one TOTP. The UI confirms through `POST /api/software/install/bundles/{bundle_id}/confirm` and verifies the returned bundle ID, digest, state, and item count.
7. The F5 coordinator dispatches eligible children sequentially. The F6 monitor continues reading owner-scoped status and append-only events.

## Failure handling

- Child proposal creation is isolated per item: a failed or mismatched proposal marks only that item BLOCKED, and proposal creation continues for the remaining items.
- Before creating the bundle challenge, the UI excludes any successful proposal whose dependency chain contains a failed/missing proposal, and best-effort revokes only those dependent proposals. Independent successful proposals remain eligible.
- A bundle may contain one or more eligible children after partial proposal failure. The original setup review still starts with at least two selected items; the one-item minimum applies only to the surviving, backend-validated subset. One TOTP still approves the exact surviving bundle.
- If no eligible proposal remains, no challenge is requested; all created proposals are best-effort revoked, the list is unlocked for correction, and no install is dispatched.
- The UI validates the bundle digest, item count, and uniqueness/shape of backend-generated item IDs in the topological order. The backend remains authoritative for mapping those item IDs to child plans and validating the dependency graph. A malformed challenge response fails closed before TOTP.
- If TOTP confirmation fails or the result is uncertain, the UI does not create another bundle or dispatch a child. The same read-only monitor remains visible to reconcile whether the backend accepted the one-use approval.
- After approval, the monitor is read-only. FAILED and UNKNOWN outcomes do not trigger retry or rollback; F5 continues unrelated items and blocks dependents whose prerequisites did not succeed.
- Reboot-required remains paused pending a separately implemented post-reboot verification transition. F7 adds no resume or override.
- The bundle contents are frozen from challenge creation through approval. The UI does not permit edits that could make the displayed list differ from the digest-bound bundle.

## Security and compatibility

- One bundle = one approval = one TOTP; no per-program TOTP prompts.
- The browser sends only plan IDs and dependency edges. It never sends installer URLs, publisher evidence, hashes, executable paths, or approval bindings.
- Backend re-resolves exact child plans/evidence and computes the canonical digest.
- Existing single-program install and uninstall flows are unchanged.
- Backend/worker remain non-elevated; no UAC helper or new process launcher is added.
- The persisted in-app live-execution switch is OFF by default. Bundle approval is unavailable while it is OFF; turning it ON/OFF is immediate for the authenticated owner and does not require a separate TOTP step-up. Each immutable bundle still requires its own single TOTP approval. F7 itself does not turn the switch ON.
- No auto-retry, auto-rollback, force-success, cancellation, or parallel install is added.
- The separate A4 Independent Security Review is not performed or claimed as passed, consistent with the Product Owner's stated exclusion.

## F7 threat-model delta — approval error and expiry recovery

### Assets and trust boundary
- The immutable bundle ID/digest, owner-scoped approval status, pending child proposal IDs, and browser lock state must remain consistent.
- Browser state is untrusted presentation state. Only the authenticated backend status endpoint can establish whether a challenge is terminally expired.

### Threats and controls
| Threat | Required control |
|---|---|
| Proposal/challenge creation fails while no challenge panel exists, hiding the error | Render approval errors independently of challenge-panel visibility |
| UI unlocks on a local timer or any rejected TOTP response while backend approval may still be pending/committed | Keep the list locked after confirmation errors until a backend status read is conclusive |
| A stale or substituted status response unlocks a different bundle | Require exact bundle ID, digest, and item-count match before considering expiry |
| Status read fails or reports any state other than EXPIRED | Fail closed; retain the same challenge and keep the list locked |
| Expired child proposals remain pending | Best-effort revoke only the exact child proposal IDs retained for this challenge; never dispatch or retry |
| Expiry recovery silently reuses an old review snapshot | Clear the challenge and invalidate the reviewed revision; require the user to review again |

### Verification
- Proposal failure is visible without a challenge panel.
- A matching backend EXPIRED status unlocks the list and invalidates the previous review.
- AWAITING_APPROVAL, mismatched status, or status-read failure leaves the list locked.
- No status-reconciliation path invokes install dispatch, retries, or rollback.

The separate A4 Independent Security Review remains NOT PERFORMED under the scoped Product Owner exception. This delta documents implementation controls and does not claim independent certification.

## Validation

Frontend synthetic tests cover:
- one bundle challenge for multiple resolved programs;
- one TOTP confirmation for the complete bundle;
- explicit dependency mapping into backend plan IDs;
- cycle rejection before approval;
- partial child-proposal failure preserves independent successful proposals for one bundle challenge;
- failed dependencies exclude and revoke only their dependent proposals;
- a single surviving eligible item still receives the normal immutable bundle challenge and one TOTP;
- zero eligible items create no challenge and revoke all created proposals.

Existing F4/F5/F6 backend and monitor tests remain responsible for digest integrity, one-use approval, serial dispatch, dependency gating, continuation after FAILED/UNKNOWN, event ownership/pagination, and aggregate-state derivation.

No live WinGet installation, UAC prompt, process launch, or PC mutation is part of F7 validation. Required CI must pass on the exact F7 head before the phase is considered complete.
