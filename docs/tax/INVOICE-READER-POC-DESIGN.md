# Thai VAT Invoice Reader — Isolated POC Design

- Status: Implementation baseline for TAX-009; synthetic fixtures only.
- Version: 0.1.0
- Date: 2026-12-24
- Parent: TAX-009 #358
- Contract: TAX Source Data Contract v0.1
- Boundary: Not wired to API routes, upload endpoints, Workflow Studio, persistence, cloud storage or PP30 calculations.

## 1. Engine evaluation and disposition

| Component | Candidate | License / cost | Thai + English | Local/offline | Disposition |
|---|---|---|---|---|---|
| Native PDF text | pypdf | BSD-3-Clause; free | Depends on embedded font/text map | In-process | Use native text first |
| PDF rendering | pypdfium2 / PDFium | Apache-2.0 wrapper; PDFium BSD-style | N/A | Local rendering | Optional adapter |
| OCR candidate | PaddleOCR PP-OCRv5 th | Apache-2.0 | Official model supports Thai, English and numbers | Local inference | Preferred benchmark candidate; not quality-approved |
| OCR baseline | Tesseract 5 with tha + eng data | Apache-2.0 | Official Thai and English traineddata | Local executable | Required benchmark baseline |
| Not selected | PyMuPDF | AGPL-3.0 or commercial | N/A | Local | Excluded pending licensing decision |

PaddleOCR is the first benchmark candidate because its official PP-OCRv5 multilingual documentation lists the Thai model as supporting Thai, English and numbers, and reports 82.68% on its corresponding benchmark dataset. This is not a Thai tax-invoice accuracy claim. PaddleOCR 3.8 defaults to PP-OCRv6, whose supported-language table does not include Thai; initialization must explicitly set lang=th and ocr_version=PP-OCRv5. CPU inference is documented, but package/model footprint and Windows 11 compatibility must be measured.

Tesseract remains the comparison baseline: its official project is Apache-2.0 and distributes Thai and English language data. Actual field accuracy on Thai VAT layouts is unmeasured.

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
9. Run structural and arithmetic checks; uncertain values require human review.
10. Append reviewer corrections without overwriting source evidence.
11. Process batch items independently; exact content hashes produce duplicate candidates.

## 3. POC implementation

The isolated agent_backend.tax_invoice_reader package provides:
- Optional pypdf native-text adapter.
- Optional pypdfium2 local PDF renderer.
- PaddleOCR 3.x adapter around an already-initialized local predictor; image decoding and model provisioning are caller-injected. Use PaddleOCR(lang=th, ocr_version=PP-OCRv5, device=cpu) with pre-provisioned local models. No model download or network client is created by the adapter.
- First-pass document classification and labeled-field extraction; Thai legal-name normalization removes OCR-inserted whitespace while raw source text remains preserved.
- Thai-digit normalization and Decimal arithmetic checks.
- Field provenance: file hash, page, OCR polygon when supplied, raw/normalized value, confidence and reader version.
- Immutable source fields and append-only review events.
- Per-file batch states and exact-hash duplicate candidates.

This is a proof-of-concept foundation, not a production reader. Arbitrary invoice layouts, durable review/batch storage, malware scanning, reviewer UI and legal decisions are out of scope.

## 4. Benchmark plan and acceptance gate

Use at least 40 synthetic non-identifying fixtures: full-form Thai and bilingual invoices, simplified invoices, debit/credit notes, mixed fonts, low-resolution scans, rotation, skew, stamps, faint print and multi-page PDFs.

Measure PaddleOCR and Tesseract separately:
- CER/WER.
- Exact match for tax ID, branch, invoice number, date, taxable base, VAT and total.
- Field precision/recall, confidence calibration and polygon localization.
- Page throughput, cold start, peak RSS and package/model footprint.
- Windows 11 CPU-only and Linux CPU-only compatibility.
- Offline model-cache behavior with network egress disabled.

Release gates (not yet measured):
- Critical numeric fields are exact after human review; no incorrect tax ID or amount is silently accepted.
- Each field traces to page/source text; OCR fields include a polygon when supplied.
- Low-confidence, unknown and invalid results enter review.
- Malformed, oversized, encrypted, unsupported and page-limit inputs fail safely.
- No document bytes or extracted text leave the local process.
- Retries/duplicates cannot double-count.
- Practitioner validates document variants and corrections before real-data use.

## 5. Security/privacy boundary

Synthetic fixtures only. No cloud API, external OCR, LLM, analytics, customer data or third-party upload. No model downloads at runtime; provision model files explicitly and run with egress disabled. Never log document bytes, OCR text, tax IDs, invoice numbers or amounts. No API, database, desktop Agent or local PC machine-changing integration.

Before production, isolate parsers/OCR in a constrained worker with CPU, memory, page, pixel, time and concurrency limits; malware scanning; safe temporary-file handling; tenant-scoped storage/authorization; retention/deletion; and practitioner validation.

## 6. Benchmark fixture correction

The first benchmark run (Actions run 51575468176) is **invalid for OCR engine selection**. Its synthetic renderer used Noto Sans Thai alone; that font subset does not contain ASCII digits/Latin glyphs, so invoice numbers, dates, tax IDs and amounts rendered as missing-glyph boxes before OCR. The initial 0% exact-field results and CER/latency comparison must not be used as engine quality evidence.

The fixture generator now renders Thai text with Noto Sans Thai and ASCII/numeric runs with DejaVu Sans. A fresh 40-document benchmark is required before comparing engines. The first debug run also exposed this fixture defect; its OCR output is synthetic-only and was not uploaded as an artifact.

## 7. Limitations / next work

- Tests use fake PDF/OCR adapters. Actual PaddleOCR/Tesseract engine installation and benchmark are NOT VERIFIED.
- The first-pass extractor is label-based and needs broader golden fixtures and varied layouts.
- Native PDF provenance currently guarantees page and source text, not character-level coordinates.
- Optional package compatibility, model size and Windows CPU performance are not measured.
- TAX-003 contract approval, TAX-002 cloud-processing decisions and practitioner validation remain separate gates.
