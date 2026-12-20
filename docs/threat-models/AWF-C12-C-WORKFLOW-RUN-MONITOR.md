# Threat Model — AWF-C12-C Workflow Run Monitor

- **Status:** Implementation threat model draft; not an independent security review.
- **Author:** Coding agent
- **Date:** 2026-12-20
- **Base commit:** `9a88c522c4e6d154098116c207e7dc5fee60f713`
- **Scope:** Owner-scoped Workflow Run list/detail monitor API, node/event display, polling, and session-only monitor groups under issue #292.
- **Authority:** AGENTS.md; accepted ADR-001–005 and ADR-007; AWF-C03 v1.0; C12-B #291 / PR #338; issue #292 / Epic #263; UI Quality Gate v1.0.
- **Non-goals:** workflow mutation, execution, Job/Bundle integration, durable group storage, node inputs/outputs, raw logs, provider calls, new credentials, external data flows, or machine-changing operations.

## 1. Intended behavior and non-goals

The authenticated owner can view a bounded list of their own Workflow Runs and inspect one run's safe metadata, Node Run states and persisted lifecycle events. The monitor is read-only and presents backend-owned state without inferring progress or outcomes. Manual and state-rule groups are ephemeral UI filters held only in component memory.

The monitor must not call queue/cancel/publish/activate APIs, Jobs/Bundles handlers, workers, providers, installers, processes, or OS capabilities.

## 2. Assets and security objectives

| Asset | Required protection |
|---|---|
| SessionPrincipal owner identity | Derived server-side; never accepted from request fields |
| Workflow Run / Node Run records | Database query and every detail read owner-scoped |
| Definition labels and node descriptors | Bounded, strict DTO; rendered as escaped text |
| Lifecycle event timeline | Fixed event type/message allowlist; sequence validated; maximum 100 returned |
| Node configuration and any future inputs/outputs | Excluded from monitor DTO and UI |
| Existing Job / Bundle data | Kept in separate APIs, components, and identity domains |
| Monitor groups | Ephemeral client presentation state; never persisted or treated as authorization |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs / outputs | Controls |
|---|---|---|---|
| Browser user | Authenticated but untrusted input | Filters, group names, selected run IDs | Strict local validation; no authorization decisions |
| Angular monitor | Presentation layer | Safe monitor DTOs; display state | Typed enums, bounded data, escaped interpolation, stale-response guards |
| FastAPI monitor routes | Trusted enforcement boundary | Query/path parameters and SessionPrincipal | Strict validation, owner-scoped store calls, safe response models |
| Workflow SQLite store | Authoritative operational state | Persisted run/node/event records | Existing secure-storage lease, owner filters, schema/digest validation |
| Existing Job / Bundle APIs | Separate resource boundaries | Distinct resource IDs and status models | No cross-routing, no shared-state inference |
| External services | Not used | None | No provider/network calls beyond the existing local application API |

## 4. Data-flow trace

1. Browser requests `GET /api/workflow-runs?limit=N` using the existing local authenticated session.
2. FastAPI validates the limit and derives owner identity from `SessionPrincipal.owner_sub`.
3. Store validates owner identity, applies owner filter in SQL, orders by stable backend timestamps/ID, and bounds results to 25.
4. API maps validated records to a safe list DTO; no owner ID, digest, config, inputs/outputs or raw logs leave the backend.
5. Browser selects a run and requests `GET /api/workflow-runs/{id}/monitor`.
6. FastAPI validates the opaque ID and calls the owner-scoped store lookup. Missing and foreign IDs both return 404.
7. API validates the definition/run/node/event relationship, allowlists event types, bounds the event window, and returns safe descriptors only.
8. Angular renders strings through interpolation, orders/deduplicates events by sequence, and shows stale/unavailable states without inferring success.
9. Manual/rule groups filter the already owner-scoped list in component memory; no persistence or server mutation occurs.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Mitigation / invariant | Test |
|---|---|---|---|---|
| T-01 | Cross-owner enumeration through list/detail | Attacker has a valid session but guesses another run ID | Owner predicate is applied in SQL; foreign and missing IDs are indistinguishable 404; list only returns caller-owned records | API owner-isolation and 404-equivalence tests |
| T-02 | Data leakage through workflow config or future node payloads | Workflow contains sensitive free-text config or future data | Monitor DTO excludes config, inputs, outputs, prompts, secrets and raw logs; only node identity/type/label is exposed | DTO field-exclusion tests |
| T-03 | XSS or markup injection via workflow name/node label/event message | Owner-controlled text is stored | Strict length bounds and Angular interpolation; never use innerHTML or trust HTML | Frontend renders markup-looking strings as text |
| T-04 | Resource exhaustion through large list/event request | Authenticated client supplies extreme limit or repeatedly polls | List limit 1–25; detail event window 100; no overlap; active 5s / idle 30s polling; stop terminal detail polling | Limit boundary and polling tests |
| T-05 | Misleading status from stale/out-of-order response | Network latency, selection changes, failed refresh | Cancel previous detail subscription; exhaustMap prevents overlap; stale snapshots are visibly marked; backend state is never inferred | Selection race and stale-state tests |
| T-06 | Fake workflow progress or invented WAITING state | UI attempts to normalize unlike lifecycle enums | Exact v1.0 state mapping; CREATED is not queued; Node PENDING/READY are separate; no percentage/ETA | Exact enum mapping tests |
| T-07 | Confused deputy / mutation through monitor | UI accidentally exposes action or calls mutation API | GET-only service methods; no queue/cancel/publish controls; zero mutation calls in tests | HTTP request allowlist / spies |
| T-08 | Cross-domain identity confusion | Job or Bundle IDs displayed as Workflow Run IDs | Separate typed models/endpoints/components; no mapping or ID reuse | Regression and DTO contract tests |
| T-09 | Group data becomes unintended persistent telemetry | Group feature writes browser/server storage | Session-memory-only groups; no localStorage, IndexedDB, backend persistence or external destination | Component tests and source inspection |
| T-10 | Malformed/corrupt persisted events appear trusted | Database record is inconsistent or unknown event type exists | Validate event schema, owner/run/node identity, sequence and fixed event-type allowlist; fail closed as unavailable | Corrupt-event and unknown-event API tests |

## 6. Security invariants

- Every list/detail response MUST be scoped to the authenticated owner derived from the session.
- Missing and foreign Workflow Run IDs MUST return indistinguishable 404 responses.
- Monitor DTOs MUST NOT contain correlated Job IDs, node config, inputs/outputs, prompts, provider responses, secrets, raw logs, owner identifiers or definition digests.
- Event types MUST be allowlisted and event count bounded; returned events MUST be chronological and sequence-consistent.
- Frontend MUST render untrusted strings as text and MUST NOT use unsafe HTML.
- Polling and detail selection MUST NOT allow overlapping or stale responses to overwrite the current view.
- GET requests MUST NOT mutate run/node state or call Jobs, Bundles, workers, approval, provider or capability handlers.
- Group state MUST remain in component memory only; it MUST NOT be persisted or used for authorization.
- The UI MUST NOT invent a WAITING run state, progress percentage, ETA, success, or node output.
- Failure/unavailability MUST remain visible and MUST NOT be rendered as an empty successful result.

## 7. Design decisions

| Decision | Chosen design | Rejected alternative | Reason |
|---|---|---|---|
| List API | Owner-filtered GET with max 25 | Reuse /api/jobs or unbounded list | Keeps Workflow Run identity distinct and bounded |
| Detail DTO | Dedicated safe monitor representation | Return full workflow config/edges | Minimize exposed data |
| Events | Latest 100 fixed lifecycle events | Raw logs / arbitrary event payload | No raw logs are part of C12-B contract |
| Groups | Session-only UI groups | New tables/browser storage | No separate retention/persistence approval |
| Polling | 5s active, 30s idle, no overlap | Continuous rapid polling / push infra | Bounded load and simpler local-first behavior |

## 8. Verification plan

| Test ID | Expected result |
|---|---|
| API-LIST-01 | Authenticated owner sees only own runs, max 25, stable order |
| API-LIST-02 | Limits below 1 or above 25 rejected |
| API-DETAIL-01 | Owner receives safe detail with nodes and latest events |
| API-DETAIL-02 | Foreign and missing IDs both return 404 |
| API-DETAIL-03 | Unknown event type, mismatched node/run identity or corrupt sequence fails closed |
| API-DETAIL-04 | Storage unavailable returns 503 |
| UI-01 | Run state labels exact; no invented WAITING state |
| UI-02 | Node states, event order and truncation render accurately |
| UI-03 | Manual and rule groups create/filter/delete within session only |
| UI-04 | Unavailable/stale/empty/loading states remain distinct |
| UI-05 | Old selected-run responses cannot replace current selection |
| UI-06 | Existing Job/Bundle monitor behavior remains intact |
| E2E-01 | Desktop/mobile monitor navigation and read-only inspection |
| E2E-02 | Keyboard use, language labels, groups and unavailable API |

## 9. Privacy, logging, and retention

The monitor reads existing operational Workflow Run, Node Run and fixed lifecycle event data under the existing protected Workflow SQLite database. It adds no database table, retention class, event, prompt, transcript, node input/output, arbitrary log, external destination or telemetry. Session-only groups are discarded when the Job Monitor component is destroyed. No new logging is required; API errors use fixed safe messages.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner / revisit |
|---|---|---|---|
| Monitor group definitions are not durable or shared | Low / certain | UI clearly labels groups as session-only; separate card required for durable groups | Product Owner if durable/shared groups are required |
| Event history older than latest 100 is not visible in the monitor | Low / certain | Truncation indicator; backend retains bounded full history under C12-B | Revisit only if paginated history is required |

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases covered
- [x] Security invariants are testable
- [x] Negative tests are defined
- [x] Platform-specific evidence identified (no OS-native behavior changed)
- [ ] Independent review — not part of this task and not claimed
- **Disposition:** Implementation design documented; verification pending.
