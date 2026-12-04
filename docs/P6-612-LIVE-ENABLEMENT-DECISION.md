# P6-612 — Live Bundle Enablement Decision

**Decision date:** 2026-12-04  
**Decision owner:** Product Owner  
**Scope:** P6-612 Bundle Install (F4–F7) only.

The Product Owner explicitly authorizes live bundle installation as the normal application behavior. When complete Google owner authentication and TOTP configuration are present, the application enables the P6-612 bundle coordinator automatically. Users must not need to edit `.env`, set `BUNDLE_INSTALL_ENABLED`, or perform a separate manual enablement step.

The legacy `BUNDLE_INSTALL_ENABLED` environment variable is ignored so an old `false` entry cannot silently leave the application in a non-executing state. Bundle execution remains unavailable when owner authentication is not configured or the coordinator cannot start; the API must fail closed with a clear error.

This authorization does not weaken or remove any execution controls:

- One-use TOTP approval remains bound to the immutable exact bundle digest, owner, and session.
- The backend revalidates each child plan and release/publisher evidence immediately before dispatch.
- The coordinator executes sequentially and continues only with dependency-safe items.
- FAILED and UNKNOWN items are not retried; dependent items are blocked; no automatic rollback.
- Backend and workers remain non-elevated. No UAC helper, administrator launch, arbitrary command, or PowerShell authorization flow is introduced.
- Reboot-required work pauses for explicit later verification.
- A4 Independent Security Review remains unperformed and must not be described as passed. This decision does not certify the capability as independently reviewed.

The authorization applies only to the P6-612 bundle workflow and does not enable unrelated machine-changing capabilities.
