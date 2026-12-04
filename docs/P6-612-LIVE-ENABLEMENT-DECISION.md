# P6-612 — In-App Live Bundle Execution Control

**Decision date:** 2026-12-04  
**Decision owner:** Product Owner  
**Scope:** P6-612 Bundle Install (F4–F7) only.

The Product Owner separately authorizes real P6-612 bundle installation only when the authenticated owner explicitly turns ON the in-app control. This is the separate capability enablement approval required by `docs/PHASE-6.md`; it is not implied by the A4 review exception. The setting is **OFF by default** and is persisted in the protected local bundle database, scoped to the authenticated owner. No `.env` edit or manual PowerShell authorization step is required.

The authenticated owner can change the in-app switch immediately without a separate TOTP prompt. This switch only controls whether new Bundle work may dispatch; it does not approve a Bundle. Each immutable Bundle still requires its own one-use TOTP approval bound to its exact digest, owner, and session. When the switch is ON, only bundles that have passed their existing exact bundle approval and per-child release/publisher verification may dispatch.

When the switch is turned OFF, the coordinator stops dispatching new bundle children and the install worker refuses to claim queued bundle jobs. A child already claimed by the worker is not force-cancelled; it completes under its existing bounded execution and verification contract. Turning the switch ON again resumes eligible approved work without retrying FAILED or UNKNOWN items.

The legacy `BUNDLE_INSTALL_ENABLED` environment variable is ignored. The backend remains authoritative: frontend visibility or disabled controls are not an authorization boundary. If protected settings storage, authentication, or the coordinator is unavailable, enabling fails closed. TOTP remains mandatory for each Bundle approval.

The following controls remain mandatory:

- One-use TOTP approval remains bound to the immutable exact bundle digest, owner, and session.
- The backend revalidates each child plan and release/publisher evidence immediately before dispatch.
- The coordinator executes sequentially and continues only with dependency-safe items.
- FAILED and UNKNOWN items are not retried; dependent items are blocked; no automatic rollback.
- Backend and workers remain non-elevated. No UAC helper, administrator launch, arbitrary command, or PowerShell authorization flow is introduced.
- Reboot-required work pauses for explicit later verification.
- A4 Independent Security Review remains unperformed and must not be described as passed. The scope-limited Product Owner exception in PHASE-6 remains the accepted review waiver, not an independent security certification.

The authorization applies only to the P6-612 bundle workflow and does not enable unrelated machine-changing capabilities.
