# Threat Model — AWF-C12-D Workflow Diagnostics

## Scope and assets

Assets: local Workflow Run diagnostic metadata, owner identity, run/node identifiers, expiry timestamps, existing protected Workflow SQLite database.

Actors: authenticated local user, backend runtime worker, untrusted workflow definition/configuration, local process with access to the application data directory.

Trust boundaries: authenticated API to owner-scoped store; runtime worker to typed diagnostic factory to protected SQLite; monitor DTO to Angular text rendering.

## Data flow

1. The runtime observes a fixed failure branch (plan validation, node execution rejection, timeout, worker interruption/failure).
2. Backend code selects a compile-time failure code, stage and remediation code.
3. A strict immutable model validates identifiers and UTC timestamps and derives expiry as exactly seven days.
4. The store binds the record to the existing (owner_id, workflow_run_id) row and commits transactionally.
5. The authenticated read-only monitor loads only the caller owner-scoped run and returns a typed allowlisted DTO.
6. The UI maps codes to fixed localized labels and renders them as text.

No free text or arbitrary payload crosses the diagnostic persistence boundary.

## Abuse cases and mitigations

- Secret-bearing exception: no exception argument is accepted by the diagnostic factory/store; fixed codes only.
- Cross-owner enumeration: owner identity is server-derived; all SQL predicates include owner ID; 404 is indistinguishable.
- Tampered database row: strict model and identity checks reject invalid values; API returns 503.
- Retention bypass: expiry is computed by backend clock and validated as exactly seven days; expired rows are deleted before exposure.
- Resource exhaustion: at most one small row per bounded Workflow Run; run quota is already bounded; code and node ID lengths are fixed.
- Replay/state confusion: diagnostics do not participate in lifecycle transitions and expose no mutation endpoint.
- Stored XSS: no user-controlled strings; frontend interpolation only.
- Crash/partial commit: SQLite transaction and secure-storage lease; if persistence cannot be verified, surface unavailable and preserve existing UNKNOWN reconciliation semantics.
- Clock rollback: expiry comparison uses UTC wall-clock from the injected clock. A backwards clock may delay physical deletion, but the same expiry predicate prevents premature deletion; product-level clock rollback hardening is not part of this card.

## Security invariants

1. No raw log, exception, stack trace, prompt, node payload, secret, command line, URL or local path is persisted.
2. Owner and run identity are immutable and cannot be supplied by the client.
3. Diagnostic methods cannot change Workflow Run or Node Run state.
4. Expired data is not returned and is deleted on store access.
5. Unknown/malformed diagnostic data fails closed.
6. No external provider, network destination, or data export is introduced.

## Verification

Tests must cover strict model validation, schema migration, idempotent/conflicting writes, owner scoping, expiry boundary and cleanup, malformed stored rows, runtime failure mapping, and C12-B/C12-C regressions.

This document is implementer-authored threat modelling only. It is not an independent security review.
