# Threat Model — AWF-C12-B Durable Workflow Run Store

- **Status:** Design baseline for the initial persistence/API slice; implementation and exact-head CI evidence pending.
- **Date:** 2026-12-19
- **Base commit:** 67024c98a72ca6ebcdd2f300c98ff65456510c06
- **Scope:** Owner-scoped creation and reading of durable Workflow Run / Node Run snapshots from an exact ACTIVE definition version.
- **Authority:** AWF-C03 v1.0, ADR-001–005 and ADR-007, C12-A PR #335.

## 1. Intended behavior and non-goals

A user-authenticated request may create a durable CREATED record only for an exact ACTIVE Workflow Definition version owned by that user. The store snapshots the complete validated graph and digest, creates separate Node Run identities in PENDING state, and appends one bounded creation event.

This slice does not queue or execute nodes, dispatch capabilities, invoke Jobs/Bundles/processes/installers, accept node input values, or perform machine-changing actions. It does not add AI tools for publish, activate or run. An AI-generated draft remains a draft until the user explicitly reviews and activates it.

## 2. Assets and security objectives

| Asset | Protection |
|---|---|
| Workflow Definition snapshot | Immutable canonical JSON, exact version and digest validation |
| Workflow Run / Node Run identity | Backend-generated opaque IDs; distinct from Job/Bundle IDs |
| Owner identity | Server-side authenticated principal only; every query owner-scoped |
| Run state | Strict enum, optimistic version field, DB constraints |
| Event history | Append-only, unique event IDs, contiguous sequence, bounded text/count |
| Local DB and sidecars | Existing platform secure-storage lease; fail closed |
| Existing Jobs/Bundles | Separate stores and APIs; no state or ID reuse |

## 3. Trust boundaries and data flow

Untrusted browser request → local API security middleware → authenticated session → server-derived owner ID → strict request model → existing Workflow Definition store → one SQLite IMMEDIATE transaction → ACTIVE-version check → canonical snapshot/digest validation → run/node/event inserts → protected DB lease verification → typed response.

The API accepts only definition ID/version and an idempotency key. It ignores no caller-supplied owner or state fields; unknown fields are rejected. The model/provider is not a trusted actor for run creation.

## 4. Threats and mitigations

| ID | Threat | Mitigation | Required evidence |
|---|---|---|---|
| T-01 | Caller forges owner identity | Owner from authenticated SessionPrincipal only; strict request forbids owner fields | Auth and forged-field API tests |
| T-02 | Cross-owner run enumeration | Owner-scoped composite key; missing and foreign resources both 404 | Foreign-owner read/create tests |
| T-03 | Draft or inactive workflow starts | ACTIVE status checked inside the same IMMEDIATE transaction as run insertion | Draft/inactive rejection and lifecycle race tests |
| T-04 | Definition version substitution | Exact definition ID/version/digest and full graph stored; immutable version FK | Version/digest/snapshot tests |
| T-05 | Retry creates duplicate run | Unique owner/idempotency key and canonical request digest; same request returns existing ID | Replay and changed-payload conflict tests |
| T-06 | Node Run aliases another resource | Backend-generated Node Run IDs; unique constraints and model identity validation | Run/node/job/bundle distinct-ID tests |
| T-07 | Event injection/reordering | Event sequence allocated transactionally; event IDs unique; bounded schema and DB constraints | Sequence, uniqueness and quota tests |
| T-08 | Storage corruption or schema downgrade | Strict JSON/model/digest validation; transactional migration; unknown future schema fails closed | Tamper and migration rollback tests |
| T-09 | Resource exhaustion | Per-owner run quota, graph node bounds, event count/message bounds, snapshot byte bounds | Quota and size-limit tests |
| T-10 | Operational data leaks secrets | Persist only graph contract and allowlisted event text; no prompts, secrets, outputs or raw logs | Schema/diff inspection and redaction tests |
| T-11 | Workflow runtime invokes PC side effects | This slice has no dispatcher, worker or capability-provider imports; only CREATED records | Spy proves Job/Bundle/provider call count remains zero |
| T-12 | DB path or sidecar protection unavailable | Existing secure-storage lease covers each connection; errors fail closed; no plaintext fallback | Existing native secure-storage CI |

## 5. Security invariants

1. A run can be created only by an authenticated owner for an exact ACTIVE definition version.
2. The ACTIVE check and run insert occur in one transaction.
3. Workflow Run and Node Run IDs are never Job or Bundle IDs.
4. Run snapshots preserve the full immutable graph and digest.
5. Initial run state is CREATED; every Node Run starts PENDING.
6. This slice has no queue, worker, executor, process launcher or capability dispatch.
7. AI output cannot publish, activate or start a workflow.
8. Event count and text are bounded; events contain no prompts, secrets or arbitrary logs.
9. Unsupported secure storage remains unavailable; no plaintext fallback.
10. Existing Job/Bundle stores and approval flows are untouched.

## 6. Residual risks and limits

- This is not an execution engine yet; CREATED does not mean queued, running or completed.
- Crash recovery, timeout, cancellation and UNKNOWN reconciliation are not implemented in this slice.
- macOS Workflow storage remains unavailable until C08-MAC (#314) delivers native Keychain protection.
- GitHub-hosted native CI does not prove physical Linux/macOS device acceptance.
- No independent security review is claimed.
