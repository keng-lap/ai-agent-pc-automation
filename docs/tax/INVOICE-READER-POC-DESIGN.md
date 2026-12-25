# Thai VAT Invoice Reader — Isolated POC Design

- Status: Implementation baseline for TAX-009; synthetic fixtures only.
- Version: 0.2.0
- Date: 2026-12-24
- Parent: TAX-009 #358
- Contract: TAX Source Data Contract v0.1
- Boundary: Not wired to API routes, upload endpoints, Workflow Studio, persistence, cloud storage or PP30 calculations.

## 1. Engine evaluation and disposition

| Component | Candidate | License / cost | Thai + English | Local/offline | Disposition |
|---|---|---|---|---|---|
| Native PDF text | pypdf | BSD-3-Clause; free | Depends on embedded font/text map | In-process | Use native text first |
| PDF rendering | pypdfium2 / PDFium | Apache-2.0 wrapper; PDFium BSD-style | N/A | Local rendering | Optional adapter |
| OCR primary POC | PaddleOCR 3.8.0 PP-OCRv5 th | Apache-2.0; free | Thai, English and numbers | Local CPU inference | Selected as POC primary based on 40 synthetic fixtures; not production-approved |
| OCR baseline | Tesseract 5 with tha + eng data | Apache-2.0 | Official Thai and English traineddata | Local executable | Required benchmark baseline |
| Not selected | PyMuPDF | AGPL-3.0 or commercial | N/A | Local | Excluded pending licensing decision |

PaddleOCR 3.8.0 with PP-OCRv5 Thai is selected as the primary engine for this isolated POC. The official PP-OCRv5 multilingual documentation lists Thai, English and numbers; PaddleOCR 3.8 defaults to PP-OCRv6, so initialization explicitly sets lang=th and ocr_version=PP-OCRv5. The measured results below are from a controlled synthetic layout only and do not establish production accuracy. Tesseract 5.5.0 remains the baseline comparator, not the primary engine.

pypdf is BSD-3-Clause and extracts embedded PDF text; it does not render scanned pages. PyMuPDF is excluded because AGPL/commercial licensing needs a separate decision.

## 2. Pipeline

1. Validate non-empty bytes, allowlisted media type/extension and configured size.
2. Compute SHA-256; preserve original bytes unchanged at the caller boundary.
3. Extract native PDF text first; use OCR only for scanned/low-text pages.
4. Render scanned PDF pages locally and invoke an injected local OCR provider.
5. Use the same OCR provider for image files.
6. Classify full, simplified, debit, credit or unknown document.
7. Extract candidate fields with source text, page and polygon where available.
8. Preserve raw and normalized values separately.
9. Run structural and arithmetic checks; every OCR-derived document enters NEEDS_REVIEW, even when OCR confidence is high. No OCR result is silently promoted to READY.
10. Append reviewer corrections without overwriting source evidence.
11. Process batch items independently; exact content hashes produce duplicate candidates.

## 3. POC implementation

The isolated agent_backend.tax_invoice_reader package provides:
- Optional pypdf native-text adapter.
- Optional pypdfium2 local PDF renderer.
- PaddleOCR 3.x adapter around an already-initialized local predictor; image decoding and model provisioning are caller-injected. Use PaddleOCR(lang=th, ocr_version=PP-OCRv5, device=cpu) with pre-provisioned local models. No model download or network client is created by the adapter.
- First-pass document classification and labeled-field extraction; Thai OCR normalization handles NFC/sara-am composition and common OCR variants while preserving original source text.
- Thai-digit normalization and Decimal arithmetic checks.
- Field provenance: file hash, page, OCR polygon when supplied, raw/normalized value, confidence and reader version.
- Immutable source fields and append-only review events.
- Per-file batch states and exact-hash duplicate candidates.

This is a proof-of-concept foundation, not a production reader. Arbitrary invoice layouts, durable review/batch storage, malware scanning, reviewer UI and legal decisions are out of scope.

## 4. Benchmark results and acceptance gate

A reproducible benchmark was run on 40 synthetic Thai VAT invoice images (10 each: full tax invoice, simplified tax invoice, debit note and credit note) on an Ubuntu CPU GitHub-hosted runner. The corrected renderer uses Noto Sans Thai for Thai runs and DejaVu Sans for ASCII/Latin/numeric runs. The report emits aggregate, per-document-class and per-field metrics; it does not retain or publish OCR text.

Baseline run: https://github.com/keng-lap/ai-agent-pc-automation/actions/runs/51580870891
Enhanced per-class run: https://github.com/keng-lap/ai-agent-pc-automation/actions/runs/51818265239

### Engine comparison

| Metric | PaddleOCR 3.8.0 PP-OCRv5-th | Tesseract 5.5.0 tha+eng |
|---|---:|---:|
| Document-kind accuracy | 97.5% | 80.0% |
| Complete-record accuracy | 97.5% | 25.0% |
| Character error rate (CER) | 0.0143% | 5.60% |
| Mean latency / page | 5.50 s | 0.44 s |
| P95 latency / page | 6.35 s | 0.51 s |
| Human-review rate | 100% | 100% |
| Failed fixtures | 0 | 0 |

PaddleOCR exact field match was 100% on this fixture set for all ten fields measured by the benchmark: document number, issue date, issuer tax ID/name/branch, recipient tax ID/name, taxable base, VAT amount and total amount. Currency is not included in the benchmark's EXPECTED_FIELDS and therefore has no measured accuracy result. Its complete-record accuracy was 97.5% because one document-kind classification was incorrect.

Tesseract was faster but materially less accurate: document number 55%, issuer tax ID 87.5%, recipient tax ID 90%, taxable base 92.5%, total 67.5%, and complete-record accuracy 25%. It remains a comparison baseline, not the POC primary engine.

**POC decision:** use PaddleOCR 3.8.0 PP-OCRv5-th as the primary local CPU OCR adapter for the next isolated integration step. Keep Tesseract only as a benchmark baseline. This is not approval for real taxpayer documents or production use.

All OCR-derived documents are forced to NEEDS_REVIEW by policy. The 100% review rate is intentional: even a high-confidence OCR result must be checked by a person before it can enter a VAT register.

### Benchmark limitations

- The 40 documents are synthetic and generated from a controlled template with limited layout variation; this is not a representative sample of Thai market invoices.
- Only Ubuntu CPU execution was measured. Windows desktop OCR, deployment footprint, cold-start/model-cache behavior with network egress disabled, peak memory and multi-page throughput remain unverified.
- Exact field match is measured against synthetic ground truth. It does not measure legal validity, input VAT eligibility or practitioner acceptance.
- Broader layouts, vendor typography, photos, stamps, skew, faded print and real-world page segmentation require additional synthetic and practitioner-reviewed fixtures before real-data use.
## 5. Security/privacy boundary

Synthetic fixtures only. No cloud API, external OCR, LLM, analytics, customer data or third-party upload. No model downloads at runtime; provision model files explicitly and run with egress disabled. Never log document bytes, OCR text, tax IDs, invoice numbers or amounts. No API, database, desktop Agent or local PC machine-changing integration.

Before production, isolate parsers/OCR in a constrained worker with CPU, memory, page, pixel, time and concurrency limits; malware scanning; safe temporary-file handling; tenant-scoped storage/authorization; retention/deletion; and practitioner validation.

## 6. Benchmark fixture correction and superseded runs

The first benchmark run (Actions run 51575468176) is **invalid for OCR engine selection**. Its synthetic renderer used Noto Sans Thai alone; that font subset does not contain ASCII digits/Latin glyphs, so invoice numbers, dates, tax IDs and amounts rendered as missing-glyph boxes before OCR.

The second corrected-font run (51578070050) fixed glyph rendering but still had a ground-truth normalization mismatch for legal names and did not yet enforce the final OCR review policy. Its complete-record/name metrics are superseded.

The final run (51580870891) uses the corrected Thai/Latin font fallback, normalized expected legal names, Thai OCR Unicode normalization, full document-number label matching and mandatory OCR human review. Only this final run is used for the POC engine decision.
## 7. Limitations / next work

- Unit tests use fake PDF/OCR adapters; the final engine benchmark uses actual local PaddleOCR and Tesseract CPU inference on synthetic images.
- The first-pass extractor is label-based and still needs broader golden fixtures and varied layouts.
- Native PDF provenance currently guarantees page and source text, not character-level coordinates.
- Windows CPU runtime, package/model footprint, cold start, offline model-cache behavior and peak RSS are not measured.
- No API, upload endpoint, Workflow Studio node, database, cloud storage or Local PC Automation integration is included.
- TAX-003 contract approval, TAX-002 cloud-processing decisions and practitioner validation remain separate gates.


## 8. TAX-020 provenance and normalization contract

The reader result carries a versioned schema identifier, reader version, normalizer version and timezone-aware UTC processing timestamp. Each extracted field keeps its raw value unchanged alongside the normalized candidate, field-specific confidence, exact source line, page/polygon location where available, and the reader/normalizer versions used. Reviewer corrections remain append-only events and do not mutate extracted source evidence.

Normalization is deterministic and emits stable reason codes instead of silently coercing invalid values. Current safeguards include:
- Thai digits are converted only in the normalized candidate; raw text remains intact.
- Dates with an ambiguous day/month ordering are not normalized and require review. Unsupported year widths and invalid calendar dates produce explicit reasons.
- Monetary values accept only plain decimal notation with optional valid thousands separators and at most two decimal places; Decimal is used for exact arithmetic.
- Tax IDs retain the existing 13-digit and checksum validation; branch codes must be recognized explicitly.
- Unsupported currency/rate formats remain unnormalized and require review.
- OCR-derived documents remain NEEDS_REVIEW irrespective of confidence.

The processing timestamp is operational provenance, not an input to normalized-value calculation. Replay stability is asserted for identical source bytes, reader/normalizer versions and controlled extraction adapters. A future durable snapshot store must persist these version identifiers with the original source hash and append-only reviewer events.

This implementation is still a technical safeguard, not a legal determination. It does not decide invoice validity, input VAT eligibility or deductibility; unresolved values require a human reviewer.
