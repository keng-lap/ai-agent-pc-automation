# P6-612-F2 — Strict Bundle Models, Immutable Digest, and Dependency DAG Specification

- **Status:** Design specification; bounded P6-612 F4–F7 runtime implementation is authorized under the scoped Product Owner review exception. Live machine-changing enablement remains separately gated.
- **Parent:** P6-612-F1 contract reconciliation branch `docs/P6-612-F1-reconcile-bundle-contracts`
- **Scope:** Define backend-owned immutable bundle/item models, canonical digest inputs, and deterministic dependency validation.
- **Non-goals:** No Pydantic/runtime code, API routes, database migration, queue, worker, approval challenge, UI action, or live PC operation.

## 1. Governing decisions

This specification implements the reconciled P6-612-A/C/D proposal and P6-612-E policy:

- One one-use TOTP approval for one exact immutable bundle revision.
- Child dispatch remains sequential and revalidates exact membership, package evidence, release authorization, and Publisher Trust before each dispatch.
- FAILED/UNKNOWN block dependent descendants but permit independent eligible branches to continue only while bundle-level authorization, policy, evidence, storage, and audit remain provably valid.
- UNKNOWN is never success and is never automatically retried.
- REBOOT_REQUIRED pauses the bundle.
- No automatic rollback, uninstall, elevation, or parallel dispatch.
- Existing single-item `software.install` models, digest, approval endpoints, and worker behavior remain unchanged.

## 2. Model boundary

All models in this document are internal backend domain objects, not browser request payloads. The browser may submit bounded user intent and backend-issued references; it cannot set authoritative identities, evidence, digests, state, dependency order, approval, reservation, job IDs, or outcomes.

Recommended Pydantic v2 base configuration for future implementation:

- `ConfigDict(strict=True, extra="forbid", frozen=True)` for immutable domain records.
- Explicit field constraints and enums; no permissive coercion.
- No arbitrary dictionaries for security-relevant fields.
- Canonicalization occurs once in the backend before hashing and before authorization.
- All timestamps are timezone-aware UTC.
- Unknown enum values, unknown fields, malformed identifiers, and inconsistent cross-field states fail closed.

## 3. Proposed internal model inventory

| Model | Authority | Purpose |
|---|---|---|
| `BundleDraftInput` | Untrusted input, validated | Bounded user intent and references to already resolved backend child plans |
| `BundleItem` | Backend only | Immutable child action identity and dependency references |
| `BundleRevision` | Backend only | Owner-bound immutable revision, included/excluded set, policy, and digest |
| `BundleApprovalBinding` | Backend only | One-use challenge/authorization binding to owner/session and bundle digest |
| `BundleChildDispatch` | Backend only | One child reservation/job/idempotency binding |
| `BundleOutcome` | Backend derived | Child outcome and parent aggregate result |
| `DependencyGraph` | Backend derived | Validated DAG and deterministic topological order |

### 3.1 BundleDraftInput

Permitted user-controlled fields are limited to:
- a bounded environment display name/purpose;
- an ordered list of backend-issued child-plan references;
- explicit include/exclude decisions;
- dependency intent expressed only as references to rows in this draft.

The backend must resolve every reference under the authenticated owner/session and reconstruct the exact child action from trusted stored plan/evidence. The request must reject unknown fields, duplicate references, cross-owner references, missing plans, and over-limit collections.

The request must not accept package IDs, installer URLs, hashes, publisher identities, evidence IDs, release authorization, architecture, scope, digest, approval state, job/reservation IDs, execution order, or outcomes as authoritative values. If the existing UI needs to submit selected package/version data, that data is only a lookup hint and must pass the existing backend discovery and plan creation flow before it can become a BundleItem.

### 3.2 BundleItem (backend-owned)

Required logical fields:

- `item_id`: opaque backend-generated ID, unique within the bundle.
- `ordinal`: stable backend-assigned integer used only as a deterministic tie-break.
- `included`: backend-validated inclusion decision.
- `child_plan_id` and `child_plan_digest`: reference and digest of the existing exact single-item plan.
- `package_source_id`, canonical `package_id`, exact `resolved_version`, `architecture`, and `scope`: copied from the validated backend plan, never trusted from the browser.
- `publisher_evidence_digest`, `release_authorization_reference`, and evidence expiry: backend-owned references/digests; never secret-bearing tokens.
- `depends_on`: unique backend item IDs within the same revision.
- `readiness`: backend-derived enum; only READY can be executable.
- `outcome`: backend-derived lifecycle/outcome; client cannot set it.

The child plan digest is the binding to all exact action fields already covered by P6-609-C. Any change to that plan or its evidence changes the bundle digest and invalidates an unconsumed bundle authorization.

### 3.3 BundleRevision (backend-owned)

Required logical fields:

- contract version, opaque bundle ID, authenticated owner reference/digest, session binding digest, monotonically increasing revision;
- bounded environment metadata;
- ordered item records including excluded rows;
- validated dependency edges and deterministic topological order;
- fixed execution policy identifier `continue-independent-v1`;
- canonical review digest and creation/expiry timestamps.

The model is immutable after review. Any security-relevant mutation creates a new revision. A dispatched child from an older revision is never rewritten; it must be reconciled using its authoritative child job record.

### 3.4 State dimensions

Do not collapse readiness, bundle approval, child dispatch, and execution outcome.

- Readiness: PROPOSED, RESOLVING, NEEDS_SELECTION, VERIFYING, READY, BLOCKED, EXCLUDED.
- Bundle approval: NOT_REQUESTED, AWAITING_BUNDLE_APPROVAL, APPROVED, EXPIRED, REVOKED, CONSUMED.
- Child dispatch: NOT_ELIGIBLE, ELIGIBLE, RESERVED, QUEUED, CLAIMED.
- Child outcome: NOT_STARTED, RUNNING, VERIFYING, SUCCEEDED, FAILED, UNKNOWN, REBOOT_REQUIRED, BLOCKED_DEPENDENCY, CANCELLED.

Only backend transitions may change authoritative state. READY is not approved; APPROVED does not mean queued; QUEUED does not mean running; process exit code is not verified success.

## 4. Canonical bundle digest

The digest is computed by the backend from a canonical payload containing:

1. contract version, bundle ID, owner/session binding digests, revision, and fixed policy identifier;
2. environment metadata that is part of the reviewed setup intent;
3. the exact included and excluded item set in stable backend order;
4. for each included child: item ID, child plan digest, package source ID, canonical package ID, exact version, architecture, scope, publisher evidence digest, release authorization reference/digest and expiry;
5. dependency edges in deterministic sorted form;
6. backend-computed topological order and the exact serial/continue/reboot execution policy.

Canonicalization requirements:

- Normalize strings to Unicode NFC at the single canonicalization boundary.
- Use UTF-8 JSON with sorted object keys, compact separators, no floating-point values, and explicit null/enum representation.
- Preserve item order by backend-assigned ordinal; sort dependency edge pairs lexicographically by canonical IDs.
- Normalize timestamps to UTC with a fixed precision and format.
- Reject duplicate JSON keys, non-finite numbers, unknown fields, invalid Unicode, and non-canonical identifiers.
- Compute SHA-256 over the canonical bytes; use constant-time comparison for digest equality.
- Never accept a client-supplied digest as proof. The browser may display a non-authorizing fingerprint only.

The canonical payload includes the child plan digest so changes to any exact single-item action field covered by P6-609-C invalidate the bundle approval without duplicating or weakening that plan's validation rules.

## 5. Dependency DAG validation

Bounds:
- Bundle path accepts 2–20 items; one-item requests remain on the existing single-item install path.
- Enforce bounds before expensive validation and again at the authoritative backend boundary.
- Bound dependency edges to at most (n(n-1)); reject duplicate references and oversized input.

Validation algorithm:
1. Verify all item IDs are unique and all references resolve within this same bundle revision.
2. Reject self-edges, duplicate edges, missing references, references to excluded items, and cross-owner/cross-bundle references.
3. Reject duplicate canonical package identity + resolved-version tuples unless a separately reviewed product rule explicitly allows them.
4. Build adjacency and in-degree structures from backend-validated dependency edges only.
5. Run deterministic Kahn topological sorting. At each step choose the ready node with the lowest backend-assigned ordinal, then opaque ID as a stable tie-break.
6. If fewer than all included nodes are emitted, reject the bundle as cyclic.
7. Persist/return only the backend-computed order; never accept provider/browser order as authoritative.
8. Before dispatching an item, require every dependency's independently verified outcome to be SUCCEEDED.

Outcome propagation:
- FAILED, UNKNOWN, BLOCKED, or CANCELLED dependency => descendant is BLOCKED_DEPENDENCY and receives zero worker dispatch calls.
- Independent eligible nodes remain eligible and may continue sequentially.
- REBOOT_REQUIRED pauses the whole bundle pending post-reboot verification.
- Bundle-level authorization, storage, audit, policy, or evidence uncertainty blocks all not-yet-started children.

## 6. Parent aggregate derivation

The backend derives the parent state from authoritative child records:

- SUCCEEDED: every included executable child is independently verified SUCCEEDED.
- COMPLETED_WITH_FAILURES: eligible independent work is complete; at least one FAILED or BLOCKED_DEPENDENCY exists and no UNKNOWN remains.
- COMPLETED_WITH_UNKNOWN: eligible independent work is complete and at least one UNKNOWN remains; takes precedence over COMPLETED_WITH_FAILURES.
- FAILED: no included executable child succeeded and every attempted child failed definitively, with no UNKNOWN.
- BLOCKED: bundle-level precondition or durable-state uncertainty prevents safe continuation.
- PAUSED_REBOOT: a child requires reboot and post-reboot verification.

The frontend must never derive, override, or repair the parent aggregate.

## 7. Required deterministic test matrix for F2 implementation

Positive:
- Valid two-node and multi-branch DAGs produce deterministic topological order.
- Stable order is independent of dictionary insertion order and model-provided order.
- Canonical serialization and digest are stable for equivalent normalized input.
- A change to any bound field, child plan digest, evidence digest, dependency edge, owner/session binding, revision, or policy changes the digest.

Negative/boundary:
- 0, 1, 2, 20, and 21 item boundary behavior; one-item path stays on single install.
- Unknown/extra fields, type coercion, oversized strings/lists, duplicate IDs, duplicate package/version, malformed IDs, non-UTC/naive timestamps, and invalid enums reject.
- Missing, self, duplicate, excluded, cross-bundle, cross-owner, and cyclic dependencies reject.
- Forged client item IDs, plan IDs, evidence IDs, digest, publisher/release claims, execution order, or outcomes cannot create trusted BundleItem fields.
- A dependency that is FAILED/UNKNOWN/BLOCKED/CANCELLED is blocked and a spy proves zero worker calls for its descendants.
- Independent branches remain eligible after a different branch fails or becomes UNKNOWN.
- REBOOT_REQUIRED pauses all dispatch.
- Digest comparison, replay, stale revision, and mutation cases fail closed.

Regression:
- Existing single-item plan canonicalization, digest, TOTP, reservation, worker, and verification tests remain unchanged and pass.
- No new endpoint or persistent schema is introduced by the F2 model-only implementation.

All tests use synthetic records and pure functions. No network, package manager, installer, or live PC access is permitted.

## 8. Gates before runtime implementation

This document is a design artifact only. Before implementing F2 runtime models/validators or proceeding to persistence and dispatch:

1. P6-612-E policy PR #185 and F1 contract reconciliation must be merged in order.
2. The scoped Product Owner exception in `docs/PHASE-6.md` and the decision record waives the independent A4 and P6-601 storage-review tasks for P6-612 F4–F7 only. The residual is accepted, not independently verified; all storage integrity, ACL, atomicity, retention, and recovery engineering controls/tests remain required.
3. Bounded F4–F7 implementation is authorized by the Product Owner's recorded decision. This does not authorize a live PC change.
4. Real execution remains disabled pending separate capability/release enablement approval.

No runtime code, schema, API, approval endpoint, worker, or live install is authorized by this document.
