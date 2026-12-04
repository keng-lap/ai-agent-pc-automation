# P6-612-A — Multi-Program Setup Bundle Contract

- **Status:** Reconciled design contract proposal; runtime capability and execution remain separately gated
- **Base:** main at 778f72cdd601d64edcabdc9df664eadf57a5b3fb
- **Branch:** docs/P6-612-A-multi-program-setup-contract
- **Scope:** Define the backend-owned contract and invariants for proposing, reviewing, and tracking a multi-program setup bundle
- **Related decisions:** AGENTS.md; docs/PHASE-6.md; docs/P6-609-E-UNIVERSAL-CONVERSATION-CONTRACT.md; docs/P6-602-JOB-STATUS-API-CONTRACT.md; docs/SECURE-DEVELOPMENT-STANDARD.md

## 1. Purpose

Allow a user to request a development environment in natural language (for example, "prepare this PC for Java development") and review a bounded list of proposed software packages as one coherent setup plan.

The bundle is an orchestration and presentation concept. It must reuse the existing trusted discovery, per-package evidence, approval, worker, job, and verification boundaries. It must not create a parallel installer or grant a bundle-level bypass around existing capability gates.

## 2. Explicit scope and non-goals

### In scope for this contract

- A stable identity for one proposed setup bundle.
- A bounded ordered collection of package items.
- Per-item package discovery, source resolution, version selection, trust evidence, and readiness.
- Explicit dependency references between items, validated by the backend.
- A review snapshot that binds the exact selected package identity, version, architecture, scope, source, and evidence.
- Parent/child lifecycle reporting for future authorized execution.
- Partial outcomes and safe reconciliation semantics.

### Not authorized / out of scope

- No runtime API, Pydantic model, database, queue, worker, frontend, or installer changes in P6-612-A.
- No real install, uninstall, environment inspection, shell, PowerShell, script, arbitrary executable, or model-selected handler.
- No new package source, provider, credential, network destination, persistence, or external data flow.
- No automatic elevation, automatic rollback, or automatic retry of an item with an ambiguous outcome.
- No implication that software.install_multiple, environment.prepare, or environment.inspect is executable merely because the conversation schema accepts the intent.
- No inheritance of the P6-609-C WinGet authorization by a bundle or any other package/source/capability.

## 3. Relationship to the existing conversation contract

The current UniversalConversationResponse schema (version 1.0) already accepts:
- software.install_multiple with 2–20 package proposals;
- environment.prepare with environment metadata and a bounded package list.

Those fields are untrusted provider suggestions. They are not a Bundle Plan, trusted package identity, install instruction, or approval request.

Gemini may suggest only:
- human-readable package name;
- requested version (including a human-readable "latest" request);
- purpose;
- human-readable source/method hints;
- environment name, purpose, development type, and framework version.

Gemini MUST NOT supply or control:
- trusted package/catalog IDs;
- source authority, installer URL, hash, certificate, publisher identity, or artifact path;
- dependency edges or execution order as authoritative facts;
- tool IDs, handler names, commands, permissions, risk, approval state, job IDs, or verification outcome.

The backend must independently resolve each package and derive trusted identity and evidence. Model-suggested ordering/dependencies may be treated as hints only and must be checked against backend-owned metadata and explicit product policy.

## 4. Proposed canonical bundle model

The following is a design-level shape, not a current API or approved executable schema.

    {
      "contract_version": "1.0",
      "bundle_id": "backend-generated-opaque-id",
      "environment": {
        "name": "Java Developer",
        "purpose": "Build and test Java applications",
        "development_type": "Java",
        "framework_version": "21 LTS"
      },
      "items": [
        {
          "item_id": "backend-generated-opaque-id",
          "display_name": "JDK",
          "package_identity": {
            "source_id": "backend-resolved-source",
            "package_id": "backend-resolved-package-id"
          },
          "requested_version": "21",
          "resolved_version": "21.x.y",
          "architecture": "x64",
          "scope": "user",
          "publisher_evidence_id": "backend-evidence-reference",
          "depends_on": [],
          "readiness": "READY",
          "approval_binding": null,
          "job_id": null,
          "outcome": "NOT_STARTED"
        }
      ],
      "review_digest": "backend-computed-digest",
      "bundle_state": "DRAFT"
    }

The example is illustrative. Fields become authoritative only when populated and validated by the backend. Opaque IDs and evidence references are server-generated. Do not persist this model until a separately approved storage design exists.

### 4.1 Bounds and validation

Proposed initial bounds for a future implementation:
- 2–20 package items per bundle, matching the current conversation package-list maximum.
- Unique backend item IDs and unique canonical package identity + resolved-version tuples unless an explicitly documented exception is approved.
- Every dependency reference must point to an item in the same bundle; reject self-dependencies, missing references, duplicate edges, and cycles.
- A valid topological order must be computed by the backend. Provider ordering is not trusted.
- Reject unknown fields, invalid enum values, oversized strings/collections, non-canonical identifiers, and inconsistent item/bundle states.
- If any item cannot be resolved or verified, keep it blocked/needs-review; do not silently substitute a different package or source.

The maximum is a design proposal, not a product-approved limit. Confirm it against request budgets, worker limits, and UX before implementation.

## 5. Item state and bundle state

### Per-item readiness (pre-execution)

- PROPOSED: model suggestion only; not discovered.
- DISCOVERING: backend discovery in progress.
- NEEDS_SELECTION: user selection is required (for example, multiple candidates or versions).
- VERIFYING: backend is checking exact manifest and trust evidence.
- READY: exact package/version/source/evidence is verified for review.
- BLOCKED: not resolvable, unsupported, or policy denied.
- EXCLUDED: user explicitly removed the item from this revision.

### Per-item execution outcome (only after a separately authorized implementation)

- NOT_STARTED, QUEUED, RUNNING, VERIFYING, SUCCEEDED, FAILED, CANCELLED, UNKNOWN, REBOOT_REQUIRED.

Readiness and execution outcome are separate dimensions; a READY item is not approved or queued.

### Bundle state

- DRAFT: being assembled; no review snapshot.
- REVIEW_REQUIRED: all included items have a reviewable state, but no approval has been consumed.
- AWAITING_BUNDLE_APPROVAL: the exact immutable bundle revision is ready for one bundle-wide approval; no child is authorized yet.
- APPROVED: one valid, unconsumed bundle authorization is bound to the exact bundle digest and owner. Child dispatch remains sequential and individually revalidated.
- IN_PROGRESS: at least one child job is active.
- SUCCEEDED: every included executable item is independently verified SUCCEEDED.
- COMPLETED_WITH_FAILURES: eligible processing is complete; at least one definitive FAILED or BLOCKED_DEPENDENCY child exists and no child remains UNKNOWN.
- COMPLETED_WITH_UNKNOWN: eligible independent processing is complete and at least one child remains UNKNOWN; this takes precedence over COMPLETED_WITH_FAILURES.
- FAILED: no included executable item succeeded and all attempted items failed definitively, with no UNKNOWN and no unresolved dependency state.
- BLOCKED: bundle-level authorization, policy, evidence, storage, or audit uncertainty prevents further safe dispatch.
- PAUSED_REBOOT: a child requires reboot and post-reboot verification before progression.

No UI or provider response may set authoritative state.

## 6. Review and approval invariants

1. The review snapshot must show each included item's exact backend-resolved package ID, source, version, architecture, scope, publisher/trust evidence summary, dependencies, and exclusions.
2. Any change to an item, version, source, scope, architecture, dependency graph, or included/excluded set invalidates the review digest and every approval bound to the prior revision.
3. Approval is one bundle-wide, one-use TOTP challenge bound to the exact immutable bundle revision, owner/session, and digest. It authorizes only the exact included READY WinGet child actions enumerated in that digest; it is not a reusable bearer token and is never exposed to the browser.
4. Before each child dispatch, the backend must revalidate bundle authorization, exact child membership/digest, and the existing P6-609-C package-specific release authorization, Publisher Trust, and install preconditions. It then atomically reserves exactly one child. Existing single-item approval semantics remain unchanged and must not be weakened.
5. No approval or execution capability may be inferred from a successful discovery, dry run, bundle preview, or prior item approval.
6. A denied, stale, mismatched, expired, replayed, or ambiguous approval fails closed and must not dispatch a child worker.
7. An item that is UNKNOWN must be reconciled against actual state before any further attempt. Never automatically retry it.

## 7. Dependency and execution invariants

- Dependencies are backend-validated references between canonical bundle items.
- Reject cycles and missing dependencies before review.
- A child item may be dispatched only after all required dependencies are independently verified SUCCEEDED.
- Process one child at a time in backend-computed deterministic topological order; never dispatch in parallel.
- FAILED, UNKNOWN, BLOCKED, or CANCELLED outcomes block only dependent descendants. Continue with later items that are independent of the failed/unknown branch while the bundle authorization, evidence, policy, storage, and audit state remain valid.
- REBOOT_REQUIRED pauses the bundle until post-reboot verification resolves the child.
- Failure of one item must not erase successful child evidence or silently mark dependent items successful.
- Dependent items become BLOCKED_DEPENDENCY when any required dependency is not independently verified SUCCEEDED.
- No automatic rollback/uninstall of successful items. Any compensating action is a separate capability and approval.

## 8. Parent/child job reporting

A future implementation may represent a bundle run as one parent operational record and each package execution as a child record.

- Parent and child IDs are backend-generated and owner-scoped.
- Child records retain the existing job state semantics and redacted event limits.
- Parent summary is derived from child records; the frontend must not synthesize progress, completion, or success.
- Parent terminal state cannot be SUCCEEDED while any included child is unverified, failed, cancelled, or unknown.
- The read-only Job Monitor remains read-only; this contract does not add start/retry/cancel controls.
- Do not add durable bundle storage until the existing Windows storage/security gates and a task-specific storage decision are satisfied.

## 9. Privacy and diagnostics

- Do not persist chat text, raw Gemini prompts/responses, or unrestricted machine inventory.
- Logs may contain only allowlisted operational identifiers, normalized states, bounded error codes, and redacted summaries under an approved retention policy.
- Never log credentials, TOTP, local tokens, installer URLs containing secrets, raw command lines, or raw provider output.
- Bundle/item IDs are correlation identifiers, not authorization tokens.
- Any new persistence or diagnostics field requires an explicit data-minimization and retention review.

## 10. Acceptance criteria for P6-612-A

1. Existing conversation contract and runtime behavior are unchanged.
2. The document clearly distinguishes provider proposal, backend-resolved bundle plan, review snapshot, approval, execution, and verification.
3. Package identity, source, exact version, trust evidence, dependencies, and state are backend-owned.
4. Bounds, duplicate handling, dependency validation, state transitions, and failure semantics are specified.
5. One bundle-wide exact-digest TOTP approval, one-use owner binding, child membership revalidation, and invalidation on any review mutation are explicit.
6. Unknown outcomes cannot be automatically retried.
7. Bundle-level reporting cannot overstate child completion.
8. No new persistence, provider, network destination, or executable capability is authorized.
9. A threat model and test plan are documented before runtime implementation.
10. Runtime implementation remains blocked pending a separately scoped P6-612-B/C task and Product Owner authorization.

## 11. Proposed follow-on work (not authorized by this document)

- P6-612-B: Setup List UI and backend review-plan assembly using existing discovery/evidence boundaries.
- P6-612-C: Bundle-wide exact-digest approval, per-child authorization revalidation/job lifecycle, continue-on-independent-outcome orchestration, and safe serial execution, subject to capability-specific review and storage/Windows gates.
- P6-612-D: Parent/child Job Monitor and diagnostics presentation.

These are planning labels only. This document does not authorize implementation, merge, or live execution.
