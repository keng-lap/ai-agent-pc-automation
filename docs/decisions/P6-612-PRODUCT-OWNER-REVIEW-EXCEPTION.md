# P6-612 Product Owner Decision — Independent Review Exception

- **Decision date:** 2026-12-03
- **Decision owner:** Product Owner
- **Capability:** P6-612 multi-application Bundle Install
- **Decision:** Decline a separate Independent Security Review / A4 review for this capability.
- **Scope:** F4 bundle-wide approval, F5 sequential orchestration, F6 status/events and monitoring, F7 UI integration, including the bundle persistence and recovery controls needed by those phases.
- **Effect:** The independent A4 prerequisites stated for this capability in `docs/PHASE-6.md` and the P6-601 storage review gate are waived only for this bounded P6-612 scope, allowing implementation and synthetic verification to proceed.
- **Risk status:** Accepted residual risk. This decision is not an A4 review, security certification, independent verification, or evidence that the waived review passed.

## Controls that remain mandatory

1. One-use TOTP approval bound to the exact immutable bundle revision/digest and owner/session.
2. Fail-closed validation, replay/expiry protection, durable atomic reservation, and child-level trust/release revalidation immediately before dispatch.
3. Strict typed bundle/child models, canonical digest, DAG validation, deterministic serial dispatch, and continuation only for dependency-independent work.
4. No retry for FAILED/UNKNOWN, no automatic rollback, and dependent children become BLOCKED_DEPENDENCY unless dependencies are independently verified SUCCEEDED.
5. Reboot-required work pauses pending explicit post-reboot verification; backend derives aggregate state.
6. Local least-privilege ACL/integrity, bounded retention, redacted diagnostics, and no chat/prompt history.
7. Negative, fault-injection, and recovery tests; CI must pass under the current AGENTS.md loop.
8. Synthetic/mocked tests only during implementation. No live PC changes or real install execution are authorized by this exception.

## Explicit boundaries

- Existing install trust, publisher, release authorization, and target-specific verification gates are not waived.
- No changes may weaken the existing single-package install path.
- No PR merge or real machine-changing enablement is authorized; each still requires separate explicit Product Owner approval.
- The exception does not apply to other capabilities or future scope expansion.
- The implementer must never self-certify or claim that an independent review was completed.
