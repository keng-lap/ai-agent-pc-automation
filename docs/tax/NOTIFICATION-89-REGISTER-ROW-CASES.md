# Notification No. 89 — Register Row Rules and Synthetic Acceptance Cases

- **Status:** Regulatory implementation research; not practitioner-approved.
- **Prepared:** 2026-12-26
- **Primary source:** Revenue Department, Director-General Notification on VAT No. 89 (consolidated page): https://www.rd.go.th/3374.html
- **Related:** Revenue Code sections 87 and 87/3: https://www.rd.go.th/5209.html
- **Fixture:** `tests/backend/fixtures/tax_vat_register_golden_v1.json`
- **Boundary:** Synthetic data only. This is not an implementation schema, tax opinion, or authorization to run live tax calculations.

## 1. Required reporting partitions

| Partition key | Rule |
|---|---|
| Tenant / taxpayer / VAT registration | Never aggregate across owner or taxpayer boundaries. |
| Establishment | Keep sales, purchase and (where applicable) goods/raw-material reports per establishment. This remains true even when RD has approved combined VAT filing (Notification 89 clause 5). |
| Tax period | Keep the period assignment explicit and versioned. Upload date is not the tax point or purchase receipt date. |
| Register type | Sales and purchase registers are distinct projections. |
| Source document | Keep one immutable source identity and evidence trail; a register row is not the source document itself. |
| Note relationship | Debit/credit notes are independent source documents and independent register rows, linked to the original invoice when known. |

A consolidated delivery bundle may include several establishment-specific register partitions. It must not flatten their statutory rows or lose the establishment key.

## 2. Sales VAT report — clause 7

### 2.1 Full-form tax invoices

- Default: one sales-register row per full-form tax invoice when VAT liability arises.
- Entry timing: within three working days from the date shown on the invoice under clause 7(1).
- Narrow daily-summary exception: where at least **100 full-form tax invoices are issued in one day at one establishment** and a qualifying daily sales summary is maintained, the registrant may enter the daily total instead of each invoice.
- The daily summary must retain at least date, invoice number/book or machine number where applicable, buyer name, taxable value and VAT separately. A non-standard summary layout requires RD approval.
- The exception is establishment-specific. Do not pool invoices across branches to reach 100.
- Preserve all individual invoice evidence and the list of source document IDs behind a summary row. The daily summary is an allowed register projection, not permission to discard invoices.
- At 99 invoices, or at 100 without the required daily summary, retain per-invoice register rows.

### 2.2 Simplified tax invoices and specified non-full-form cases

Clause 7(2) allows daily aggregate entries for qualifying simplified tax invoices and specified non-full-form documents, subject to its conditions. This is a separate rule path; do not apply the 100-invoice threshold from clause 7(1) as a blanket condition or reuse the full-form exception logic.

The applicable daily aggregate must keep the total taxable value and VAT separate and preserve the invoice number range/book reference where required. Special retail, POS, petroleum and replacement full-form invoice cases in clauses 7(3)–(5) have distinct conditions and must remain separate rule variants or manual-review cases until practitioner-approved.

### 2.3 Debit notes and credit notes

- Clause 7(10): record each debit note and each credit note as a separate sales-register entry.
- Entry timing: within three working days from the date stated on the note.
- A separate notes-only sales register is permitted.
- Retain note type, note number/date, taxable value, VAT, reason, issuer/recipient identity and establishment, plus a link to the original invoice where present.
- Never overwrite the original invoice row. Keep note amount, tax effect direction and original reference as distinct fields.
- The fixture preserves source amounts as positive magnitudes. Net tax effect/sign and legal validity must be determined by a separately approved rule and reviewer; this fixture does not decide the taxpayer's legal entitlement.

## 3. Purchase VAT report — clause 8

### 3.1 Full-form invoices and supporting receipts

- Keep qualifying purchase documents separated by tax month and order them by the sequence in which the registrant received them.
- Record full-form purchase invoices individually. The invoice date shown in the report remains the date printed on the invoice, but row order is based on receipt sequence, not invoice date.
- Entry timing: within three working days after receipt of the invoice.
- Record the actual receipt date, receipt sequence/control number and evidence of receipt. Upload timestamp is not a substitute.
- Import/customs receipts and Revenue Department receipts under clauses 8(3)–(4) have their own evidence source but follow the applicable entry rules.
- Include only input-tax entries that meet the statutory deduction conditions. OCR extraction alone never establishes deductibility.

### 3.2 Mixed taxable and non-taxable use

Clause 8(6) requires both (a) the total value of goods/services and (b) the value and input VAT eligible for deduction to be recorded where goods/services are used in both taxable and non-taxable activities and input VAT must be apportioned under section 82/6.

The data contract must therefore retain total purchase base/VAT and separately reviewed deductible base/VAT. Do not invent an apportionment percentage or auto-approve eligibility. The allocation method, supporting documents and rounding require practitioner/legal validation.

### 3.3 Debit notes and credit notes received

- Clause 8(7): record each received debit note and credit note separately.
- Entry timing: within three working days from receipt of the note.
- A separate notes-only purchase register is permitted.
- Retain receipt date/sequence, note number/date, original invoice reference, taxable value, VAT and source evidence.
- Preserve the source amounts as positive magnitudes; the applicable input-tax effect/sign and deduction eligibility remain separate, reviewed decisions. Never silently net a note into the original invoice row.

## 4. Corrections, audit and completeness controls

Notification 89 clauses 10–14 describe computerised accounting-software controls, including:
- recorded entries must not be erased without trace; corrections are made through adjustment entries that show before and after values;
- adjustment evidence includes document reference/source, event date/time, operator identity, count and monetary amount;
- reports must support total comparison and completeness checks between imported and processed records;
- access controls and operator activity must be recorded.

Product implication for this MVP: append-only review/correction events, immutable source evidence, explicit actor/time/reason/reference, source-count controls and reconciled totals. These are design controls, not a claim that this application is certified or conforms to any RD software standard. Any certification/registration claim is out of scope.

## 5. Three-working-day clock

The notification states three working days for the relevant entry paths. The trigger differs:
- Sales full-form invoice: date stated on the invoice / applicable VAT-liability trigger under clause 7(1).
- Sales debit/credit note: date stated on the note under clause 7(10).
- Purchase full-form invoice: date received under clause 8(2).
- Purchase debit/credit note: date received under clause 8(7).

The application must store the trigger event and date separately from upload time. It must not compute a deadline until a verified Thai working-day/holiday calendar and the correct taxpayer-specific trigger have been approved. The fixture intentionally records the trigger and a rule identifier, not a hard-coded due date.

## 6. Synthetic acceptance matrix

| Fixture case | Expected behavior | Clause / control |
|---|---|---|
| 99 full-form sales invoices, one establishment/day | 99 individual rows; no daily-summary exception | 7(1) |
| 100 full-form sales invoices + qualifying daily summary | One daily-summary projection may be used; all 100 source documents remain linked | 7(1) |
| 100 invoices pooled across two branches | Cannot qualify by pooling; branch partitions remain separate | 5, 7(1) |
| 100 invoices but no qualifying daily summary | Individual rows | 7(1) |
| Simplified invoices | Separate daily-aggregate rule path; not gated by the full-form 100 threshold | 7(2) |
| Sales debit and credit notes | One row per note; separate from original invoice | 7(10) |
| Purchases with invoice dates out of receipt order | Report row order follows receipt sequence; invoice date field remains unchanged | 8(1)–(2) |
| Purchase debit and credit notes | One row per note, ordered by receipt sequence | 8(7) |
| Mixed taxable/non-taxable use | Retain total and reviewed deductible portions separately; pending allocation does not enter approved input VAT | 8(6) |
| Correction after acceptance | Append a correction event; preserve original value and prior export snapshot | 10–14 software-control implications |
| Cross-branch/cross-taxpayer aggregation | Reject or require explicit, authorized scope; never merge statutory register partitions | 5; ownership controls |
| Missing receipt date or note reference | Review-required; do not infer from upload time or silently attach to a likely invoice | 8(2), 8(7); evidence control |

## 7. Fixture contract

The JSON file uses stable synthetic IDs and string decimal values:
- `source_documents`: immutable synthetic source evidence metadata and amounts.
- `register_projections`: expected row-level projections, with one row per invoice/note unless a specific permitted summary rule applies.
- `daily_summary_groups`: permitted summary case with explicit source-document membership and reconciliation totals.
- `review_events`: append-only correction and review examples.
- `expected_controls`: expected pass/block/review outcomes.

All amounts are decimal strings. There are no real tax IDs, names, addresses, invoice images or taxpayer records. Source amount fields are not silently signed/netted. The fixture does not implement legal eligibility, tax-effect signs, rounding, due-date computation, surcharge or penalties.

## 8. No-go / pending practitioner review

- Confirm current consolidated text and all amendments effective for the target tax period.
- Validate special POS/retail/petroleum/export/temporary-sales-unit variants and the exact daily-summary requirements.
- Validate note tax-effect direction, tax point, reasons and source-document linking requirements.
- Validate purchase receipt evidence and treatment of delayed input VAT claims.
- Validate section 82/6 allocation method and rounding.
- Validate whether and how the application's software-control scope intersects with any RD software standard or certification requirement.
- Obtain qualified Thai VAT practitioner sign-off before freezing strict schemas or activating calculation logic.

## 9. Official references

- Notification No. 89, clauses 2/2–2/3, 5–8, 10–14: https://www.rd.go.th/3374.html
- Revenue Code sections 87 and 87/3: https://www.rd.go.th/5209.html
- Existing logical contract: `docs/tax/TAX-SOURCE-DATA-CONTRACT-v0.1.md`
- Existing invoice-reader golden dataset: `tests/backend/fixtures/tax_invoice_golden_v1.json`


## 10. Duplicate, invalid and incomplete intake cases

The golden fixture also includes non-projectable documents so that intake validation is tested separately from statutory register projection:

- **Exact duplicate:** two distinct synthetic source-document IDs with the same synthetic content hash and invoice identity. Both source records remain visible; the pair is routed to `DUPLICATE_REVIEW` and neither is double-counted before human resolution.
- **Missing purchase receipt date:** a purchase invoice has an upload timestamp but no evidence-backed receipt date or receipt sequence. It remains `REVIEW_REQUIRED`; upload time must not be substituted.
- **Arithmetic mismatch:** a source invoice whose taxable base + VAT does not equal the stated total is review-required and must not enter an approved register.
- **Impossible issue date:** a calendar-invalid date is retained as raw evidence but cannot be normalized into a tax period or approved register row.
- **Missing note reference:** a received credit note without an original-document reference remains review-required; the application must not guess a likely invoice.

These are routing and evidence-retention cases, not automatic tax conclusions. The source document is retained; an invalid or duplicate candidate is not silently deleted.

| Case | Expected status | Must not happen |
|---|---|---|
| Exact duplicate invoice bytes | DUPLICATE_REVIEW | Delete one source or double-count both |
| Missing purchase receipt date | REVIEW_REQUIRED | Use upload timestamp as receipt date |
| Base/VAT/total arithmetic mismatch | REVIEW_REQUIRED | Project into approved totals |
| Impossible issue date | REVIEW_REQUIRED | Infer a date or silently change tax period |
| Note missing original reference | REVIEW_REQUIRED | Attach to a guessed original invoice |

