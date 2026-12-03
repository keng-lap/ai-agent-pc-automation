# Threat Model — P6-612-D Bundle Job Monitor

- **Status:** Draft; read-only design proposal, not runtime authorization
- **Author:** Engineering task agent
- **Reviewer:** Pending
- **Date:** 2026-12-03
- **Base commit:** `94dfb981b95eb7290ffd22abfbe300dd4dac67e9` (P6-612-C contract branch)
- **Scope:** Read-only parent/child bundle monitoring, lifecycle timeline, progress and reconciliation UX
- **Applicable decisions:** `AGENTS.md`; `docs/PHASE-6.md`; P6-612-A/B/C contracts; P6-601 Background Job Architecture; P6-602 Job Status API Contract; Secure Development Standard

## 1. Intended behavior and non-goals

The frontend presents backend-owned bundle and child job state, ordered events, partial outcomes, and safe reconciliation guidance. The API surface is read-only and owner-bound.

No approval, dispatch, resume, retry, cancellation, rollback, worker operation, new durable schema, or live Windows action is included.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Bundle/child state | False success could cause unsafe follow-up actions | Backend authority, strict enum and consistency validation |
| Owner/session identity | Prevent cross-user disclosure | Backend owner binding and non-enumerable IDs |
| Event timeline | Audit chronology and troubleshooting | Append-only sequence, bounded/redacted allowlist |
| Review digest fingerprint | Identifies reviewed revision but grants no authority | Display-only, never accepted as approval |
| Job and package metadata | May reveal software and operational activity | Minimal fields, bounded responses, local-only |
| Browser snapshot | May become stale or race selection changes | Timestamp, stale state, atomic replacement |
| Backend operational store | Source of truth for lifecycle | Existing ACL/integrity/retention gates; fail closed |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Browser monitor | Untrusted presentation | Selected bundle, filters, cursors | No authority; strict response validation |
| Local backend API | Trusted only after authentication/authorization | Owner-scoped summaries and events | Session binding, loopback/Host/Origin/token controls |
| Bundle orchestrator | Authoritative state producer | Parent/child lifecycle | P6-612-C transitions and durable reconciliation |
| SQLite operational store | Durable source | Parent/child records and events | P6-601 ACL/integrity/retention gates |
| Worker | Side-effect boundary; not called by D | Child job outcomes | Read-only API has no worker path |
| Gemini/provider | Untrusted; not consumed by D | No input to monitor | No raw provider payload or model-generated state |
| OS/browser clock | Untrusted for authoritative ordering | Local rendering only | Backend UTC timestamps and monotonic sequence |

## 4. Data-flow trace

1. User opens Job Monitor; frontend requests bounded bundle summaries.
2. Backend authenticates session and resolves owner identity.
3. Backend reads only that owner's durable bundle records and returns normalized summary fields.
4. User selects one bundle; frontend requests its parent/child detail and bounded events.
5. Backend rechecks owner binding for each request, validates cursor/limit, and returns normalized allowlisted data.
6. Frontend validates schema, enum values, counts, parent-child references, ordering, and bounds before replacing the visible snapshot.
7. UI displays state, timestamps, and redacted event messages. No action is dispatched.
8. If a child is UNKNOWN or backend reconciliation is incomplete, UI displays uncertainty and no retry/resume action.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Cross-owner bundle enumeration | Attacker guesses IDs | Operational data disclosure | Owner-bound query; unknown/cross-owner same response | D-API-01 | Low if backend binding correct |
| T-02 | Forged frontend success | Browser modifies response/state | User falsely believes install succeeded | Backend response authority; no client state persistence as truth | D-UI-01 | Browser can always lie locally |
| T-03 | Unknown enum treated as success | Backend/client version drift | False completion | Strict allowlist; render unavailable/inconsistent | D-UI-02 | Compatibility requires coordinated rollout |
| T-04 | Contradictory parent/child state | Corrupt or partial response | False success/progression | Validate aggregate invariants; fail closed | D-API-02 | Backend reconciliation defects |
| T-05 | Stale response overwrites newer selection | Slow request races selection | Wrong bundle details displayed | Selection generation/request identity guard | D-UI-03 | UI race regressions |
| T-06 | Poll overlap/resource exhaustion | Slow API and frequent timer | Backend load, flicker, stale overwrite | Single-flight polling; bounded interval and list size | D-UI-04 | Backend latency |
| T-07 | Event replay/duplication/reordering | Pagination or retry repeats events | Misleading chronology | Monotonic sequence, cursor validation, deduplication | D-EVT-01 | Backend sequence integrity |
| T-08 | Event injection/XSS | Malicious package or event text | Script execution/data theft | Escaped text, no unsafe HTML, bounded normalized strings | D-UI-05 | Framework/browser vulnerabilities |
| T-09 | Secret/raw output leakage | Backend includes sensitive fields | Credential or machine data disclosure | Strict response schema and event allowlist/redaction | D-API-03 | Sensitive content may appear in normalized text |
| T-10 | Read API triggers side effect | Route accidentally shares command path | Unauthorized install or approval consumption | Separate query-only service; spy asserts zero calls to mutation/worker paths | D-API-04 | Future refactor coupling |
| T-11 | Unknown ID leaks existence | Different errors/timing | Owner/job enumeration | Uniform not-found behavior and bounded response | D-API-05 | Timing side channels |
| T-12 | Stale snapshot appears live | Network failure | User acts on outdated state | Explicit last-success time and stale indicator | D-UI-06 | User may overlook stale label |
| T-13 | UNKNOWN shown as retryable | UX shortcut | Duplicate side effects | No retry/resume controls; explicit reconciliation warning | D-UI-07 | User may manually initiate separate request |
| T-14 | REBOOT_REQUIRED shown as success | Misread state | Premature completion claim | Separate paused state and post-restart verification text | D-UI-08 | Backend may misreport state |
| T-15 | Excluded item counted as success | Aggregate math defect | False bundle success | Backend included/excluded counts; explicit invariant tests | D-API-06 | Contract mismatch |
| T-16 | Polling or refresh mutates state | Endpoint side effects | Unexpected job progression | GET-only service; mutation/worker spies remain untouched | D-API-04 | Future API changes |
| T-17 | Raw IDs/digest used as authority | UI treats display metadata as approval | Authorization bypass | IDs/digest are display references only; no action APIs in D | D-UI-09 | Later phase must revalidate |
| T-18 | Storage failure converted to empty list | API masks failure | User assumes no active jobs | Non-2xx error; UI unavailable state, never empty success | D-API-07 | Availability impact |

## 6. Security invariants

1. D's API surface is read-only and invokes no proposal, approval, reservation, worker, scheduler, or mutation handler.
2. Every request is authenticated and owner-scoped at the backend.
3. Cross-owner and unknown IDs are non-enumerable.
4. The frontend never invents parent/child states, events, timestamps, progress percentages, or outcomes.
5. Unknown or contradictory values fail closed and cannot render success.
6. Event data is bounded, allowlisted, escaped, ordered, and deduplicated.
7. A stale response cannot replace a newer selected-bundle snapshot.
8. Polling is bounded and single-flight.
9. UNKNOWN and REBOOT_REQUIRED never expose retry/resume/force-success controls.
10. Parent SUCCEEDED requires every included child to be independently verified SUCCEEDED.
11. Excluded children remain visible but are excluded from included-item success arithmetic.
12. API/storage failure cannot be represented as an empty successful response.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| State authority | Backend-only | Client aggregation as source of truth | Prevent forged or stale success |
| Progress | Verified counts, no invented percentage/ETA | Estimated percentage/time | No reliable denominator for execution progress |
| Timeline | Monotonic sequence + UTC timestamps | Browser arrival order | Poll/page race resilience |
| Refresh | Single-flight bounded polling | Concurrent fixed-interval calls | Avoid overload and stale overwrite |
| Unknown outcome | Read-only reconciliation guidance | Retry/resume controls | Prevent duplicate side effects |
| Storage | Reuse P6-612-C/P6-601 store only | New monitor database | Avoid second source of truth |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result |
|---|---|---|
| D-API-01 | Owner and cross-owner IDs | Own data returned; cross-owner indistinguishable from unknown |
| D-API-02 | Parent/child state consistency matrix | Contradictions rejected or surfaced unavailable; never success |
| D-API-03 | Oversized/secret/raw event fields | Rejected or omitted by strict allowlist; no sensitive response |
| D-API-04 | GET summary/detail/events with mutation spies | Zero proposal, approval, reservation, worker, or state mutation calls |
| D-API-05 | Unknown ID vs cross-owner ID | Same not-found class and non-enumerable behavior |
| D-API-06 | Included/excluded child arithmetic | Excluded items not counted; parent success requires all included success |
| D-API-07 | Storage unavailable/corrupt | Non-success response; no empty successful list |
| D-EVT-01 | Duplicate, reordered, invalid cursor, >100 events | Stable pagination; reject malformed input; deduplicate by sequence |
| D-UI-01 | Attempt to forge client success | UI state remains backend-derived |
| D-UI-02 | Unknown enum/contradictory aggregate | Unavailable/inconsistent, not success |
| D-UI-03 | Select bundle A then B while A response is delayed | A response cannot overwrite B |
| D-UI-04 | Slow polling endpoint | At most one in-flight request per resource |
| D-UI-05 | HTML/script in package/event display fields | Rendered as escaped text |
| D-UI-06 | Poll failure after successful response | Last snapshot marked stale with timestamp |
| D-UI-07 | UNKNOWN state | Warning visible; no retry/resume action exists |
| D-UI-08 | REBOOT_REQUIRED | Paused state, not success |
| D-UI-09 | Display ID/digest manipulation | No authorization or action effect |
| D-UI-10 | Thai/English desktop/mobile keyboard flow | Correct labels, focus, semantic state and responsive layout |

## 9. Privacy, logging, and retention

D adds no persistence or external data flow. It displays only backend-allowlisted bundle metadata and bounded redacted event summaries under existing P6-601 retention and storage controls. No chat history, Gemini content, TOTP, token, raw installer output, arbitrary process data, or unrestricted inventory is collected. Frontend diagnostics must not log sensitive response bodies.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Revisit trigger |
|---|---|---|---|---|
| Backend bundle API not implemented | High / certain | UI integration blocked until C runtime contract/API is separately authorized and implemented | Product Owner / Engineering | C implementation authorization |
| P6-601 persistence review gate | High / known | No new durable schema or runtime enablement in D | Product Owner / existing review process | Before new schema runtime enablement |
| Existing Job Monitor has two status sources | Medium / confirmed | Preserve current views; add bundle view only against authoritative C endpoints | Engineering | D implementation |
| Event redaction may hide useful detail | Medium / possible | Allowlisted result codes and bounded normalized messages | Engineering | UX acceptance |

## 11. Review disposition

- [ ] Scope and source-of-truth decisions reconciled
- [ ] Trust boundaries and data flow reviewed
- [ ] Threats and abuse cases covered
- [ ] Security invariants are testable
- [ ] Negative tests are defined
- [ ] Privacy and retention are bounded
- [ ] Residual risks and approvals are explicit
- **Disposition:** PENDING REVIEW
- **Reviewer rationale:** No runtime authorization is implied by this draft.
