# Phase 6 — Real PC Automation

## Status and authority

**Phase 6 planning AUTHORIZED by the Product Owner on 2026-11-09.**

This phase-level authorization originally covered planning only. On 2026-11-21, the Product Owner separately authorized bounded implementation of one real local capability: `software.install` through WinGet, with exact Package ID/version binding, pinned WinGet manifest SHA-256 and valid Authenticode integrity verification (without Publisher Verification), exact-action TOTP, a durable queue, a contained Windows worker, and post-install verification (P6-609-C / PR #170).

This is **not** blanket authorization for other machine-changing capabilities, and it does not authorize a live package installation on the user's Windows machine. PR #171 was merged on 2026-11-23 and PR #170 on 2026-11-29. Those merges deliver the bounded implementation; they do not waive the package-specific release authorization, exact manifest/hash and Authenticode integrity gates, or target-Windows acceptance gates required before a live install.

For this capability, the Product Owner explicitly decided that no separate Independent A4 Security Review task is to be introduced. The accepted F-516-01 residual remains disclosed and is not represented as an A4 pass. The bounded P6-609-C implementation must still satisfy:
1. Exact tool ID, package ID/version, architecture, user scope, and explicit exclusions.
2. Backend-enforced exact-action TOTP, fail-closed behavior, replay/expiry protection, and durable queue reservation.
3. No Publisher Verification: do not call publisher release APIs or compare Manifest Publisher with Authenticode signer identity. Require exact WinGet manifest SHA-256 and a valid Authenticode signature/certificate chain; record the certificate fingerprint without treating it as Publisher identity proof.
4. CI evidence and target-Windows acceptance, including exact post-install verification and safe handling of ambiguous outcomes.
5. Separate explicit Product Owner approval before any live package installation; merging the implementation PRs is not live-execution authorization.

All other capabilities remain separately gated and must not inherit this authorization.

## Objective

Introduce real Windows automation only through narrowly scoped, backend-owned capabilities. Preserve the product's local-first architecture and ensure that model output, frontend state, or a local API token cannot independently authorize machine changes.

## Binding constraints

- Windows 11 local machine only; preserve loopback-only binding and existing Host/Origin/local-token/request-size protections.
- No LAN exposure, public tunnel, cloud-hosted control plane, mobile remote PC control, or remote machine selection.
- All operations pass through a fixed backend-owned tool catalog, strict typed schemas, policy decision, exact-action approval, and a fixed handler map.
- Never execute raw Gemini/model output, arbitrary shell, PowerShell, CMD, scripts, dynamic imports, command strings, or model-supplied handler names.
- No general-purpose terminal, arbitrary command runner, unrestricted filesystem browser/editor, process manager, registry editor, or unrestricted administrator capability.
- Unknown tools, malformed/extra parameters, policy uncertainty, missing authentication, missing user presence, stale/mismatched/replayed approval, handler drift, and audit/policy failure must fail closed.
- `software.install` uses the bounded real WinGet path implemented by merged P6-609-C PRs #170 and #171. The legacy generic Dry Run approval path is blocked for `software.install`; live execution remains gated by exact package release authorization, WinGet manifest integrity, valid Authenticode signature, and target-Windows acceptance. `software.remove` and all other machine-changing tools remain preview-only.
- No new provider, provider tool/function calling, external data flow, credential type, or network destination without a separate approved decision.
- Do not persist chat messages, chat history, Gemini prompts/responses, or unrestricted task transcripts. The Product Owner has explicitly approved persistence of minimal operational Job Definitions, Job Runs, lifecycle state, and bounded redacted logs for the Background Job System, subject to `docs/P6-601-BACKGROUND-JOB-ARCHITECTURE.md`, A4 review, local ACL/integrity, and retention controls. This is not permission for general task-history or conversation persistence.
- Do not inspect or mutate the user's live PC during planning or tests. Use synthetic fixtures, isolated temporary test directories, mocks, and spy handlers.
- The accepted F-516-01 Phase 5 closeout residual remains a disclosed verification gap; do not call it an A4 pass. The Product Owner explicitly excluded a separate A4 review task from P6-609-C. The merged install path must continue to enforce exact-action TOTP binding, replay/expiry protection, durable reservation, and fail-closed behavior. Package-specific target-Windows acceptance remains a separate release gate. Any future capability requires its own explicit review decision.
- P5-515 Q30 and Q35 remain Partial; do not claim physical-device/screen-reader coverage or runtime sandboxing.
- Branch convention: `<type>/<task-id>-<short-name>`. Thai is the default UI language.

## Capability onboarding model

Every proposed capability must have a separate record containing:

| Field | Required content |
|---|---|
| Stable tool ID | Fixed backend-owned identifier; never a command string |
| Purpose / scope | One narrow outcome and explicit exclusions |
| Inputs | Strict typed schema, bounds, canonicalization, and target binding |
| Risk / permission | Backend-derived R0–R3 and P0–P3 mapping; no client override |
| Preconditions | Exact checks and fail-closed behavior |
| Approval | Human-presence method bound to exact immutable action and parameters |
| Handler | Fixed implementation; no dynamic dispatch or arbitrary command execution |
| Side effects | Explicit files, processes, network destinations, privilege requirements, and rollback limits |
| Privacy / audit | Allowlisted event fields, no secrets/prompts/raw machine inventory, approved retention only |
| Verification | Unit/API/integration tests, negative tests, spy/fake proof, A4 review, CI, local evidence |
| Enablement | Explicit Product Owner authorization and a separate release/enable gate |

No capability may inherit approval from another tool, a prior phase, a successful Dry Run, or a general example in project documents.

## Phase 6 workstreams

| Lane | Responsibility | Boundary |
|---|---|---|
| A1 — Coordinator / Product Analyst | Capability requirements, task breakdown, decision traceability | Cannot approve for the Product Owner |
| A2 — Backend Engineer | Backend-owned policy, authorization, schemas, fixed dispatch, handler isolation | No unrestricted command execution |
| A3 — Frontend / UX Engineer | Thai-first action summary, exact target/parameter review, explicit approval and result states | UI is not the authorization authority |
| A4 — QA / Security Reviewer | Threat model, abuse cases, negative tests, independent review, evidence | Cannot approve or merge its own work |

## Entry conditions and accepted residuals

- Phase 5 closeout is recorded in `docs/P5-519-PHASE-5-CLOSEOUT-REPORT.md`.
- The Product Owner accepted the unperformed targeted A4 review of F-516-01 as a residual for Phase 5 closeout only. Before real execution, A4 must independently review the merged Google OIDC + Windows DPAPI/TOTP implementation, the exact-action step-up binding, bypass resistance, expiry/replay handling, and fail-closed behavior.
- The prior F-516-02 and F-516-03 findings are recorded as resolved by PRs #109 and #108 respectively; Phase 6 review must verify the current merged source rather than rely only on status labels.
- P5-515 residual Q30/Q35 remain visible and are not silently reclassified.

## Initial task — P6-601: Phase 6 capability and execution architecture baseline

**Historical status as of 2026-11-09: Planning authorized; documentation/review only.**

The P6-601 initial-task statements below describe the original Phase 6 planning baseline. They are superseded only for the bounded `software.install` implementation scope by the Product Owner's P6-609-C authorization dated 2026-11-21. They remain applicable to every other capability.

Deliverables:
1. Read-only source map of current tool catalog, policy decision point, approval API, authenticator step-up, handler registry, audit events, and task result flow. See `docs/P6-601-SOURCE-MAP.md` for the initial source map and A4 review gaps.
2. Threat model for the transition from Dry Run to real side effects, including browser same-origin/script risks, local process risks, parameter substitution, replay, TOCTOU, partial failure, rollback, privilege boundaries, and compromised model/provider output.
3. Capability onboarding template and explicit gate checklist.
4. Dependency plan separating shared authorization hardening from per-capability implementation.
5. Independent A4 review of the Phase 6 architecture baseline and explicit list of unresolved Product Owner decisions. Review packet: `docs/P6-601-A4-REVIEW-PACKET.md` (prepared by A1; A4 review remains pending).

Exclusions:
- No runtime source changes.
- No real Windows inspection, file/process/registry/network inspection, or machine-changing actions.
- No installer, shell, PowerShell, CMD, script runner, or arbitrary command execution.
- No enabling of existing install/remove tools.
- No new provider/tool-calling/external data flow. Persistence is limited to the explicitly approved operational Job data described in `docs/P6-601-BACKGROUND-JOB-ARCHITECTURE.md`; no chat or prompt history.

Acceptance criteria:
- All Phase 5 constraints and accepted residuals are represented accurately.
- F-516-01 is a hard precondition for real side-effect enablement, not silently treated as waived.
- Every capability has an independent approval boundary and exact-action contract.
- The architecture rejects arbitrary commands and dynamic handlers by construction.
- Test strategy proves denied/unapproved paths cannot reach side-effect handlers.
- Loopback, authentication, privacy, and data-retention decisions remain unchanged.
- A4 review and Product Owner decisions are recorded before any runtime implementation task is proposed.

## Proposed first capability

The initial capability is **not selected or authorized** by this phase-start decision. Software installation is a possible candidate because `software.install` already has a Dry Run contract, but it is high-risk and must not be assumed approved. A1 should compare candidate capabilities by boundedness, privilege, reversibility, target validation, and verification cost, then present one recommendation with evidence for Product Owner approval.

## Definition of done

- P6-601 architecture and threat model are reviewed by A4.
- Capability onboarding and test gates are documented.
- Residual security prerequisites and open decisions are explicit.
- Product Owner approves each bounded runtime task and each individual capability separately.
- No real PC-changing capability is enabled without its own completed review, tests, CI evidence, and explicit enablement approval.

## Current status / handoff

Phase 6 planning is active. P6-601 is the first bounded task. The read-only source map and Trusted Software Discovery baseline are prepared. The independent A4 review remains pending; see `docs/P6-601-A4-REVIEW-PACKET.md`. No live Windows operation is permitted.


## Trusted Software Discovery — planning requirement

Software installation must begin with source discovery and trust assessment, not direct execution of a package-manager command. This is planning only; it does not authorize an installer, package-manager invocation, download, or machine change. The detailed checklist and example are in `docs/P6-601-TRUSTED-SOFTWARE-DISCOVERY.md`.

### Source strategy

| Priority / use | Source | Policy |
|---|---|---|
| Primary Windows package source | WinGet (winget source) | Search first for Windows desktop applications. A catalog hit is a candidate, not proof of safety or publisher endorsement. |
| Product information (optional) | Official product website or documentation | May be consulted for descriptive context only. It is not used for Publisher Verification, release corroboration, or install eligibility. |
| Secondary Windows source | Chocolatey Community Repository | Consider only when no suitable verified WinGet package exists or the publisher explicitly recommends it. Inspect package scripts and download origin; moderation is a signal, not a guarantee. |
| Developer package source | npm Registry | Use for Node.js libraries and developer tools where appropriate. Verify exact package/scope, repository and publisher links, provenance/integrity, maintainers, dependency tree, and lifecycle scripts. Not a general desktop-app source. |
| Other vendor channel | Microsoft Store or publisher-operated repository | Consider when the publisher identifies it as an official channel and its package identity can be verified. |

### Required discovery and verification workflow

1. Resolve exact product, edition, platform, architecture, and requested version. Publisher text from the manifest is informational metadata only.
2. Do not query publisher/developer release APIs or require an official publisher download page. Use the pinned WinGet catalog and exact manifest as the installer source of truth.
3. Search WinGet first for Windows applications. Record exact PackageIdentifier, source, manifest version, package URL, installer URL, installer type, architecture, scope, version, and SHA-256.
4. Do not compare the manifest Publisher field with a vendor website or signer identity. Enforce the existing HTTPS installer-host and redirect allowlist independently of Publisher metadata.
5. Require the downloaded installer SHA-256 to match the exact WinGet manifest and require a valid Authenticode signature/certificate chain. Do not compare signer subject/organization with the manifest Publisher. A valid signature proves file integrity and signature validity, not that software is harmless.
6. Use the selected version in the pinned WinGet manifest. Do not corroborate it against publisher release APIs or silently substitute another package/version.
7. If WinGet has no suitable package, report NOT FOUND. Do not introduce another package source or Publisher Verification path without a separate approved decision.
8. Use npm only for an explicitly requested Node.js package/tool. Check exact package name/scope, metadata, repository/homepage ownership, release provenance or attestations when available, integrity digest, maintainer history, dependency risks, and lifecycle scripts (preinstall/install/postinstall). Lifecycle scripts are executable code and must be disclosed and assessed.
9. Produce a source-evidence report with links, checked-at time, exact Package ID/version/architecture/scope, manifest source, installer origin, SHA-256 and Authenticode findings. Publisher text is informational only; do not report a publisher match. Mark unknown fields unknown.
10. If package identity, download origin, SHA-256, Authenticode validity, or version cannot be reconciled, mark the candidate BLOCKED. Do not fall back to an arbitrary URL or run a command to test it.

### Trust decision outcomes

- **VERIFIED CANDIDATE** — identity, origin, version, integrity, and signature checks are supported; may be presented for separate install approval.
- **CONDITIONAL** — a bounded evidence gap remains; disclose it and request a Product Owner decision before any install proposal.
- **BLOCKED** — material package/source mismatch, suspicious origin, failed SHA-256 or Authenticode validation, or insufficient integrity evidence; no installation proposal. An unknown or mismatched Publisher value alone is not a blocking condition.
- **NOT FOUND** — no suitable package in approved sources; report honestly rather than inventing a package ID.

### Example: DBeaver Community

For "install DBeaver", begin at the official DBeaver download/documentation site to distinguish Community from Enterprise and identify the current stable release. Then search WinGet for the exact package ID and inspect the current manifest. The known identifier DBeaver.DBeaver.Community is an example candidate only; revalidate its live manifest and current official release at request time. If the WinGet manifest or installer fails package identity, HTTPS origin, SHA-256, or Authenticode integrity checks, block the proposal. Do not perform Publisher Verification. Do not infer that a package is current merely because it exists in the catalog.

### Later implementation boundary

A future software-install capability must use a fixed backend-owned package-source adapter and typed fields (source enum, exact package ID, exact version, architecture, and approved scope), never free-form command text or model-supplied executable/handler. The discovery report and immutable install proposal must be bound to the exact approval digest. A change to package ID, version, source, installer URL/hash, architecture, scope, or privilege requirement invalidates prior approval and requires new review. Package-manager execution remains disabled until a separate bounded runtime task, F-516-01 A4 prerequisite, independent A4 review, negative tests, CI, and explicit Product Owner enablement approval are complete.



## Background Job System — approved planning direction

The Product Owner approved planning for a reusable backend-owned Background Job System for long-running operations. The initiating HTTP request must return a Job ID promptly; a fixed worker performs the approved task, and the user checks status later. Software installation is the first motivating use case, not the only supported job category.

The architecture, Jenkins-inspired declarative Job Definitions and scheduler, lifecycle, BAT/process-launch boundary, idempotency, operational persistence, restart recovery, retention controls, and test requirements are specified in `docs/P6-601-BACKGROUND-JOB-ARCHITECTURE.md`.

This is documentation-only approval. It does not authorize a BAT launcher, worker implementation, package-manager invocation, installer execution, arbitrary scripts/pipelines, standing approval for recurring side effects, or any real PC-changing action. Operational Job Definitions and Job Run records may be persisted within the narrow scope above; chat/prompt history remains prohibited. A4 must independently review this architecture and its storage/scheduler controls before runtime work is proposed.

## P6-612 Bundle Install — Product Owner review exception

**Decision date:** 2026-12-03  
**Decision owner:** Product Owner  
**Scope:** P6-612 multi-application Bundle Install only, including its bundle approval, persistence/recovery, sequential coordinator, status API, and UI integration (F4–F7).

The Product Owner explicitly declines a separate Independent Security Review / A4 review for this capability. This is a recorded, scope-limited risk acceptance and **not** an A4 review, security certification, or statement that the residual risk has been independently verified. The implementation team must not self-certify an independent review or report one as passed.

For P6-612 only, this decision waives the independent A4 review prerequisites otherwise stated in this document and in the P6-601 background-job storage review gate, so bounded F4–F7 engineering and synthetic verification may proceed without commissioning that review. All other requirements remain in force, including:

- backend-owned authorization and execution; one-use, owner/session-bound TOTP bound to the immutable bundle digest and exact revision;
- fail-closed validation, replay/expiry protection, durable atomic approval reservation, and child-level revalidation immediately before dispatch;
- strict typed models, canonical digest, dependency DAG validation, deterministic sequential execution, and independent continuation only for dependency-safe items;
- `FAILED` and `UNKNOWN` outcomes are not retried; dependent items are marked `BLOCKED_DEPENDENCY`; no automatic rollback;
- reboot-required work pauses until explicit post-reboot verification; aggregate state is backend-derived;
- least-privilege local storage ACL/integrity, bounded retention and redacted diagnostics; no chat/prompt history;
- negative tests, fault-injection/recovery tests, CI verification, existing install trust/release gates, and explicit Product Owner approval before any real machine-changing enablement.

This exception does **not** authorize live installation during development, bypass exact manifest, SHA-256, or Authenticode integrity checks, weaken the existing single-package install path, or permit merging a PR without separate explicit Product Owner approval. Synthetic tests and mocked handlers only are permitted until the implementation is reviewed by the Product Owner and separately enabled.

The exception is specific to P6-612 and does not waive independent review for any other capability or future material expansion of this scope.

## P6-612 Live Execution Enablement — separate Product Owner approval

**Decision date:** 2026-12-04  
**Decision owner:** Product Owner

The Product Owner separately authorizes real P6-612 bundle installation when the authenticated owner explicitly turns ON the in-app live-execution switch. This is the separate capability enablement approval required above; it does not derive from or expand the A4 review exception.

The switch is OFF by default and persisted per owner. The authenticated owner can turn it ON or OFF immediately without a separate TOTP prompt; this only enables or pauses dispatch and does not approve any Bundle. Each immutable bundle continues to require its own separate one-use TOTP approval and all existing exact-manifest, SHA-256, and Authenticode integrity checks. Turning OFF prevents new bundle dispatch and queued bundle-job claims; an already-claimed child is not force-cancelled. No environment-variable or PowerShell authorization step is used.

This approval is limited to P6-612 Bundle Install. It does not enable other capabilities, bypass trust checks, grant elevation, or waive any existing execution safety control. See `docs/P6-612-LIVE-ENABLEMENT-DECISION.md`.

