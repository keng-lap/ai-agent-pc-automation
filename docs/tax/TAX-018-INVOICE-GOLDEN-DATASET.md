# TAX-018 — Synthetic Thai VAT Invoice Golden Dataset

- Version: 1.0.0
- Data classification: synthetic only; no taxpayer/customer source documents.
- Purpose: deterministic regression oracle for field-level invoice extraction and review routing.
- Owner: TAX-018 / #373.

## Dataset contract

The versioned JSON fixture file `tests/backend/fixtures/tax_invoice_golden_v1.json` is the source of truth. Each case records a stable ID, document class, layout family, synthetic source text, expected normalized field values, expected validation issue codes, and expected review state.

Coverage in v1:
- Full, simplified, debit-note and credit-note document classes.
- Thai labels, English labels, Thai digits, OCR-inserted spaces and mixed-language values.
- Buddhist Era date normalization, issuer/recipient identifiers and branch normalization.
- Original-document references for debit/credit notes.
- Arithmetic mismatch, invalid tax identifier and impossible calendar date.

## Measurement rules

- Field exact match = normalized extracted value equals the fixture's expected normalized value; missing, extra-conflicting or invalid values are not counted as a match.
- Report field accuracy by field and document class; do not hide low-frequency failures inside a single aggregate.
- Complete-record accuracy = all expected fields for a case match and its class/review routing are correct.
- Validation accuracy = expected issue codes and review state match exactly.
- Provenance completeness is tracked separately: each extracted field must retain source text, page number and reader version; OCR cases additionally require polygon where the OCR provider supplies one.
- OCR-derived documents must remain in human review regardless of confidence.
- Synthetic fixture success is regression evidence only, not proof of production accuracy or legal/tax eligibility.

## Change policy

- Add cases for every discovered layout or regression; never rewrite expected values merely to make tests pass.
- Keep fixture IDs stable. Version the file when its schema or normalization oracle changes.
- User-provided invoice samples are reserved for final joint acceptance and must never be committed to the repository or CI.
- Do not add real taxpayer data, cloud OCR/LLM calls, network model downloads or paid services.
