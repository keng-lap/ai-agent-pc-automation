# ภ.พ.30 Regulatory Traceability Matrix — MVP Baseline

- **Status:** Research baseline; not tax/legal advice and not yet practitioner-validated.
- **Prepared:** 2026-12-24
- **Scope:** Monthly VAT return preparation, validation, human review and export. The taxpayer/accounting firm files manually.
- **Primary form:** [กรมสรรพากร — ภ.พ.30 (ปรับปรุง 1 กันยายน 2568)](https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/pp30_010968.pdf)
- **Primary attachment:** [กรมสรรพากร — ใบแนบ ภ.พ.30 (ปรับปรุง 1 กันยายน 2568)](https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/AttachPP30_010968.pdf)
- **Official VAT forms index:** https://www.rd.go.th/7066.html
- **RD Prep FAQ:** https://efiling.rd.go.th/rd-cms/ask?question=2026
- **RD Prep guide (legacy v1.0; not a current schema authority):** https://efiling.rd.go.th/content/download/RDPrep.pdf

## 1. Rules for interpreting this matrix

1. The official form and attachment are the UI/reporting surface, not the complete legal rule set.
2. Every computed amount must be reproducible from source documents, approved classifications, effective-dated tax rules and a versioned calculation.
3. Do not infer input VAT eligibility solely from OCR output or document presence. Flag uncertain/restricted cases for qualified human review.
4. Preserve original filing, every additional filing sequence, amended values and deltas; never overwrite a prior filed return.
5. Store monetary values as decimal amounts with explicit currency and rounding policy. Do not use binary floating point for tax calculations.
6. Tax rates, filing deadlines, penalties, surcharge rules and statutory interpretations must be effective-dated and reviewed against authoritative sources before release.
7. Status labels: **Confirmed from form** = visible in current official form; **Rule validation pending** = exact legal/calculation treatment needs full statutory and practitioner review; **Not verified** = no current technical specification found.

## 2. Return header and filing identity

| ID | Form field / requirement | Domain contract | Validation / control | Evidence / status |
|---|---|---|---|---|
| H-01 | Taxpayer tax ID | taxpayer.tax_id | Validate required length/check digit against official taxpayer identity data; retain canonical digits and formatted display separately. | Current PP30 p.1; Confirmed from form |
| H-02 | Branch number | establishment.branch_code | Preserve head office and branch codes as strings (including leading zeros); do not coerce to integer. | Current PP30 p.1 and attachment; Confirmed |
| H-03 | Operator name | taxpayer.legal_name | Snapshot name used on return; changes must be versioned. | Current PP30 p.1; Confirmed |
| H-04 | Establishment name and address | establishment.registered_name/address | Address fields include building, room, floor, village, number, moo, soi, junction, road, subdistrict, district, province, postcode, telephone as displayed. | Current PP30 p.1; Confirmed |
| H-05 | Separate branch filing vs consolidated filing | filing_scope.mode; filing_scope.approval_reference | Consolidated filing is selectable only where RD approval exists and is valid for the relevant taxpayer/establishments/period. Default to separate filing. | Current PP30 instructions; legal evidence review pending |
| H-06 | Normal vs additional return | return.filing_type; return.additional_sequence | Normal is unique for taxpayer + filing scope + tax period. Additional filing references the previous return and increments sequence; never overwrite. | Current PP30 p.1; Confirmed |
| H-07 | On-time vs late | return.timeliness | Derive from official due date/calendar and filing date; allow reviewer correction with reason. Calendar/holiday extension rules must be effective-dated. | Current PP30 p.1; deadline algorithm pending |
| H-08 | Tax period | return.tax_period (year, month) | Monthly period; prohibit invalid month and future/closed periods except explicit permitted workflow. | Current PP30 p.1 and instructions; Confirmed |
| H-09 | Return declaration / signer | review.approver; declaration snapshot | Export package shows that authorized human must certify/sign; product does not sign or submit. | Current PP30 declaration; Confirmed |

## 3. ภ.พ.30 calculation lines

| ID | Line | Proposed domain field | Calculation / interpretation | Validation / status |
|---|---|---|---|---|
| C-01 | 1 Sales this month | sales.total_month | Total sales for the tax month, including taxable (standard/reduced applicable rate), zero-rated and exempt sales. | Reconcile to sales VAT register; rate/category rules pending |
| C-02 | 1.1 Underreported sales (additional filing) | adjustment.sales_underreported | Additional return adjustment as specifically identified on form. Preserve original declared amount, corrected amount, delta and evidence. | Do not treat as an independent new sale without mapping prior return; practitioner review |
| C-03 | 1.2 Purchases reported in excess (additional filing) | adjustment.purchases_overreported | Detailed instructions describe this as purchases previously reported in excess; retain prior-return reference and amount as a distinct adjustment. | Instructions clarify the wording; calculation/sign treatment still requires practitioner validation |
| C-04 | 2 Less zero-rated sales | sales.zero_rated | Sum sales classified at 0% for the period. | Validate evidence and applicable zero-rate statutory conditions; do not infer from invoice rate alone |
| C-05 | Additional filing adjustment for line 2 | adjustment.zero_rated_sales_overreported | Preserve amount previously reported in excess as separate adjustment. | Confirm sign treatment against official instructions |
| C-06 | 3 Less exempt sales | sales.exempt | Sum sales legally exempt from VAT. | Distinguish exempt from zero-rated; classification requires legal basis |
| C-07 | Additional filing adjustment for line 3 | adjustment.exempt_sales_overreported | Preserve amount previously reported in excess. | Confirm sign treatment against official instructions |
| C-08 | 4 Taxable sales | sales.taxable_base | Form states line 1 minus line 2 minus line 3. | Assert arithmetic and reconcile to sales register |
| C-09 | 5 Output VAT | vat.output_tax | Sum output VAT from sales records/invoices, adjusted for applicable tax rules and prior-return correction. | Reconcile to VAT sales report; tax-rate effective date mandatory |
| C-10 | 6 Purchases eligible for input VAT deduction | purchases.eligible_base | Eligible purchase amount for which input VAT may be deducted. For an additional return, detailed instructions describe 6.1 as eligible purchases previously underreported and 6.2 as 7%-rated sales previously reported in excess. | Eligibility is a human-reviewed classification; section 82/5 restrictions and evidence required |
| C-11 | 7 Input VAT this month | vat.input_tax | Input VAT supported by tax invoices for purchases included in line 6 and eligible for deduction. | Reconcile to purchase VAT report; never assume all input VAT is deductible |
| C-12 | 8 VAT payable this month | vat.payable_before_credit | If output VAT (5) is greater than input VAT (7), calculate 5 − 7. | Difference direction confirmed by form instructions; rounding/precision policy still requires validation |
| C-13 | 9 VAT overpaid this month | vat.overpaid_current | If output VAT (5) is less than input VAT (7), calculate 7 − 5. | Difference direction confirmed by form instructions; rounding/precision policy still requires validation |
| C-14 | 10 Prior overpayment carried forward | vat.credit_brought_forward | Prior-period credit carried forward with trace to prior filed return / assessment. | Reconcile opening balance to prior accepted return; prevent double use |
| C-15 | 11 Net tax payable | vat.net_payable | Form states where line 8 exceeds line 10. | Formula / floor at zero; reviewer check |
| C-16 | 12 Net overpayment | vat.net_overpayment | Form states where line 10 exceeds line 8, or line 9 plus line 10. | Formula / carry-forward vs refund election handled separately |
| C-17 | 13 Surcharge | charges.surcharge | Late filing/payment surcharge as applicable. | Rule engine must be effective-dated and cite statutory basis; human approval required |
| C-18 | 14 Penalty | charges.penalty | Penalty amount for late/additional filing as applicable. | Do not calculate until legal rule matrix and reductions/waivers validated |
| C-19 | 15 Total payable incl. surcharge and penalty | totals.amount_due | Form formula: line 11 + 13 + 14, or line 13 + 14 - 12. | Assert arithmetic; zero floor and rounding treatment require verification |
| C-20 | 16 Overpayment after surcharge/penalty | totals.remaining_overpayment | Form formula: line 12 - 13 - 14. | Assert arithmetic and distinguish negative result from amount due |
| C-21 | Refund request / carry-forward election | refund.election; refund.promptpay_details_reference | Form says overpayment may be refunded through PromptPay as primary channel; if not signed, overpayment is treated as carried to next period. Additional filing has separate C.10 request behavior if no signature. | MVP records election only; no payment/refund initiation; exact legal/process validation pending |

**Important — adjustment wording:** The rendered form face/OCR is ambiguous. The detailed instructions clarify line 1 additional filing as purchases previously reported in excess, and line 6 as eligible purchases previously underreported and/or 7%-rated sales previously reported in excess. Keep adjustment types separate and preserve prior-return traceability. A Thai VAT practitioner must still validate operational interpretation and sign treatment before calculation logic is frozen.

## 4. Current attachment ภ.พ.30 — establishment-level columns

The 1 September 2568 attachment is a single landscape form with 25 numbered rows per sheet and the following visible grouped columns. The mapping below is a transcription of the rendered official PDF, not a machine-readable RD schema.

| ID | Attachment column / group | Proposed data field | MVP handling | Status |
|---|---|---|---|---|
| A-01 | Sheet number / total sheets | attachment.sheet_number; attachment.sheet_count | Generate deterministically from establishment rows and export pagination. | Confirmed |
| A-02 | Normal / additional filing sequence | return.filing_type; return.additional_sequence | Must match parent PP30 return exactly. | Confirmed |
| A-03 | Tax month/year | return.tax_period | Must match parent PP30 return. | Confirmed |
| A-04 | Operator name and taxpayer ID | taxpayer snapshot | Must match parent PP30 return. | Confirmed |
| A-05 | Row sequence | establishment.row_number | Stable ordering for export; not a business identifier. | Confirmed |
| A-06 | Head office / branch number | establishment.branch_code | One row per establishment; preserve branch code as string. | Confirmed |
| A-07 | Sales this month — underreported sales | adjustment.sales_underreported_by_establishment | Additional filing only; source to previous filing and supporting register. | Confirmed label; meaning/sign validation pending |
| A-08 | Sales this month — purchases reported in excess | adjustment.purchases_overreported_by_establishment | Additional filing only; retain as distinct adjustment category. | Confirmed label; meaning/sign validation pending |
| A-09 | Sales this month — sales | sales.total_month_by_establishment | Aggregate by establishment and tax period. | Confirmed |
| A-10 | Checkbox indicating reported in excess (adjacent to sales total) | adjustment.sales_overreported_flag | Preserve checkbox/boolean separately from amount. | Confirmed; exact semantics pending |
| A-11 | Zero-rated sales | sales.zero_rated_by_establishment | Separate from exempt sales. | Confirmed |
| A-12 | Checkbox indicating reported in excess (adjacent to zero-rated sales) | adjustment.zero_rated_overreported_flag | Preserve checkbox/boolean separately. | Confirmed; exact semantics pending |
| A-13 | Exempt sales | sales.exempt_by_establishment | Separate from zero-rated sales. | Confirmed |
| A-14 | Taxable sales | sales.taxable_base_by_establishment | Reconcile to line 4 and line 1-3. | Confirmed |
| A-15 | Output VAT | vat.output_tax_by_establishment | Reconcile to line 5 and sales VAT register. | Confirmed |
| A-16 | Eligible purchases — purchases reported in excess | adjustment.purchases_overreported_by_establishment | Additional filing correction; preserve original/corrected/delta. | Confirmed label; meaning/sign validation pending |
| A-17 | Eligible purchases — purchases reported short | adjustment.purchases_underreported_by_establishment | Additional filing correction; preserve original/corrected/delta. | Confirmed label; meaning/sign validation pending |
| A-18 | Eligible purchases — purchases | purchases.eligible_base_by_establishment | Aggregate purchase base after human eligibility review. | Confirmed |
| A-19 | Input VAT | vat.input_tax_by_establishment | Reconcile to line 7 and purchase VAT register. | Confirmed |
| A-20 | VAT payable (+) / overpaid (-) | vat.net_by_establishment | Store signed amount and display separate positive/negative labels. | Confirmed; formula/aggregation validation pending |
| A-21 | Operator signature / company seal | review.approval_snapshot | Human execution outside MVP; export may provide signature placeholder only. | Confirmed |

The attachment does not show a separate establishment-address column in this current 2568 layout. Establishment address remains part of the taxpayer/establishment master and PP30 main form, not a fabricated attachment column.

## 5. Source records and reconciliation controls

| ID | Source / control | Required data | MVP behavior |
|---|---|---|---|
| S-01 | Sales VAT register | Invoice/document number, date, buyer identity where required, branch, taxable base, VAT amount, rate/category, document type, source file/page/row | Preserve source provenance and aggregate by tax period/establishment/category |
| S-02 | Purchase VAT register | Supplier tax ID/name/branch where required, tax invoice number/date, base, VAT, branch, eligibility decision, exception reason, source evidence | Duplicate detection, completeness checks, eligibility exception queue |
| S-03 | Debit/credit notes | Original invoice reference, note number/date, tax base/VAT delta, reason, branch | Link to original transaction and apply period treatment only after rule validation |
| S-04 | Duplicate detection | Normalized supplier/buyer + document type/number/date + amount + tax amount | Flag possible duplicates; never silently discard |
| S-05 | Arithmetic reconciliation | Source rows ↔ registers ↔ establishment attachment ↔ PP30 main return | Hard fail for unexplained arithmetic mismatch; warnings for explainable timing/classification differences |
| S-06 | Taxpayer/establishment scope | Tax ID, branch code, registration details, filing consolidation approval | Block cross-client/cross-branch aggregation unless explicit scope/approval permits |
| S-07 | Human review | Reviewer identity, decision, reason, timestamp, source evidence, calculation version | Require approval for exceptions and final export; preserve immutable audit events |
| S-08 | Export integrity | Export package version, checksum, generation timestamp, approved calculation version | Reproducible package; any source or classification change creates a new version |

## 6. Regulatory controls requiring a separate rule register

- Revenue Code sections 87 and 87/3: VAT reports and records, establishment-level scope, timing and retention.
- Director-General Notification No. 89: minimum contents of sales and purchase reports.
- Revenue Code section 82/5: restricted input VAT cases.
- Effective-dated VAT rate and applicable Royal Decrees.
- Late filing/payment, surcharge, penalty and additional-return rules.
- Refund and carry-forward procedures, including additional-return C.10 process.

Do not encode these as informal constants. Each rule record must include legal citation, effective-from/to, interpretation owner/reviewer, test cases and release approval.

## 7. RD Prep export investigation

**Confirmed from current RD FAQ:** RD Prep accepts external source files with .txt or .csv extensions; the FAQ recommends keeping the file on the local computer where RD Prep is installed. New e-Filing supports .rdx generated by RD Prep and XML from accounting software conforming to RD's technical specification; the FAQ says that XML specification had not yet been announced.

**Known limitation:** the publicly found RD Prep guide is version 1.0 and dated/legacy. It documents a PP30 transfer workflow and shows a sample file named `PP30_TRN_ยื่นรวม_ยื่นปกติ.csv`, but does not establish a current, stable, complete CSV schema for all filing modes.

**MVP decision:**
1. First release: reviewed Excel and human-readable CSV exports (not advertised as RD Prep-import-compatible).
2. RD Prep compatibility is a separately gated enhancement.
3. Before claiming compatibility, obtain the current RD Prep version, official sample/template or field-mapping instructions, test normal and additional filing, head-office/branch and approved consolidated filing, encoding (including UTF-8), delimiters, quoting, decimal precision, empty fields and import error behavior.
4. The product does not generate .rdx, automate RD Prep, upload to e-Filing or submit/pay tax.

## 8. Golden test fixtures required before calculation engine implementation

Create synthetic fixtures (never real customer data) covering:
- Standard-rated sales only; zero-rated sales; exempt sales; mixed categories.
- Multiple branches filing separately; approved consolidated filing; unapproved consolidation blocked.
- Eligible input VAT; missing/invalid tax invoice; section 82/5 restricted categories; duplicate invoice; credit/debit note.
- Output VAT > input VAT; input VAT > output VAT; prior credit fully/partially consumed; refund vs carry-forward election.
- Normal return; first and subsequent additional returns; prior filed return immutable; under/over-reported sales/purchases adjustments.
- On-time vs late filing; surcharge/penalty rules only after legal validation; effective-dated rate change at tax-period boundary.
- Rounding at line, document and return level according to confirmed official/practitioner rules.
- Source-to-register-to-attachment-to-main-form reconciliation and reproducible export.

## 9. Open questions / blockers

1. Practitioner confirmation of the exact meaning and sign treatment of the additional-return adjustment labels on the current form/attachment.
2. Complete field-level mapping of Notification No. 89 sales/purchase report requirements to source document types.
3. Current RD Prep PP30 import template/schema and behavior for additional filing and multi-branch filing.
4. Exact rounding policy and calculation order for each line.
5. Current filing deadline calendar, holiday extensions and late surcharge/penalty calculations.
6. Refund/carry-forward election handling and additional return C.10 process.
7. Practitioner interviews with 5–10 accounting firms; not yet performed.

## 10. Acceptance gates for TAX-001

- [ ] Every current PP30 main-form field mapped to a domain field, source, calculation and validation.
- [ ] Every current attachment column mapped, including additional-filing checkboxes and amount columns.
- [ ] Every legal rule has primary citation and effective date.
- [ ] All ambiguous labels/signs are reviewed by a qualified Thai VAT practitioner.
- [ ] RD Prep import compatibility is either proven with current official fixtures or explicitly excluded from MVP claims.
- [ ] Accounting-firm workflow validated through practitioner interviews.
- [ ] Product Owner approves the requirements baseline before calculation-engine implementation.


## 11. Additional instruction-level confirmation (2026-12-24)

- Line 1 is total sales for the tax period, including taxable sales at 7%, zero-rated sales and section 81 exempt sales.
- Additional filing under line 1 distinguishes underreported sales and purchases previously reported in excess.
- Lines 2 and 3 are zero-rated and section 81 exempt sales, respectively, sourced from the sales VAT report; additional filing can flag each as previously reported in excess.
- Line 4 is line 1 minus line 2 minus line 3. Line 5 is the sum of VAT amounts in the sales VAT report.
- Line 6 is eligible purchase base from the purchase VAT report. Additional filing distinguishes eligible purchases previously underreported and 7%-rated sales previously reported in excess.
- Line 7 is input VAT evidenced by full-form tax invoices for purchases included in line 6 and eligible for deduction.
- Line 8 is output VAT (5) minus input VAT (7) when line 5 is greater; line 9 is input VAT (7) minus output VAT (5) when line 5 is lower.
- Line 10 carries prior overpayment forward only where the prior overpayment was not requested as a refund. Line 11 is line 8 minus line 10 where line 8 exceeds line 10. Line 12 is line 10 minus line 8 or line 9 plus line 10, as applicable.
- Lines 13–14 apply to late filing/payment or additional filing. The printed instructions describe surcharge at 1.5% per month or fraction of a month in the described late-payment case and refer penalty reductions to prescribed rules. Do not implement these charges until complete current statutory rules and practitioner interpretation are reviewed.
- Line 15 is line 11 + 13 + 14, or line 13 + 14 − 12. Line 16 is line 12 − 13 − 14 where the overpayment exceeds the charges.
- For an ordinary on-time return, the instructions say calculation normally ends at line 11 or 12. Refund is an explicit signed election; absent that signature, overpayment is carried to the following month. Additional-return refund without the signature requires form ค.10.
- The form instructions state monthly filing by the 15th of the following month; online filing extensions and public-holiday adjustments must be verified from the current RD calendar before due-date computation.

Source: current official PP30 form and detailed instructions, pages 1–2: https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/pp30_010968.pdf

These clarifications do not remove practitioner validation. Additional-return adjustment labels, surcharge/penalty calculations, rounding and refund process must be confirmed before production calculation logic is approved.
