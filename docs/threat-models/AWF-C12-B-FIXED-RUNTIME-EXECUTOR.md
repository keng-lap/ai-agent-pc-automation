# Threat Model — AWF-C12-B Fixed Workflow Runtime and Recovery

- **Status:** Implementation threat model draft; not an independent security review
- **Author:** Coding agent
- **Date:** 2026-12-20
- **Base commit:** bbfb7aa7ede1c3f652137ec931225a3427c1eefa
- **Scope:** Fixed registry for pure control nodes, explicit queue/cancel API, sequential local worker, timeout/shutdown handling and crash recovery under issue #291.
- **Authority:** AGENTS.md; AWF-C03 v1.0; accepted ADR-001–005 and ADR-007; Epic #262; issue #291; merged C12-A / PR #336 / PR #337.
- **Explicit non-goals:** Capability execution, Jobs/Bundles integration, OS/process access, arbitrary code, dynamic plugins, parallelism, retries, workflow input expressions, and any machine-changing side effect.

## 1. Intended behavior and non-goals

An authenticated owner may explicitly queue a durable CREATED run. Before the state changes, the backend validates the complete immutable graph against a fixed registry and verifies the exact definition version remains ACTIVE inside the same SQLite transaction as CREATED → QUEUED. A single local worker executes only core.start, core.end, and core.condition sequentially. Condition nodes compare finite JSON scalar literals using fixed comparison operators.

The owner may cancel a CREATED/QUEUED run immediately or request cancellation for a RUNNING run. Running cancellation is honored at the next node boundary; an already-running pure control node is not force-killed. Timeout, shutdown interruption, unexpected execution uncertainty, or recovery of a RUNNING run after restart results in terminal UNKNOWN. UNKNOWN is never automatically retried.

capability.request remains unavailable. No handler is loaded from workflow data, model output, user input, an external provider, or a dynamic import. No Job, Bundle, process, installer, shell, or OS capability is called.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| Authenticated owner identity | Derived only from SessionPrincipal; every read/mutation owner-scoped |
| Immutable definition and run graph | Exact ID/version/digest; strict schema; complete snapshot validated before queue |
| Node implementation mapping | Fixed enum-to-handler mapping in backend source; no caller-supplied handler |
| Workflow/Node Run states | Legal transitions, expected-version checks, atomic row/snapshot/event writes |
| Cancellation request | Owner-bound, append-only event, observed at safe node boundaries |
| Worker execution | Single process/worker; sequential bounded pure operations only |
| Crash/timeout outcomes | Unfinished nodes and run become terminal UNKNOWN; never replayed |
| Existing Jobs/Bundles and PC | Zero calls and no identity/state reuse |
| Operational event history | Fixed messages, bounded count/size, no prompts, outputs, secrets or raw exception text |

## 3. Actors and trust boundaries

| Actor/component | Trust | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Browser / API caller | Untrusted | Run ID, queue/cancel request | Local security middleware, authenticated session, strict route/path schema |
| AI/model output | Untrusted | Draft workflow data only | Cannot call queue/cancel as an authenticated owner; backend validates immutable definition |
| Workflow API | Trusted boundary | Owner-scoped store calls | SessionPrincipal owner; fixed registry preflight; no arbitrary state fields |
| Fixed node registry | Trusted backend code | NodeType + typed config | Closed enum mapping; exact config schema; capability nodes rejected |
| SQLite workflow store | Trusted persistence boundary | Run/node/event records | Existing secure-storage lease, BEGIN IMMEDIATE, owner scope, optimistic versions |
| Runtime worker | Trusted local component | QUEUED runs | Single worker, sequential traversal, monotonic deadlines, fixed handlers |
| OS / Jobs / Bundles / providers | Outside this feature | No calls | No imports/dispatch adapters added; regression spies assert zero calls |

## 4. Data-flow trace

Authenticated request → local API middleware → SessionPrincipal → owner-scoped run read → immutable definition snapshot validation → fixed registry and complete graph preflight → SQLite IMMEDIATE transaction rechecks current ACTIVE version and transitions CREATED → QUEUED → local worker selects QUEUED record → guarded QUEUED → RUNNING transition → fixed sequential pure-node evaluation → guarded Node Run transitions and fixed events → terminal Workflow Run state.

Cancellation follows authenticated request → owner-scoped transaction → immediate terminal cancellation for CREATED/QUEUED, or append-only workflow.cancel_requested event for RUNNING → worker observes event at next node boundary → remaining PENDING/READY nodes become SKIPPED → Workflow Run becomes CANCELLED.

On timeout, shutdown interruption, or process restart, unfinished Node Runs become UNKNOWN and the Workflow Run becomes UNKNOWN in durable transactions. No UNKNOWN run is selected by the queue poller.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Mitigation / invariant | Test evidence |
|---|---|---|---|
| T-01 | Foreign owner queues/cancels another user's run | All store lookups include owner ID; foreign/missing resources share 404 | API foreign-owner cancellation test; existing owner-scope tests |
| T-02 | AI or caller supplies a handler/executable | No handler field exists; fixed NodeType registry; forbidden config keys rejected | Registry tests; strict config tests |
| T-03 | Capability node reaches a side-effect handler | capability.request rejected during preflight before queue state mutation | API capability rejection; zero Job-store calls |
| T-04 | Workflow is deactivated between run creation and queue | Current ACTIVE status rechecked inside queue transition transaction | Deactivation-before-queue regression test |
| T-05 | Malformed graph branches, disconnected nodes or missing condition edge | Complete graph preflight requires reachable nodes, one input per non-start node, exact output cardinality, and terminal ends | Registry graph-shape tests |
| T-06 | Concurrent/stale worker overwrites state | One process worker; BEGIN IMMEDIATE and expected-version compare-and-swap on every transition | Existing stale-version and transition atomicity tests |
| T-07 | Duplicate dispatch after crash/restart | Only QUEUED records are polled; RUNNING records reconcile to terminal UNKNOWN on startup; UNKNOWN is never queued | Crash-recovery test |
| T-08 | Cancellation races with node execution | Cancellation is a durable event; worker checks only at node boundaries; a completed pure node is not falsely reported as cancelled | Running-cancellation event and settlement test |
| T-09 | Cancellation mutates terminal or foreign run | Owner-scoped state check; terminal outcomes reject cancellation | Store/API cancellation tests |
| T-10 | Infinite/expensive workflow graph | Existing 100-node/200-edge bounds, acyclic contract, monotonic overall deadline, fixed O(1) core handlers, single sequential worker | Timeout and graph-bound tests |
| T-11 | Shutdown or crash leaves ambiguous state | Stop signal is checked between nodes; restart converts RUNNING and unfinished nodes to UNKNOWN | Shutdown/recovery tests |
| T-12 | Failure is retried or hidden | Node failure is terminal; remaining nodes skipped; no retry; unexpected uncertainty becomes UNKNOWN | Failure and no-requeue tests |
| T-13 | Event injection, secret leakage or unbounded growth | Fixed event names/messages, bounded event count and text; no node output or raw error persistence | Store event tests and schema/diff inspection |
| T-14 | Worker poll/storage error kills the worker or silently executes | Poll errors are logged without request data; loop waits and retries reading; unresolved RUNNING is reconciled as UNKNOWN | Worker loop fault tests; CI log inspection |
| T-15 | Existing Job/Bundle behavior changes | Workflow store/worker do not call Job or Bundle APIs; IDs and state machines remain separate | Existing regression suite and zero-call spies |

## 6. Security invariants

1. Only an authenticated owner can queue or cancel an owner-scoped run.
2. A run is queued only after complete fixed-registry graph validation and an atomic current-ACTIVE-version check.
3. The worker executes only fixed pure-control nodes. capability.request is unavailable.
4. No workflow data or model output selects a Python function, module, executable, command, path, or process.
5. CREATED runs never execute without explicit queue action.
6. Every state mutation uses the existing expected-version and transactional event rules.
7. A cancellation request never interrupts or relabels an in-flight node; it is observed at the next safe boundary.
8. A failed node is terminal for the run; no automatic retry or rollback occurs.
9. Timeout, shutdown interruption, crash recovery, and uncertain execution produce terminal UNKNOWN for unfinished nodes/run.
10. UNKNOWN runs are never automatically retried.
11. Existing Jobs, Bundles, approvals, software installation and PC behavior are unchanged.
12. Events contain only fixed allowlisted text; no prompts, model responses, outputs, secrets, raw logs or exception text are persisted.

## 7. Verification plan

| Test ID | Case | Expected result |
|---|---|---|
| RT-01 | Linear Start → End workflow | Explicit queue; both nodes succeed; run succeeds |
| RT-02 | Condition true/false branch | Only selected path executes; other branch nodes are SKIPPED |
| RT-03 | Capability node | Queue rejected; state remains CREATED; zero Job/Bundle/provider calls |
| RT-04 | Disconnected or malformed graph | Queue rejected before state mutation |
| RT-05 | Definition deactivated before queue | Queue rejected atomically; run remains CREATED |
| RT-06 | CREATED run without queue | Worker does not execute it |
| RT-07 | Cancel CREATED/QUEUED | Run CANCELLED; all nodes SKIPPED; durable events |
| RT-08 | Cancel RUNNING | Request event persisted; remaining nodes settle at next safe boundary |
| RT-09 | Foreign-owner cancellation | 404; foreign run unchanged |
| RT-10 | Node or run timeout | Unfinished node(s) and run become UNKNOWN |
| RT-11 | Process restart with RUNNING run | Recovery marks unfinished nodes/run UNKNOWN; no requeue |
| RT-12 | Worker storage/poll error | Worker remains alive; no false success or unsafe dispatch |
| RT-13 | Existing C12-A/C12-B/Job/Bundle regressions | All applicable existing tests remain green |

## 8. Privacy, logging, and retention

No new external destination, provider, credential, prompt history, node output, or raw log storage is introduced. Events use fixed backend-authored messages. Worker errors log only fixed context and sanitized stack metadata through the existing logger; exception text is not persisted to Workflow Run events. Existing protected SQLite storage and event quotas remain authoritative.

## 9. Residual risks and limits

- Condition nodes compare static literals only. Runtime input binding, expressions, variables, loops, parallel execution and output propagation are not implemented.
- A pure node is not forcibly interrupted mid-function. The fixed registry contains only bounded operations; cancellation/shutdown are honored at node boundaries.
- Native secure storage availability remains platform-dependent. If storage cannot be established safely, the worker does not start and queued records remain durable/unexecuted.
- No capability or machine-changing node is enabled. Any such node requires a separate provider, policy, exact-action approval and platform readiness decision.
- This document is an implementation threat model, not an independent security review or certification.

## 10. Review disposition

- [x] Scope and accepted architecture decisions identified
- [x] Trust boundaries and data flow documented
- [x] Fixed handler and side-effect boundaries specified
- [x] Positive, negative, timeout, cancellation and recovery tests defined
- [ ] Exact-head CI and complete diff verified
- [ ] Product Owner review
- **Disposition:** DRAFT — implementation evidence pending; not an independent security review
