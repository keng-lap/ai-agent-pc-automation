# P6-612-F5 — Sequential Bundle Coordinator

## Status

Implementation proposal on the stacked F5 branch. It reuses the existing backend-owned WinGet install worker; it does not create a second process launcher or bypass the existing single-package trust checks.

## Dispatch contract

1. F4 consumes one owner/session-bound TOTP challenge for the immutable bundle digest.
2. The bundle store atomically persists the approved parent and all child execution rows.
3. The coordinator verifies the stored canonical digest, session binding, dependency DAG, and each child's persisted `InstallApprovalBinding`.
4. The coordinator reserves exactly one child through `SQLiteApprovalReservationStore.reserve_bundle_child`.
5. That single transaction creates the internal child approval record, reservation, queued install job, release authorization, audit rows, and child-to-reservation link.
6. The existing install worker claims and executes the queued child. The coordinator reads its authoritative job state and does not launch or retry it.
7. Only after a terminal outcome does the coordinator consider another child.

## Failure and dependency semantics

- `SUCCEEDED`: dependents may become eligible.
- `FAILED` or `UNKNOWN`: the coordinator continues with unrelated branches; dependents become `BLOCKED_DEPENDENCY`.
- `REBOOT_REQUIRED`: the bundle enters `PAUSED_REBOOT`; no further child is queued.
- The coordinator never retries a child, rolls back completed children, or dispatches a dependent whose prerequisites are not independently verified `SUCCEEDED`.
- Parent aggregate state is derived from durable child outcomes.
- Pending approvals expire automatically. No arbitrary retention period is selected for completed operational records; the store is capped at 512 bundle records per owner and fails closed at capacity until a Product Owner-approved retention policy is configured.

## Recovery and safety

- Parent digest, owner, and session-binding digest are revalidated before dispatch.
- Child binding evidence is persisted separately from the compact bundle summary and revalidated for integrity/freshness before each reservation.
- A child reservation and its existing worker queue row are committed atomically in the same protected SQLite database.
- The coordinator is single-threaded and the reservation transaction enforces one global active install queue slot across owners.
- A `REBOOT_REQUIRED` child is a durable global queue hold. Lease expiry does not rewrite it to `UNKNOWN`; while any bundle remains `PAUSED_REBOOT`, no queued install may be claimed and no additional bundle child may be reserved. The existing standalone reservation endpoint may still consume an approval and enqueue a job during this hold, but the worker cannot claim that job until the hold is cleared. F5 has no transition that clears the hold.
- **F5 does not implement post-reboot verification or resume.** A paused bundle remains paused indefinitely until a later, separately reviewed backend verification transition is implemented. There is no UI resume/force-success path and no manual database-edit workaround. This deliberately fails closed rather than allowing another install before verification.
- Temporary protected-storage read failures leave child state unchanged and abort the current coordinator poll; the next poll may reconcile it. Only confirmed missing or invalid records can become terminal/blocked outcomes.
- An ambiguous reservation result is reconciled by reading the child row; it is never blindly reinserted.
- The backend remains non-elevated. The existing worker retains its process-containment and publisher/release verification behavior.

## Execution enablement

The owner-scoped live-execution setting is persisted in the protected local bundle SQLite store and is **OFF by default**. The legacy `BUNDLE_INSTALL_ENABLED` environment variable is ignored; no `.env` or PowerShell authorization step is required.

The coordinator starts on Windows when owner authentication is configured, even while the switch is OFF, so the application can expose an available control. Before reserving a new child, the coordinator reads the persisted switch. The worker independently re-reads the persisted switch before claiming a queued bundle job. Both checks are serialized with setting changes under one process lock; storage errors fail closed.

The authenticated owner can change the switch immediately in either direction without a separate TOTP prompt. This switch only gates new dispatch; it does not approve a bundle. Each immutable bundle still requires its own one-use TOTP approval. Bundle approval and confirmation are rejected unless the persisted switch is ON and the coordinator is available.

Turning OFF prevents new child dispatch and queued bundle-job claims. A child already claimed by the worker is not force-cancelled and completes under the existing bounded execution/verification contract. Turning ON again allows eligible pending work to continue; FAILED and UNKNOWN items are not retried, dependent items remain blocked, and no rollback is performed.

The Product Owner separately authorized live P6-612 execution only behind this in-app control (see `docs/P6-612-LIVE-ENABLEMENT-DECISION.md`). The scoped A4 review exception remains a risk acceptance, not an independent review or certification.

## Synthetic tests

- Atomic child reservation creates the same queue/release-authorization records used by the existing worker.
- Dependency-gated reservation rejects a child before its dependency succeeds.
- A synthetic worker lifecycle marks a child successful before its dependent is reserved.
- Coordinator test proves a failed child blocks its dependent but does not stop an independent branch or its downstream child.
- No real WinGet process, installer, UAC prompt, or live PC mutation is invoked by these tests.
