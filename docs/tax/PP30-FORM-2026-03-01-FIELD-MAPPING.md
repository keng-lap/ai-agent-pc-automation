# PP30 Form Field Mapping — effective 1 March 2569

- **Status:** Official-form transcription and source mapping baseline; **not practitioner-approved** and not a production calculation specification.
- **Prepared:** 2026-12-26
- **Scope:** Current ภ.พ.30 main form and establishment-level attachment for the Tax Report AI MVP.
- **Effective date:** The Revenue Department announcement states the revised ภ.พ.30 and attachment are used from **1 March 2569**.
- **No authorization:** This document does not authorize runtime schema changes, tax calculation code, cloud processing, real taxpayer data, e-Filing or payment.

## 1. Authoritative form set

| Artifact | Authority / use |
|---|---|
| Current VAT forms index | https://www.rd.go.th/62381.html — RD index identifies ภ.พ.30 and the establishment-level attachment; page says updated 28 February 2026. |
| Revised-form announcement and instructions | https://www.rd.go.th/fileadmin/user_upload/lorkhor/newsbanner/2025/10/info_new_PP30_and_Attach_PP3031102568f.pdf — announces revised taxpayer address fields, additional-return calculations and refund handling; effective 1 March 2569. |
| Main ภ.พ.30 form | https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/pp30_010968.pdf |
| Attachment ภ.พ.30 | https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/AttachPP30_010968.pdf |
| Revenue Code sections 87–90 | https://www.rd.go.th/5209.html |
| VAT Director-General Notification No. 89 | https://www.rd.go.th/3374.html |

**Version control rule:** Persist both the form/rule version and tax-period applicability with every calculation/export. Do not identify the form version only by its PDF filename or printed year; the RD announcement controls the 1 March 2569 effective date.

## 2. Main form header and filing identity

| Form field | Canonical mapping | Validation / product behavior | Evidence |
|---|---|---|---|
| Taxpayer ID | taxpayer.tax_id | Preserve raw and normalized representations; validate format/check digit only against an approved rule. | Main form header |
| Branch code | establishment.branch_code | String, not integer; preserve leading zeros; head office is explicit and not null. | Main form header |
| Taxpayer legal name | taxpayer.legal_name | Snapshot as of filing scope/effective date. | Main form header |
| Establishment name | establishment.registered_name | Keep distinct from taxpayer legal name. | Main form header |
| Address | establishment.address components | Building, room, floor, village, number, moo, soi, junction, road, subdistrict, district, province, postcode and telephone are separately representable. Preserve source formatting. | Revised-form announcement, effective 1 March 2569 |
| Filing mode | filing_scope.mode | Separate by establishment by default. Consolidated filing only when RD approval evidence is recorded and covers the scope/period. | Main form and instructions; Notification 89 clause 5 |
| Filing establishment selector | filing_scope.representative_establishment_id | Preserve whether main office or named branch is the filing representative; do not infer from branch order. | Main form |
| Filing type | return.filing_type | NORMAL or ADDITIONAL. | Main form |
| Additional filing sequence | return.additional_sequence | Required for additional filing and linked to the previous filed return; immutable history. | Main form |
| Timeliness | return.timeliness | ON_TIME / LATE based on verified applicable due-date calendar and actual filing date; never hard-code the 15th as a universal final deadline without online/holiday extensions. | Main form and instructions |
| Tax period | return.tax_period | Month + B.E. year; immutable scope. | Main form |

## 3. Main form calculation mapping

All monetary values use exact decimal arithmetic with explicit currency and rounding policy. Values below are *form-level amounts*, not direct OCR outputs. Each value must reconcile to establishment-partitioned statutory registers and an approved calculation version.

| Line | Form label / subfield | Canonical mapping | Source / deterministic relationship | Gate |
|---|---|---|---|---|
| 1 | Total sales in this month | pp30.sales.total | Sum period sales across taxable, zero-rated and exempt categories, under approved tax-period rules. | Practitioner validation of timing/category mapping |
| 1.1 | Additional filing: sales underreported | pp30.adjustments.sales_underreported | Additional-return correction only; preserve original filed amount, corrected amount, delta, prior return reference and supporting source rows. | Meaning shown on form; calculation/sign treatment needs practitioner confirmation |
| 1.2 | Additional filing: purchases reported in excess | pp30.adjustments.purchases_overreported | Distinct additional-return adjustment dimension under line 1; do not merge with line 6 purchase-base adjustments. | Meaning shown on form/instructions; calculation/sign treatment needs practitioner confirmation |
| 2 | Less zero-rated sales | pp30.sales.zero_rated | Reconcile to sales VAT register and evidence supporting zero-rate classification. | Legal classification is human-reviewed |
| 2 (additional) | Zero-rated sales reported in excess indicator/amount | pp30.adjustments.zero_rated_overreported | Preserve checkbox and amount as separate data; do not encode checkbox as a negative amount. | Sign/treatment confirmation pending |
| 3 | Less exempt sales | pp30.sales.exempt | Reconcile to sales register; distinguish exempt from zero-rated. | Legal classification is human-reviewed |
| 3 (additional) | Exempt sales reported in excess indicator/amount | pp30.adjustments.exempt_overreported | Preserve checkbox and amount separately. | Sign/treatment confirmation pending |
| 4 | Taxable sales | pp30.sales.taxable_base | Form arithmetic: line 1 − line 2 − line 3. | Deterministic assertion |
| 5 | Output VAT this month | pp30.vat.output | Sum VAT amounts from sales VAT register, with effective-dated rates and approved adjustment treatment. | Reconcile to sales register; rate rules versioned |
| 6 | Purchases eligible for input VAT deduction | pp30.purchases.eligible_base | Purchase-register base after explicit human review of eligibility; not all purchases or invoices qualify. | Human approval required |
| 6.1 | Additional filing: eligible purchases underreported | pp30.adjustments.eligible_purchases_underreported | Separate adjustment category; preserve prior return and source references. | Meaning shown on form/instructions; sign treatment needs practitioner confirmation |
| 6.2 | Additional filing: 7%-rated sales reported in excess | pp30.adjustments.standard_rated_sales_overreported | Separate adjustment category under line 6; do not merge with line 1.2 or purchases underreported. | Meaning shown on form/instructions; sign treatment needs practitioner confirmation |
| 7 | Input VAT this month | pp30.vat.input | Sum input VAT evidenced by full-form tax invoices for purchases included in line 6 and accepted as deductible. | Human eligibility review; reconcile to purchase register |
| 8 | VAT payable this month | pp30.vat.payable_before_credit | If line 5 > line 7: line 5 − line 7. | Deterministic assertion |
| 9 | VAT overpaid this month | pp30.vat.overpaid_current | If line 5 < line 7: line 7 − line 5. | Deterministic assertion |
| 10 | Prior overpayment brought forward | pp30.vat.credit_brought_forward | Link to verified prior-period credit not requested as refund. The printed instructions state this credit is not used in the additional-return calculation. | Practitioner review of additional-return interaction |
| 11 | Net VAT payable | pp30.vat.net_payable | Where line 8 > line 10: line 8 − line 10. | Deterministic assertion |
| 12 | Net VAT overpayment | pp30.vat.net_overpayment | Where line 10 > line 8: line 10 − line 8; otherwise, where applicable, line 9 + line 10. | Deterministic assertion; refund election separate |
| 13 | Surcharge | pp30.charges.surcharge | Separate amount; calculate only with effective-dated legal rules, trigger dates and verified calendar. | No automatic calculation until legal/practitioner approval |
| 14 | Penalty | pp30.charges.penalty | Separate amount and legal basis; do not assume one multiplier for every case. | No automatic calculation until legal/practitioner approval |
| 15 | Total tax, surcharge and penalty payable | pp30.totals.amount_due | Form relationship: (11 + 13 + 14) or (13 + 14 − 12), as applicable. | Deterministic arithmetic after lines 13–14 approved |
| 16 | Remaining overpayment after charges | pp30.totals.remaining_overpayment | Form relationship: line 12 − line 13 − line 14 where overpayment exceeds charges. | Deterministic arithmetic after lines 13–14 approved |
| Refund election | pp30.refund.election | Explicit signed election; absent signature, ordinary return overpayment is carried forward under the printed instructions. Additional-return no-signature case directs taxpayer to request refund via ค.10. | Record election only; no refund initiation |
| Declaration/signature | pp30.declaration | Human taxpayer/authorized representative certifies and signs outside this MVP. | Export placeholder only; no digital signing/submission |

### Additional-return safety rules

1. NORMAL and ADDITIONAL are separate filing identities. Reprocessing a batch is not an additional return.
2. Preserve each filed return, sequence, original declared values, subsequent corrected values and deltas; never overwrite a prior return.
3. Preserve each checkbox and adjustment amount independently.
4. Keep line 1.1, 1.2, 6.1 and 6.2 as distinct adjustment types. The detailed instructions explain the labels, but practitioner confirmation is still required for exact operational sign/application and attachment treatment.
5. The instructions state that line 10 prior overpayment is not applied in the additional-return calculation. This must be represented as an explicit rule condition, not silently carried into all filing types.
6. Additional-return refund behavior differs: if the refund signature is absent, the instructions state the taxpayer must request refund using ค.10 rather than treating the amount as ordinary carry-forward.

## 4. Attachment ภ.พ.30 — establishment-level mapping

The current attachment is titled “รายละเอียดภาษีขายและภาษีซื้อของสถานประกอบการแต่ละแห่ง”, provides 25 numbered establishment rows per sheet, and has separate filing type/sequence, period, taxpayer identity and sheet numbering.

| Attachment area | Canonical mapping | Required behavior |
|---|---|---|
| NORMAL / ADDITIONAL and sequence | return.filing_type; return.additional_sequence | Must match main return. |
| Tax month/year | return.tax_period | Must match main return. |
| Taxpayer name / tax ID | taxpayer snapshot | Must match main return. |
| Sheet number / total sheets | attachment.sheet_number; attachment.sheet_count | Deterministic pagination; retain manifest. |
| Row number | attachment.row_number | Presentation sequence only, not an establishment identity. |
| Head office / branch | establishment.branch_code | One row per establishment; preserve code as string. |
| Sales adjustment — underreported sales | adjustment.sales_underreported_by_establishment | Additional filing only; preserve prior return and source trace. |
| Sales adjustment — purchases reported in excess | adjustment.purchases_overreported_by_establishment | Keep distinct from line 6 purchase adjustment. |
| Sales total | sales.total_by_establishment | Reconcile to line 1 / sales register scope. |
| Sales reported-in-excess checkbox | adjustment.sales_overreported_flag | Store boolean separately from amount. |
| Zero-rated sales | sales.zero_rated_by_establishment | Reconcile to line 2. |
| Zero-rated reported-in-excess checkbox | adjustment.zero_rated_overreported_flag | Store boolean separately. |
| Exempt sales | sales.exempt_by_establishment | Reconcile to line 3. |
| Exempt reported-in-excess checkbox | adjustment.exempt_overreported_flag | Store boolean separately. |
| Taxable sales | sales.taxable_base_by_establishment | Reconcile to line 4. |
| Output VAT | vat.output_by_establishment | Reconcile to line 5 and sales register. |
| Eligible-purchase adjustment — purchases reported in excess | adjustment.purchases_overreported_by_establishment | Additional filing; keep distinct. |
| Eligible-purchase adjustment — purchases reported short | adjustment.purchases_underreported_by_establishment | Additional filing; keep distinct. |
| Eligible purchases | purchases.eligible_base_by_establishment | Human-reviewed; reconcile to line 6. |
| Input VAT | vat.input_by_establishment | Human-reviewed eligibility; reconcile to line 7 and purchase register. |
| VAT payable (+) / overpaid (−) | vat.net_by_establishment | Preserve signed value and explicit display sign convention. |
| Operator signature / company seal | attachment.approval_snapshot | Human signature outside MVP; no automated signing. |

**Important:** The attachment's rows represent establishments, not invoices. Invoice-level evidence and statutory register rows remain in their own datasets. A consolidated filing package must not collapse the per-establishment statutory registers.

## 5. Source-to-form reconciliation contract

| Form output | Source register / evidence | Reconciliation invariant |
|---|---|---|
| Line 1 / 2 / 3 / 4 | Sales VAT register, per establishment and tax period | Line 4 = line 1 − line 2 − line 3; categories remain distinct. |
| Line 5 | Sales VAT register VAT amount | Sum of applicable sales-register VAT amounts equals output VAT, with separately traceable adjustments. |
| Line 6 | Purchase VAT register + accepted review events | Only human-approved eligible purchase base enters the amount. |
| Line 7 | Purchase VAT register VAT amount + accepted eligibility review | Sum of eligible, evidenced input VAT equals input VAT; rejected/pending items excluded and reported separately. |
| Lines 8–9 | Lines 5 and 7 | Exactly one of payable or current overpayment is positive when values differ; neither is negative. |
| Line 10 | Prior filed return / approved assessment and refund election | Credit must be verified, unused and not refunded; additional-return rule handled separately. |
| Lines 11–12 | Lines 8–10 | Match the exact conditional form arithmetic. |
| Lines 13–16 | Effective-dated legal rule calculation and lines 11–12 | Not computed until surcharge/penalty rules are validated; all amounts trace to rule version. |
| Attachment rows | Establishment-level sales/purchase register projections | Every row maps to one establishment; row totals reconcile to main form totals under selected filing mode. |
| Export package | Approved register projections + PP30 calculation + review events | Manifest includes source IDs/hashes, included/excluded/pending counts, totals, form/rule versions and package checksum. |

## 6. Regulatory boundaries and unresolved items

- Notification No. 89 requires sales/purchase VAT reports by establishment, regardless of approved consolidated filing (clause 5). The attachment is a summary of establishment details, not a replacement for statutory registers.
- Full-form sales invoices default to per-invoice entries; the 100-or-more-per-day-per-establishment daily-summary exception requires a qualifying daily summary. Purchase full-form invoices retain per-invoice receipt-order handling. See [Notification No. 89](https://www.rd.go.th/3374.html).
- Section 82/5 input-tax restrictions must be surfaced for human review. No OCR/AI decision can establish deductibility.
- Section 87/3 retention, exact deadlines, holiday extensions, surcharge/penalty formulas, refund procedure, rounding and delayed input-tax claims require complete current legal review.
- Tax rate and rules must be effective-dated; never hard-code 7% as timeless.
- RD Prep / .rdx / e-Filing compatibility is not established by this form mapping. MVP exports remain human-readable Excel/CSV/PDF only unless separately proven and approved.
- The revised-form announcement confirms the 1 March 2569 effective date, but the complete attachment instructions, all subsequent legal amendments and practitioner interpretation remain subject to verification.

## 7. Acceptance status

| Check | Status | Evidence / next step |
|---|---|---|
| Identify current official form and attachment | PASS | RD VAT forms index and official PDFs linked above. |
| Record revised-form effective date | PASS | RD announcement: 1 March 2569. |
| Map header and filing identity | PASS — initial | Field transcription completed; verify against practitioner workflow. |
| Map main form lines 1–16 and additional-return dimensions | PASS — initial | Form/instruction mapping completed; additional-return sign treatment remains pending. |
| Map establishment attachment fields and 25-row sheet structure | PASS — initial | Official attachment PDF transcription; practitioner validation pending. |
| Reconcile every field to source registers | PARTIAL | Source relationships defined; complete Notification 89 line-by-line mapping is in separate traceability artifact and requires review. |
| Validate penalty/surcharge, due dates, rounding and refund | PENDING | Legal/practitioner review required before implementation. |
| Qualified Thai VAT practitioner sign-off | PENDING | No practitioner has validated this document. |
| RD Prep compatibility | NOT VERIFIED / OUT OF MVP | No current complete import schema validated. |

## 8. No-go conditions

Do not implement or activate PP30 calculations until:
- TAX-001 requirements are reviewed by a qualified Thai VAT practitioner;
- TAX-002 data-flow/security/product boundary is approved;
- TAX-003 logical contract is approved;
- additional-return adjustment semantics, sign rules, rounding, penalties, surcharge and refund/carry-forward behavior are validated;
- TAX-004 confirms the reader/source-data integration boundary.

Synthetic fixtures only. No real invoice/customer data, cloud resources, external OCR/LLM processor, automatic filing or payment.
