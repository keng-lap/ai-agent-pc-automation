# Threat Model — TAX-009 Thai VAT Invoice Reader POC

- Status: Draft for review; synthetic-data POC only.
- Author: Implementation agent
- Date: 2026-12-24
- Base commit: 267ccf6cef19126900b411613d0511a77938e8c3
- Scope: Isolated parsing/OCR adapter and batch orchestration; no API, persistence, cloud, real data or local machine action.
- Decisions: AGENTS.md; TAX-009 #358; TAX Cloud SaaS ADR-001; TAX Source Data Contract v0.1.

## 1. Intended behavior / non-goals

Read synthetic PDF/image bytes; select native PDF text or injected local OCR; classify document type; extract first-pass labeled fields with provenance; validate arithmetic; append reviewer corrections; process batch items independently with exact-content duplicate detection.

No network access, external OCR/LLM, cloud storage, API route, database, real taxpayer document, tax eligibility decision, filing/payment or desktop Agent integration.

## 2. Assets

| Asset | Protection |
|---|---|
| Original source bytes | Immutable at reader boundary; SHA-256 identity; never logged |
| Extracted identifiers and amounts | In-process only; never sent externally |
| Provenance and corrections | Raw value preserved; append-only correction bound to source file |
| Batch identity | Stable hash; duplicate is not a second extraction |
| Parser/OCR runtime | Byte/page limits; no automatic model download |

## 3. Actors and trust boundaries

| Actor | Trust | Control |
|---|---|---|
| Caller | Untrusted | MIME/extension, byte-size and empty-input validation |
| PDF/image parser | Complex untrusted input | Optional local adapters, page bounds; production needs process isolation |
| OCR model | Local but fallible | Injected provider, confidence/provenance and human review |
| Reviewer | Authenticated human in future integration | Append-only event bound to file/field; reviewer and reason required |
| Batch coordinator | Trusted orchestration | Per-file error handling and exact-hash duplicate detection |

## 4. Data flow

Caller bytes → validation → SHA-256 → native PDF text OR local page rendering + local OCR → classification → field candidates/page/polygon/source text/confidence → structural checks → ready/review/unsupported → append-only correction.

No request leaves the process. No persistence is introduced.

## 5. Threats and mitigations

| ID | Threat | Mitigation | Residual |
|---|---|---|---|
| T-01 | Oversized input exhausts memory | Byte and PDF page limits | Pixel/decompression/time/process limits still required |
| T-02 | Malformed/encrypted PDF | Strict pypdf parsing; encrypted rejection | Parser isolation required before real data |
| T-03 | Scanned PDF silently skips OCR | Missing renderer/provider causes explicit failure | Covered by path test |
| T-04 | OCR error accepted | Preserve confidence; low confidence requires review | Actual confidence calibration unmeasured |
| T-05 | Arithmetic mismatch hidden | Decimal reconciliation; no silent correction | Covered by mismatch test |
| T-06 | Duplicate batch file double-counted | SHA-256 duplicate candidate | Cross-batch persistent idempotency not implemented |
| T-07 | Reviewer changes another file | Event bound to exact source file and extracted field | Covered by negative test |
| T-08 | OCR provider exfiltrates content | Injected local adapter only; no network client/model download | Supply-chain and runtime isolation remain |
| T-09 | Layout confuses regex extraction | Labeled extraction; missing/invalid fields require review | Broader golden layouts required |

## 6. Security invariants

- Input bytes are not modified or written to logs.
- Unsupported, empty, oversized and page-limit inputs are rejected.
- Scanned content never returns a successful empty result when OCR is unavailable.
- Low-confidence OCR always requires review.
- Source raw values are immutable; correction appends a separate event.
- A correction cannot target another file or a field not extracted from that file.
- Duplicate bytes in a batch become a duplicate candidate, not a second extraction.
- One failed file cannot stop later independent files.
- No outbound processing call, model auto-download, cloud write or desktop side effect exists.

## 7. Test plan

| Test | Type | Expected |
|---|---|---|
| Native text PDF | Positive | Extract values with page provenance |
| Scanned PDF | Positive | Invoke local renderer/OCR; retain polygons |
| Thai digits | Boundary | Preserve raw and normalize separately |
| Full/simplified/debit/credit | Positive | Correct classification |
| Low-confidence OCR | Negative | needs_review |
| Arithmetic mismatch | Negative | Issue recorded; no silent correction |
| Oversized/unsupported input | Negative | Reject before parser/OCR |
| Bad file in batch | Failure isolation | Continue with next file |
| Duplicate bytes | Idempotency | Duplicate candidate |
| Cross-file correction | Negative | Reject without appending event |

## 8. Privacy and retention

No persistence or retention is introduced. Output remains in caller memory. Real taxpayer data is prohibited. Production requires separately approved storage, tenant isolation, retention/deletion, legal hold, audit and privacy design.

## 9. Residual risks / decisions

Parser/OCR isolation and full resource limits are incomplete. Engine accuracy/performance are not measured. Offline model initialization is not proven. TAX-003 approval, TAX-002 threat/data-flow review and practitioner validation remain pending. Real data and production are not authorized.

## 10. Review disposition

- [ ] Scope and decisions reconciled
- [ ] Threats and negative tests covered
- [ ] Security invariants are testable
- Disposition: DRAFT — independent review not claimed.
