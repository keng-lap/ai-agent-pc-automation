# TAX-019 — Offline Thai-English OCR Benchmark

- Status: Partial evidence / deployment decision blocked
- Date: 2026-12-25
- Scope: synthetic-only, local CPU OCR; no real taxpayer documents
- Related: TAX-009 #358, TAX-018 #373, Tax Epic #348
- Reproducible run: https://github.com/keng-lap/ai-agent-pc-automation/actions/runs/51580870891

## Executive decision

Keep **PaddleOCR 3.8.0 PP-OCRv5-th** as the provisional OCR candidate for isolated local experiments, and **Tesseract 5.5.0 tha+eng** as a lightweight comparison baseline. This is not a final engine selection for Windows deployment or production. The existing evidence is too narrow to establish performance on real Thai accounting documents, offline Windows packaging, memory limits, or complex page layouts.

The reader pipeline must continue to extract embedded PDF text first. OCR is only a fallback for scanned or low-text pages. Every OCR-derived document remains NEEDS_REVIEW; no confidence threshold may automatically approve a tax document or input VAT treatment.

## Reproduced benchmark evidence

The final corrected benchmark ran on an Ubuntu GitHub-hosted CPU runner, Python 3.12, using 40 generated PNGs (10 each for full tax invoices, simplified tax invoices, debit notes and credit notes). Thai text used Noto Sans Thai; Latin/numeric text used DejaVu Sans. Both engines processed the same generated images.

| Metric | PaddleOCR 3.8.0 PP-OCRv5-th | Tesseract 5.5.0 tha+eng |
|---|---:|---:|
| Document-kind accuracy | 97.5% | 80.0% |
| Complete-record accuracy | 97.5% | 25.0% |
| CER | 0.0143% | 5.6021% |
| Mean latency / page | 5.497 s | 0.442 s |
| P95 latency / page | 6.353 s | 0.515 s |
| Human-review rate | 100% | 100% |
| Failed fixtures | 0 / 40 | 0 / 40 |

CER is transcribed from the successful run's raw metric (PaddleOCR 0.0001432767; Tesseract 0.0560212050). The earlier POC document's PaddleOCR CER of 1.43% was a decimal-to-percent reporting error and is corrected in this change.

### Field exact match

| Field | PaddleOCR | Tesseract |
|---|---:|---:|
| Document number | 40/40 (100%) | 22/40 (55%) |
| Issue date | 40/40 (100%) | 39/40 (97.5%) |
| Issuer tax ID | 40/40 (100%) | 35/40 (87.5%) |
| Issuer name | 40/40 (100%) | 39/40 (97.5%) |
| Issuer branch | 40/40 (100%) | 40/40 (100%) |
| Recipient tax ID | 40/40 (100%) | 36/40 (90%) |
| Recipient name | 40/40 (100%) | 37/40 (92.5%) |
| Taxable base | 40/40 (100%) | 37/40 (92.5%) |
| VAT amount | 40/40 (100%) | 40/40 (100%) |
| Total amount | 40/40 (100%) | 27/40 (67.5%) |

Currency is not part of the benchmark's expected-field list and has no measured accuracy result. Aggregate field results do not yet include a reliable per-document-class breakdown; the benchmark runner is being extended to emit that breakdown for the next run.

### Interpretation

- PaddleOCR had higher accuracy on this controlled fixture set, but its mean latency was about 12.4 times Tesseract's.
- Tesseract is a useful low-footprint baseline, but its document-number and total-amount errors make it unsuitable as a sole extraction path for this current reader.
- The 100% OCR review rate is a policy requirement, not an engine performance score.
- These values measure OCR plus the current label-based field extractor. CER measures transcription separately; complete-record accuracy also depends on document classification and field normalization.

## Fixture coverage actually exercised

- Four document labels: full, simplified, debit and credit.
- Thai labels, Thai/Latin mixed text, IDs, dates and decimal amounts.
- Resolution reduction on a subset, mild blur on a subset, and small rotations/skew.
- Same synthetic template family and mostly identical field layout across all four classes.

The current fixture generator does **not** yet represent real tables/column alignment, stamps, handwriting, photographs, shadows, severe skew, faded thermal print, multiple pages, variable vendor layouts, or a broad distribution of scan resolutions. The four document classes are represented mainly by title and note-reference differences; this is not broad layout coverage.

## Native PDF text route

The architecture remains: native embedded-text extraction first (pypdf), then local page rendering and OCR only for scanned/low-text pages. The OCR benchmark above uses generated images and therefore does **not** measure native PDF extraction accuracy, text-map/font failures, PDF page throughput, or the native-text-versus-OCR routing threshold. A separate paired PDF corpus and route-selection benchmark is required before this part of TAX-019 can be accepted.

## Runtime, packaging and deployment evidence

| Dimension | Current evidence | Status |
|---|---|---|
| CPU inference | Ubuntu hosted CPU runner; Paddle uses 2 CPU threads | Measured, one environment |
| Windows compatibility | No Windows run | NOT VERIFIED |
| Offline operation | Model-source check disabled in CI; model provisioning still occurs during runner setup | Runtime no-egress guarantee NOT VERIFIED |
| Peak RAM / RSS | Not captured per engine | NOT MEASURED |
| Model/package footprint | No installed-size or model-cache size inventory | NOT MEASURED |
| Cold start | Not separated from first inference/model initialization | NOT MEASURED |
| Multi-page throughput | Single-page image fixtures only | NOT MEASURED |
| License | POC records PaddleOCR/PaddlePaddle and Tesseract as Apache-2.0; verify exact transitive dependency notices before distribution | Review required |
| Maintenance | Version-pinned POC dependencies; upgrade/regression policy not yet validated | OPEN |

No OCR package or model dependency is added to the main backend by this research report. The existing OCR adapter remains injected and isolated. Model files must be pre-provisioned; runtime model downloads and external APIs remain prohibited.

## Changes in this TAX-019 increment

1. Extend benchmark output with per-document-class and per-field accuracy, so the next identical run exposes class-specific failures instead of hiding them in one aggregate.
2. Remove sample OCR text from Actions logs. The benchmark emits aggregate JSON and sanitized fixture IDs/error types only.
3. Correct the POC CER percentage and remove the unsupported claim that currency accuracy was measured.
4. Allow the synthetic benchmark workflow to run on the TAX-019 branch.

## Remaining acceptance gates

- [ ] Run the enhanced benchmark on the same synthetic baseline and inspect per-class field metrics.
- [ ] Add controlled fixture families for tables/amount columns, stamps, low-resolution/faded scans, severe skew and multi-page PDFs.
- [ ] Benchmark native-text PDFs separately from scanned PDFs and verify routing behavior.
- [ ] Measure Windows CPU compatibility, offline model-cache behavior with network egress disabled, cold start, peak RSS, package size and multi-page throughput.
- [ ] Review exact direct/transitive license notices and model redistribution terms before packaging.
- [ ] Keep all OCR outputs in human review; obtain practitioner validation before any real-data pilot.

## Safety and decision boundary

All benchmark inputs are generated synthetic fixtures. Do not upload user invoices, customer documents or taxpayer data to CI. No cloud OCR/LLM, paid service, external document processor, production deployment or real-data processing is authorized by this card. Do not mark PaddleOCR or Tesseract production-ready from this benchmark.

