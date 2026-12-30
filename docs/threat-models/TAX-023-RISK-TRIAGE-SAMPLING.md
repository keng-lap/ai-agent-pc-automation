# Threat Model — TAX-023 Invoice Risk Triage and Sample Review

- **Status:** Draft for review; implementation evidence pending CI.
- **Author:** Implementation agent
- **Reviewer:** Not assigned; independent review not claimed.
- **Date:** 2026-12-30
- **Base commit:** PR #392 merge commit `37df98afc37f64fa2500c2c9b4b66878ca865239`
- **Scope:** Deterministic validation routing, SHA-256 spot sampling, durable review state, exception-first UI and draft report labels.
- **Applicable decisions:** TAX-023 #393; TAX-013 #367 / PR #392; AGENTS.md; Secure Development Standard; AI-Assisted Automatic Testing; TAX Source Data Contract v0.1.

## 1. Intended behavior and non-goals

Every discovered document is processed by the existing local invoice reader. Existing deterministic reader validation decides whether a result is eligible for operational spot sampling. Any unsupported, ambiguous, OCR-based, low-confidence, missing-core-field or validation-issue result remains in the human exception queue. Passing results are deterministically split into a 5% sample (minimum one per non-empty passing batch) and AUTO_CHECKED.

AUTO_CHECKED means only that the current deterministic extraction checks passed. It is not human verification, legal VAT eligibility, tax approval, statutory acceptance or filing authorization. SAMPLE_PENDING and NEEDS_REVIEW require an authenticated human action before being treated as human verified.

No new OCR provider, model download, external service, cloud data flow, tax eligibility rule, final statutory register, PP30 calculation, e-Filing or payment capability is introduced.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Original invoice bytes and SHA-256 | Defines immutable source identity | Read-only intake; no source mutation; no content in logs |
| OCR fields and provenance | Supports later human verification | Preserve raw values, page/source evidence and normalizer versions |
| Triage status and sample membership | Determines human-review workload | Backend-derived, deterministic and persisted with algorithm version |
| Reviewer identity and actions | Establishes human verification evidence | Authenticated owner identity; append-only events |
| Owner-scoped review history | Contains taxpayer document data | Existing protected local review database and server-side owner filtering |
| Draft report | May be used for downstream preparation | Label every unverified status; no final statutory output |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Local folder and file bytes | Untrusted | Files, names, content hashes | Existing scanner validates roots, paths and file types |
| Invoice reader | Trusted deterministic code; extracted content remains fallible | Extraction fields, issues, ReviewState | Reuse existing deterministic checks; no model-selected rules |
| Sampling function | Trusted deterministic code | Validated SHA-256 values → sample set | Exact SHA-256 validation; fixed algorithm version; no client-supplied selection |
| FastAPI backend | Trusted policy boundary | Scan and review actions | Authenticated owner; fail-closed local persistence |
| Browser UI | Untrusted presentation | Displays queue and actions | UI state never authorizes or changes backend triage |
| Review database | Protected local persistence | Immutable snapshots and append-only events | Existing platform storage lease, owner-scoped reads |
| XLSX draft export | User-visible output | Scan rows and status labels | Clearly marked draft; purchase/sales and PP30 remain unclassified |

## 4. Data-flow trace

Selected local folder → existing folder scanner → file bytes and SHA-256 → existing local reader → extraction evidence and deterministic validation → backend-only triage.

For a READY result, the backend gathers passing content digests for the current scan and applies the fixed SHA-256 sampling algorithm. A selected digest becomes SAMPLE_PENDING; other passing digests become AUTO_CHECKED. All non-READY results remain NEEDS_REVIEW. The backend persists the resulting status, rule/issue codes, sample rate and algorithm version inside the immutable review snapshot. The existing intake ledger records extraction completion/failure separately.

The authenticated review API reads snapshots by server-derived owner identity. Human actions append events; only an authenticated accept action changes a review item to HUMAN_VERIFIED. The frontend defaults to NEEDS_REVIEW and SAMPLE_PENDING and can reveal AUTO_CHECKED records on request.

The draft XLSX retains each record's explicit unverified state. It does not project any records into final purchase/sales statutory registers or calculate PP30 from unreviewed OCR.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | OCR confidence or parser output is mistaken for tax approval | A document appears readable | Incorrect data is treated as approved | Only existing deterministic READY status is eligible for sampling; AUTO_CHECKED remains explicitly unverified | TAX023-API-READY; TAX023-REPORT | Deterministic checks do not establish legal VAT eligibility |
| T-02 | Exception is silently moved out of human review | Missing/invalid/ambiguous field or unsupported document | Error may flow into downstream work | Every non-READY result remains NEEDS_REVIEW; no sample threshold can override it | TAX023-API-EXCEPTION | Coverage depends on existing reader rules |
| T-03 | Sampling changes on every rescan | Random sampling or mutable ordering | Reviewer workload is unpredictable | Sample membership is based on immutable content SHA-256 and a versioned deterministic threshold | TAX023-SAMPLE-STABLE | Minimum-one selection can change if batch composition changes |
| T-04 | Small batch has no sampled document | No digest falls below 5% threshold | No operational spot-check | Select lexicographically smallest passing digest when threshold selects none | TAX023-SAMPLE-MINIMUM | Operational sample is not statistical assurance |
| T-05 | Browser forges sample/approval status | Malicious or stale client | False status or review bypass | Backend computes sample membership and persists it; client status is display-only | TAX023-API-READY; TAX023-API-OWNER | Draft export is not a final tax artifact |
| T-06 | Process restart loses triage outcome | App restart or scan retry | Sample membership or queue state changes | Persist status and algorithm version in immutable protected review snapshot | TAX023-RESTART | Cross-database failure recovery remains a two-store operation |
| T-07 | Cross-owner reads or actions | Authenticated user supplies another attempt ID | Disclosure or tampering | Existing review store and APIs bind every operation to server-derived owner identity | Existing TAX013 owner tests | No tenant SaaS scope is added |
| T-08 | Duplicate documents are treated as new work | Same bytes in multiple paths | Duplicate review burden or double counting | Existing exact-content duplicate handling remains unchanged and is never auto-approved | Existing TAX013 duplicate tests | Semantic duplicates remain a human-review signal |
| T-09 | Large batch overwhelms review UI | Hundreds or thousands of files | Reviewer cannot find exceptions | Exception and sample states appear first; AUTO_CHECKED is hidden by default but can be shown | TAX023-UI-FILTER | UI/API list cap is 5,000 snapshots; pagination may be needed for larger tenants |
| T-10 | Audit history is overwritten | Correction or action retry | Loss of evidence | Existing immutable snapshots and append-only events remain in place | Existing TAX013 append-only tests | Storage compromise by the same local user is outside the current adapter threat model |

## 6. Security invariants

- A non-READY reader result MUST NOT be classified AUTO_CHECKED or SAMPLE_PENDING.
- A reader READY result MUST NOT be treated as human verified or tax approved.
- Sampling MUST be computed by the backend from validated content SHA-256 values; client input MUST NOT control sample membership.
- Unchanged content MUST retain deterministic sample membership for an unchanged passing batch.
- A non-empty passing batch MUST have at least one SAMPLE_PENDING item.
- Triage status and algorithm version MUST be persisted with the immutable OCR snapshot.
- Only an authenticated human accept action may produce HUMAN_VERIFIED.
- Existing owner scoping, immutable OCR evidence, append-only review events and fail-closed storage behavior MUST remain intact.
- Draft exports MUST label AUTO_CHECKED and SAMPLE_PENDING as unverified; they MUST NOT create final statutory registers or PP30 calculations.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Eligibility | Reuse existing InvoiceReader ReviewState.READY | Invent new tax-specific checks | Avoid weakening or silently changing existing parser rules |
| Sampling | Exact SHA-256 threshold at 5%, minimum one passing digest | Random per scan; OCR confidence-only sampling | Stable and reproducible across rescans |
| Persistence | Existing immutable review snapshot payload | New database or mutable status table | No new storage location or data flow |
| UI | Exception/sample-first with explicit Show all | Display every file as a review action | Reduce reviewer bottleneck without hiding audit evidence |
| Tax approval | No automatic tax approval | Treat AUTO_CHECKED as accepted | OCR validation cannot decide legal eligibility |

## 8. Verification plan

| Test ID | Type | Expected result | Evidence / runner |
|---|---|---|---|
| TAX023-SAMPLE-STABLE | Positive / determinism | Same hashes in any order produce the same sample | Core backend CI |
| TAX023-SAMPLE-MINIMUM | Boundary | 1–19 passing documents still select at least one | Core backend CI |
| TAX023-SAMPLE-1000 | Scale | 1,000 synthetic digests produce a bounded stable sample | Core backend CI |
| TAX023-API-READY | Positive | READY document becomes SAMPLE_PENDING or AUTO_CHECKED; snapshot persists algorithm metadata | Core backend CI |
| TAX023-API-EXCEPTION | Negative | Non-READY document stays NEEDS_REVIEW | Core backend CI |
| TAX023-RESTART | Persistence | Re-scan after first scan does not change persisted status | Core backend CI |
| TAX023-REPORT | Export | Sample/auto statuses appear explicitly; no unverified row enters a statutory register | Core backend CI |
| TAX023-UI-FILTER | UI | Exception/sample queue is default; Show all reveals AUTO_CHECKED | Frontend unit and desktop/mobile E2E |
| TAX013-WINDOWS | Native platform | Protected review DB and owner-bound actions still pass | Windows Process Containment CI |

## 9. Privacy, logging, and retention

No new data destination, provider, cloud flow, credential, backup, sync or retention behavior is introduced. OCR field values remain in the existing protected local review database; the metadata-only intake ledger remains unchanged. Triage persists only the status/reason codes and algorithm metadata inside the existing immutable review snapshot. No invoice bytes, extracted values or tax identifiers are added to logs.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Revisit trigger |
|---|---|---|---|---|
| Existing deterministic reader rules may not detect every business/legal anomaly | High / known | Unknown or uncertain signals remain human review; practitioner validation remains separate | Product Owner / practitioner | Before production tax use |
| 5% sample is operational spot-checking, not statistical assurance | Medium / known | Clearly label as operational sampling; do not claim audit coverage | Product Owner | Before setting formal QA policy |
| More than 5,000 stored snapshots may require pagination | Medium / known | Exception-first ordering and bounded list | Product Owner | When batch/history exceeds 5,000 |
| Local same-user process compromise | Medium / known | Existing protected local storage and owner-bound API | Security owner | Before real taxpayer data |

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases documented
- [x] Security invariants are testable
- [x] Positive, negative, boundary and restart tests are defined
- [x] Platform-specific evidence is identified
- [x] Residual risks and approvals are explicit
- **Disposition:** DRAFT — implementation and CI evidence pending; independent review not claimed.
- **Reviewer rationale:** No independent reviewer has assessed this implementation. The Product Owner's authorization covers this bounded triage behavior only.
