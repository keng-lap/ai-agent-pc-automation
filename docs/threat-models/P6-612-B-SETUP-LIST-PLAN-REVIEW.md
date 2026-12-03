# Threat Model — P6-612-B Setup List & Plan Review

- **Status:** Accepted design constraints; implementation verification pending
- **Parent:** P6-612-A contract and threat model, accepted by Product Owner on 2026-12-03
- **Scope:** Frontend-only ephemeral setup list and read-only discovery/review integration
- **No-go:** Batch approval, worker dispatch, install execution, new persistence, or new backend authority

## 1. Assets

| Asset | Threat | Required control |
|---|---|---|
| User intent | Model proposes unintended packages | Clearly label suggestions; user can remove each row |
| Package identity | Model fabricates package/source IDs | Only backend search results may supply candidate identity |
| Version and artifact evidence | UI confuses requested and verified versions | Display requested and backend-resolved values separately |
| Approval authority | Review action accidentally authorizes execution | No approval/proposal/job/worker calls in this phase |
| Existing single-install flow | Multi-list refactor regresses single install | Preserve existing branch and regression tests |
| User data | Setup list accidentally persists prompts or machine inventory | In-memory state only; no new storage/logging |

## 2. Trust boundaries

- Gemini output: untrusted proposal.
- Browser component state: untrusted presentation state.
- Existing backend discovery endpoints: authoritative source for candidate and exact WinGet manifest/evidence responses.
- Existing install proposal/approval/worker APIs: outside this task's callable UI flow.

## 3. Threats and mitigations

| ID | Abuse case | Mitigation | Required test |
|---|---|---|---|
| B-01 | Provider injects package ID, URL, publisher, hash, or handler | Ignore trust-bearing fields; schema remains strict; discover by display query | Malformed/extra-field proposal rejected; discovery request contains only bounded query |
| B-02 | UI silently chooses first of several matches | Require explicit row-level selection | Multi-candidate response leaves row NEEDS_SELECTION |
| B-03 | Scoop/npm candidate is treated as installable | Render informational status only; no WinGet exact discovery or install methods | Spy asserts zero discovery/proposal/approval/worker calls |
| B-04 | One row's error corrupts another row | Isolate row state by stable local presentation key | Parallel/sequential mixed success/failure test |
| B-05 | User changes item after review but UI shows stale review | Increment revision and invalidate review on every security-relevant edit | Mutate candidate/version/scope/list and assert review invalidated |
| B-06 | Oversized provider list exhausts UI/API | Enforce 20-row limit and bounded strings before creating rows | 0/1/20/21 boundary tests |
| B-07 | Duplicate package suggestion creates duplicate rows | Canonical duplicate warning; require user resolution, never silently merge different versions/sources | Duplicate identity/version tests |
| B-08 | UI fabricates READY/approved/success | READY only from validated backend exact discovery; no approval or execution states in B | Malformed response and fake-state tests |
| B-09 | Review button accidentally dispatches side effect | Review action is local-only; no proposal/approval/job methods referenced | API spies all remain zero |
| B-10 | Single-install path changes behavior | Keep existing single-install branch; regression suite | Existing single install discovery/approval tests remain green |
| B-11 | Setup list is restored from browser storage with stale state | Do not persist new setup list or review state | Reload/restore test proves no approval or setup execution state restored |
| B-12 | Diagnostic leakage from per-row failures | Use existing sanitized browser error handling; no raw provider response in logs | Redaction test / spy confirms no raw content emitted |

## 4. Security invariants

1. Provider and browser data never establishes trusted package identity or execution authority.
2. Only validated backend responses can move a row to READY.
3. Secondary-source candidates are informational only.
4. Review is not approval; no execution state exists in B.
5. Any edit invalidates review.
6. Single-item install behavior remains unchanged.
7. No new persistent data or diagnostics collection is introduced.

## 5. Verification plan

- Positive: multi-package and environment.prepare responses create separate proposal rows.
- Negative: malformed response, unknown fields, invalid types, empty names, oversized strings, and more than 20 rows fail closed.
- Discovery: each row is independently searched; ambiguous results require selection.
- Secondary sources: Scoop/npm rows cannot call exact discovery, proposal, approval, or worker endpoints.
- Review invalidation: change package, version, source candidate, architecture, scope, add/remove/exclude row; prior review state must disappear.
- Side-effect boundary: spy on proposal creation, TOTP challenge, approval, job creation, and worker dispatch; all call counts remain zero.
- Regression: existing single software install tests remain unchanged and pass.
- UX: keyboard operation, responsive mobile layout, accessible row labels/statuses, and Thai/English strings.
- CI: run every applicable local and GitHub Actions check for the exact HEAD, following `AGENTS.md` and its five-repair-attempt limit.

## 6. Residual risks

- Existing backend discovery currently supports WinGet as the only installable source; secondary source entries remain conditional and non-installable.
- Review-only frontend state is ephemeral and cannot survive reload. Persistence requires a separate design and approval.
- This phase does not solve dependency ordering or parent/child job orchestration; those remain P6-612-C.
