# Threat Model — P6-612-A Multi-Program Setup Bundle Contract

- **Status:** Draft; design proposal only
- **Author:** Implementation agent
- **Reviewer:** Pending
- **Date:** 2026-12-03
- **Base commit:** 778f72cdd601d64edcabdc9df664eadf57a5b3fb
- **Scope:** Contract design for multi-program setup proposals, backend-resolved bundle plans, review snapshots, and future parent/child reporting
- **Applicable decisions:** AGENTS.md; docs/PHASE-6.md; docs/P6-609-E-UNIVERSAL-CONVERSATION-CONTRACT.md; docs/P6-602-JOB-STATUS-API-CONTRACT.md; docs/SECURE-DEVELOPMENT-STANDARD.md

## 1. Intended behavior and non-goals

A natural-language request may produce a bounded package proposal. A future backend implementation may resolve each suggestion independently, assemble a reviewable bundle, and—only after separate capability authorization—coordinate child jobs.

This task changes documentation only. It adds no runtime schema, endpoint, persistence, worker, UI, provider, network destination, or machine-changing behavior.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Package identity and source | Determines what software could be installed | Backend-resolved from trusted discovery; never accepted from model as authoritative |
| Exact version and artifact evidence | Binds review to a specific artifact | Independently resolved and immutable within a review revision |
| Approval evidence | Authorizes a specific action | Exact item/action/parameter binding; one-use and fail-closed |
| User/session ownership | Prevents cross-user job or approval access | Backend-owned owner/session binding |
| Job state and result | Reports actual machine changes | Derived from authoritative child records and verification |
| Provider output | Untrusted proposal input | Strict bounded schema; no execution authority |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| User/browser | Untrusted presentation | Natural-language request, item selection | Backend validates all selections and ownership |
| Gemini | External/untrusted | Package and environment suggestions | Strict response schema; no trusted IDs, commands, or approval |
| Discovery/catalog adapters | Backend-controlled | Candidate identities and source metadata | Existing allowlisted source adapters and evidence pipeline |
| Bundle planner (future) | Backend policy boundary | Canonical item list and dependency graph | Strict typed schema, bounded graph, cycle rejection |
| Approval service | Backend authority | Exact item/action approval | Existing exact-action approval boundary; no bundle bypass |
| Worker (future) | Side-effect boundary | Authorized child job | Fixed handler; no arbitrary command; capability-specific enable gate |
| Job Monitor | Untrusted presentation | Parent/child state display | Read-only, server-derived status |

## 4. Data-flow trace

Natural-language request -> existing bounded chat API -> untrusted conversation proposal -> strict schema validation -> independent backend discovery for every package -> canonical package identity/version/source/evidence -> dependency graph validation -> immutable review revision/digest -> exact per-item approval (only under a separately authorized capability) -> durable child job reservation -> fixed worker -> independent post-action verification -> redacted child and parent summaries.

P6-612-A implements none of these runtime transitions. It defines invariants for future work only.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Impact | Required invariant / mitigation | Future test |
|---|---|---|---|---|
| T-01 | Model injects package ID, URL, command, handler, or trust claim | Wrong or attacker-controlled artifact selected | Reject unknown/execution fields; resolve identity/evidence only in backend | Contract rejects extra fields; discovery ignores model trust claims |
| T-02 | Duplicate package suggestions or ambiguous source candidates | Duplicate or unintended installation | Canonical duplicate detection; explicit candidate selection; no silent source substitution | Duplicate and ambiguous candidate tests |
| T-03 | Dependency cycle or missing dependency | Deadlock or unsafe order | Backend validates graph; reject cycles/missing/self edges; compute topological order | Graph boundary and cycle tests |
| T-04 | Item changed after user review | Approval applies to different artifact | Review digest binds all security-relevant fields; any mutation invalidates approvals | Mutate version/source/scope/item set and assert stale approval rejected |
| T-05 | Bundle approval treated as blanket authorization | Unauthorized child action | Exact per-item/action approval unless a separately approved model says otherwise | Unapproved child dispatch spy remains zero |
| T-06 | Concurrent duplicate dispatch or retry | Duplicate side effects | Atomic reservation, idempotency, lease/fencing, bounded concurrency | Concurrent claim/replay/restart tests |
| T-07 | Partial failure hidden by parent success | False success report | Parent state derived from all child outcomes; unknown requires reconciliation | Parent aggregate state matrix |
| T-08 | Unknown outcome automatically retried | Duplicate install or destructive ambiguity | UNKNOWN is terminal for automatic dispatch; require reconciliation | Assert no redispatch for UNKNOWN |
| T-09 | Provider or UI fabricates progress/success | User misled about machine state | All authoritative states and progress derive from backend job records | UI contract tests with missing/stale job data |
| T-10 | Bundle persistence bypasses Windows storage gates | Tampering or disclosure of approvals/jobs | No new persistence until storage design and platform gates are approved | Storage unavailable fails closed |
| T-11 | Excessive bundle size/graph complexity | Resource exhaustion | Strict item/string/edge limits and request timeouts | Boundary and oversized-input tests |
| T-12 | Sensitive provider or machine data enters diagnostics | Privacy/secret exposure | Allowlisted bounded redacted operational fields only | Secret and raw-output redaction tests |

## 6. Security invariants

1. Provider output and browser state MUST NOT establish trusted package identity, dependency order, approval, execution, or result.
2. Every package item MUST be independently resolved and verified by the backend.
3. A review revision MUST bind every security-relevant item field and dependency edge.
4. Any change to the reviewed revision MUST invalidate approvals bound to the previous revision.
5. An item MUST NOT dispatch without its own valid authorization under a separately approved capability.
6. Unknown, stale, mismatched, expired, replayed, or uncertain state MUST fail closed.
7. A child with an unknown outcome MUST NOT be automatically retried.
8. Parent success MUST require verified success for every included child.
9. No new persistent storage or live machine action is introduced by this contract task.

## 7. Design decisions

| Decision | Chosen design | Alternative rejected | Reason |
|---|---|---|---|
| Proposal trust | Gemini supplies suggestions only | Treat model package IDs/order as authoritative | Model output is untrusted |
| Identity | Backend resolves source/package/version/evidence | Trust model source/method hints | Prevent substitution |
| Approval | Per exact item/action | One blanket bundle approval | Preserve existing capability boundary |
| Dependency order | Backend validates and computes | Execute model order | Avoid cycles and malicious ordering |
| Initial concurrency | Serial by default | Parallel dispatch by default | Reduce race/resource complexity |
| Ambiguous result | Reconciliation required | Automatic retry | Prevent duplicate side effects |
| Persistence | No new persistence in P6-612-A | Add bundle database now | Existing Windows storage gates remain |

## 8. Verification plan

| Test ID | Category | Expected result | Evidence / runner |
|---|---|---|---|
| TM-612-01 | Positive schema | Valid bounded proposal accepted as proposal only | Backend unit tests in future implementation |
| TM-612-02 | Negative schema | Unknown execution/trust fields rejected | Backend unit tests |
| TM-612-03 | Boundary | Empty, >20 items, duplicate IDs/identity, oversized values rejected or explicitly resolved | Backend unit tests |
| TM-612-04 | Dependency | Missing/self/cyclic edges rejected; valid graph topologically ordered | Backend unit tests |
| TM-612-05 | Approval | Any changed review-bound field invalidates prior approval | Approval API tests |
| TM-612-06 | Denied dispatch | Invalid/unapproved child causes zero worker calls | Worker spy tests |
| TM-612-07 | Replay/concurrency | Duplicate approval/dispatch rejected atomically | Storage/worker integration tests |
| TM-612-08 | Partial failure | Parent result accurately aggregates child outcomes | Job lifecycle tests |
| TM-612-09 | Unknown | UNKNOWN requires reconciliation and does not redispatch | Worker/job tests |
| TM-612-10 | Privacy | No prompts, secrets, raw installer output in logs | Diagnostics tests |
| TM-612-11 | Regression | Existing single software install contract/path unchanged | Existing conversation/install tests |

No runtime tests are changed or claimed as executed by this documentation-only task. Local tests and CI for any later runtime implementation must follow the current workflow and AGENTS.md.

## 9. Privacy, logging, and retention

No new data is collected or persisted by this design task. Future implementation must use allowlisted operational fields only, respect existing retention decisions, and separately review any new persistent data or diagnostics. Raw prompts, provider responses, secrets, TOTP values, tokens, raw machine inventory, and raw command output are excluded.

## 10. Residual risks and decisions required

| Risk / decision | Severity / confidence | Compensating control | Owner | Revisit trigger |
|---|---|---|---|---|
| Whether partial per-item approval is allowed | Medium / design uncertainty | Default to all included items individually approved; no partial bundle execution until decided | Product Owner | P6-612-B/C |
| Maximum items and concurrency | Medium / unvalidated limits | Proposed max 20; serial execution default | Product Owner / Engineering | Before runtime implementation |
| Bundle persistence on Windows | High / existing gate | Do not persist; use only approved existing job store if available and allowed | Product Owner | Before P6-612-C |
| Exact relationship to open P6-609 PRs | Medium / branch integration risk | Keep this docs branch based on main; rebase/reconcile after PR disposition | Maintainers | Before follow-on work |

## 11. Review disposition

- [x] Scope and non-goals stated
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases identified
- [x] Security invariants are testable
- [x] Negative tests and zero-dispatch assertions specified
- [x] Platform-specific evidence requirements identified
- [x] Residual risks and approvals explicit
- [ ] Independent review completed
- [ ] Product Owner design acceptance recorded
- **Disposition:** DRAFT — NOT APPROVED FOR RUNTIME IMPLEMENTATION
