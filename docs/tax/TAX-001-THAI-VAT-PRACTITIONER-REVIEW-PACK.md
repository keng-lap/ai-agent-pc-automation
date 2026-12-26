# TAX-001 — Thai VAT Practitioner Review Pack (ภ.พ.30 MVP)

- **Version:** 0.1 — discussion draft; not signed off
- **Prepared:** 2026-12-26
- **Related:** TAX-001 #349; PP30 mapping PR #382; TAX-014 #368
- **Review objective:** Obtain qualified Thai VAT practitioner decisions before freezing the strict source schema, register projection rules or PP30 calculation contract.
- **Evidence policy:** Synthetic examples only. No real taxpayer invoices, tax IDs, names, addresses or accounting records are included.
- **Product boundary:** Prepare, validate and export a reviewable PP30 working package for a human to file. No e-Filing, payment, automatic tax advice or automatic legal eligibility decision is authorized.

> This is a structured review aid, not a tax opinion, legal conclusion, practitioner certification or production specification. The official statutory text and the review questions below must be distinguished from proposed product controls. A reviewer must identify any later amendments, rulings, notifications or case-specific facts that change the analysis.

## 1. How to complete this pack

For every question, the reviewer should record:
1. **Decision:** Approved / Approved with conditions / Not approved / Outside scope.
2. **Legal basis:** Exact Code section, Notification clause, ruling or other authoritative source, including effective date.
3. **Applicability:** Taxpayer type, business activity, transaction/document type, establishment and tax period.
4. **Evidence required:** What original document or business evidence is necessary.
5. **System consequence:** Required fields, validation, workflow status, period assignment and report/export behavior.
6. **Examples:** At least one synthetic positive case and one boundary/negative case.
7. **Reviewer identity:** Name, professional qualification/registration (where applicable), firm, review date and signature/approval reference.

A verbal answer without a recorded legal basis and applicability conditions is not sufficient to unlock automated calculation.

## 2. Source hierarchy and status

| Source | What it establishes for this review | Status |
|---|---|---|
| Revenue Code, sections 82/3, 82/5, 82/6, 82/9 and 82/10 | Monthly output-input calculation; input VAT exclusions; mixed-use allocation; output tax effects of debit/credit notes | Primary law; practitioner must confirm applicable consolidated text |
| Revenue Code, sections 86/9 and 86/10 | Conditions, timing and minimum content of debit/credit notes (ใบเพิ่มหนี้ / ใบลดหนี้) | Primary law; detailed applicability review required |
| Director-General Notification No. 89, clauses 2/2–2/3, 5–8 and 10–14 | Register format, establishment partitioning, row granularity, entry timing, evidence and computerised record controls | Primary delegated rule; consolidated page must be checked for amendments |
| Director-General Notification No. 29 | Detailed input-tax allocation rules for shared taxable/non-taxable use, including revenue-ratio and building-use cases | Primary delegated rule; applicability and current amendments require review |
| Current ภ.พ.30 and attachment effective 1 March 2569 | Return lines, additional-return dimensions, refund/carry-forward choices and establishment-level filing fields | Official form baseline; verify any later form replacement |
| TAX Source Data Contract v0.1 | Proposed product data boundaries and provenance model | Product proposal only; not law and not approved schema |

### Official primary-source links

- Revenue Code sections 80–82: https://www.rd.go.th/5206.html
- Revenue Code sections 85–86: https://www.rd.go.th/5208.html
- Revenue Code sections 87–90: https://www.rd.go.th/5209.html
- VAT Director-General Notification No. 89: https://www.rd.go.th/3374.html
- VAT Director-General Notification No. 29 (input-tax allocation): https://www.rd.go.th/3403.html
- Current VAT forms index: https://www.rd.go.th/62381.html
- Revised PP30 and attachment announcement: https://www.rd.go.th/fileadmin/user_upload/lorkhor/newsbanner/2025/10/info_new_PP30_and_Attach_PP3031102568f.pdf
- Main PP30 form: https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/pp30_010968.pdf
- PP30 attachment: https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/AttachPP30_010968.pdf

## 3. High-priority practitioner decisions

### PR-01 — Debit notes and credit notes: legal effect, timing and linkage

**Statutory baseline identified for review**
- Section 82/9: where the seller's output VAT increases for a qualifying reason, the seller includes the increase as output VAT in the tax month in which the debit note (ใบเพิ่มหนี้) is issued. The recipient may treat VAT shown on the debit note as input VAT in the month it is received, subject to applicable input-tax conditions.
- Section 82/10: where the seller's output VAT decreases for a qualifying reason, the seller deducts the decrease from output VAT in the month the credit note (ใบลดหนี้) is issued. The recipient deducts the VAT shown on the credit note from input VAT in the month it is received.
- Sections 86/9 and 86/10 prescribe the note's minimum particulars, including original invoice reference, original/corrected values, difference, VAT difference and reason. The law also addresses issuance in a subsequent month where there is a necessary reason the note could not be issued in the event month.
- Notification No. 89 clauses 7(10) and 8(7) require separate register entries for each note; sales-side and purchase-side timing triggers differ.

**Questions requiring a signed decision**
1. Which legally permitted grounds and supporting evidence must be present before a debit note or credit note can be accepted as a tax-adjusting document?
2. What validation is required for original invoice number/date, note number/date, seller/buyer identity, establishment, taxable-base difference, VAT difference and stated reason?
3. How should the system represent a note issued in a later month because of a legally recognized necessary reason? Which event date, tax period and evidence are mandatory?
4. What should happen when the original invoice is missing, the note references multiple invoices, the reference is inconsistent, or the note amount exceeds the original remaining balance?
5. Confirm the four distinct effects and period triggers: seller debit note / seller credit note / buyer debit note received / buyer credit note received.
6. Confirm treatment of replacement notes, cancelled notes, duplicate notes, partial returns, partial price adjustments and notes spanning multiple VAT rates.
7. Which note cases require a reviewer to block PP30 projection rather than merely display a warning?

**Proposed product control (not a legal conclusion)**
- Store note type, source amount magnitude, original-document reference, stated reason, issue date, receipt date and source evidence as separate fields.
- Keep the register row for each note separate from the original invoice.
- Keep tax-effect direction and tax-period decision as reviewed, versioned fields; do not infer sign from OCR text alone.
- Missing or conflicting linkage/reason/evidence routes to REVIEW_REQUIRED and is excluded from approved PP30 totals.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-02 — Input VAT eligibility under sections 82/3 and 82/5

**Statutory baseline identified for review**
Section 82/5 identifies categories of input VAT that cannot be deducted, including cases involving no/undemonstrable tax invoice (subject to prescribed exceptions), material defects in invoice particulars, purchases not directly related to the business, entertainment-type expenditure, invoices issued by a person without authority, and other prescribed categories.

**Questions requiring a signed decision**
1. Which document types can support input VAT in the MVP (full-form tax invoice, customs receipt, Revenue Department receipt, other statutory evidence)?
2. Which invoice defects are material, and which can be corrected or supported under an exception? Identify the required correction/evidence route.
3. What evidence demonstrates the purchase is directly related to the registered business?
4. How should entertainment expenses and other specifically disallowed input VAT be recognized and reviewed?
5. How should a supplier's registration/authority status be checked, as of which date, and what evidence is acceptable?
6. How should input VAT be handled when the invoice is received late, lost, replaced, corrected, or claimed in a later tax month?
7. What exact conditions permit later-month deduction under section 82/3 paragraph four, including the meaning of a necessary reason and the three-year outer limit from the invoice issue date?
8. Which decisions are taxpayer-specific and must never be inferred from document OCR or generic heuristics?

**Proposed product control (not a legal conclusion)**
- Separate extracted VAT amount from eligible deductible VAT amount.
- Maintain explicit states such as ELIGIBILITY_PENDING, ELIGIBLE_REVIEWED, INELIGIBLE_REVIEWED and EVIDENCE_REQUIRED, with reason codes approved by the practitioner.
- No OCR confidence score, supplier match or arithmetic check is sufficient to establish deductibility.
- Only a human-approved deductible amount flows into PP30 line 7 and the relevant purchase register projection.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-03 — Mixed taxable and non-taxable activity: section 82/6 and Notification No. 29

**Statutory baseline identified for review**
- Section 82/6 requires input-tax allocation where a registrant carries on both taxable and non-taxable activities and common goods/services are used or intended to be used in both.
- Notification No. 29 clause 1 distinguishes input tax that can be clearly identified with taxable activity.
- Clause 2 provides revenue-based allocation for common input tax that cannot be clearly identified, with special rules for a business beginning to earn revenue, estimates, year-end adjustment and following-year methods.
- Clause 3 contains 90% revenue thresholds with election consequences.
- Clause 5 contains a separate building-construction / floor-area allocation and adjustment regime, including a three-year change-of-use period.

**Questions requiring a signed decision**
1. What evidence is sufficient to classify an invoice as directly attributable to taxable activity, directly attributable to non-taxable activity, or common/shared input?
2. Confirm the exact allocation method and revenue definitions applicable to this taxpayer and business type, including any sector-specific exclusions.
3. How should the system handle a new business or a business with no revenue, estimated revenue, actual year-end revenue and the subsequent adjustment?
4. Are the 90% thresholds/elections applicable to the intended MVP users, and what election history/approval evidence must be retained?
5. Does the taxpayer have construction/building input tax or changes in building use requiring the separate clause 5 regime?
6. How should rounding and residual differences be handled across months and annual true-ups?
7. What supporting schedules and return adjustments are required when an allocation is recalculated?
8. Which allocation decisions must be locked to a taxpayer/year and which changes require approval or a new rule version?

**Proposed product control (not a legal conclusion)**
- Preserve gross purchase base and VAT, attributable taxable amount, attributable exempt/non-taxable amount, shared amount, approved allocation method/version, deductible base/VAT, reviewer, evidence and effective period.
- Do not apply a generic monthly percentage or a single global allocation formula.
- Until a practitioner-approved method and evidence are present, route the transaction to ALLOCATION_REVIEW and do not include a deductible amount in approved totals.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-04 — Tax point, issue date, receipt date and tax-period assignment

**Questions requiring a signed decision**
1. For each supported sale type, what event creates VAT liability under the applicable Revenue Code tax-point provisions, and how does it relate to invoice issue date?
2. Which cases require special timing rules (goods, services, advance payments/deposits, instalments, consignment, import/export, continuous services or other relevant cases)?
3. Confirm the seller's three-working-day register-entry trigger and the purchase-side receipt-date trigger, including evidence of receipt.
4. Confirm the separate trigger for sales notes (date on note) and purchase notes (date received).
5. Confirm late purchase-invoice treatment under section 82/3 paragraph four; distinguish delayed receipt from a necessary reason for delayed deduction.
6. Confirm tax-period assignment when issue date, tax point, receipt date, service period and upload timestamp fall in different months.
7. What evidence is acceptable for receipt date (mail log, e-document receipt, ERP timestamp, signed delivery, other)?

**Proposed product control**
- Store tax_point_event/date, document_issue_date, document_received_date, upload_received_at and claimed_tax_period independently.
- Never substitute upload timestamp for receipt date or infer tax point from file metadata.
- Ambiguous or conflicting period candidates route to PERIOD_REVIEW.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-05 — Rounding, decimal precision and reconciliation

**Questions requiring a signed decision**
1. At what level must VAT be rounded: line item, tax invoice, daily summary, register row, monthly total or PP30 line?
2. What rounding convention and decimal scale apply to taxable base, VAT, gross total and allocated input VAT?
3. How are invoice-level rounding differences reconciled to daily summaries and register totals?
4. How should mixed VAT rates, tax-inclusive prices, discounts, returns and notes be rounded?
5. Is a one-satang or other tolerance permitted, and under what authoritative basis?
6. Which figure is authoritative when source arithmetic, printed VAT and recomputed VAT differ?

**Proposed product control**
- Use decimal arithmetic and retain the source's printed figures as immutable evidence.
- Store calculated values, rounding policy/version and difference separately.
- Do not silently overwrite printed VAT with recomputed VAT; material/uncertain mismatches route to ARITHMETIC_REVIEW.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-06 — PP30 normal/additional return, credit carry-forward and refund election

**Questions requiring a signed decision**
1. Confirm the calculation sequence for PP30 lines 1–16 and all additional-return adjustment fields against the form/instructions effective 1 March 2569.
2. Confirm the sign and period treatment of each additional-return adjustment; distinguish corrections to prior filing from current-period transactions.
3. Confirm how prior overpayment carried forward is verified, consumed, adjusted and prevented from being reused after refund election.
4. Confirm refund versus carry-forward election requirements, evidence and behavior for normal and additional returns.
5. Confirm treatment where prior return is amended again, credit is partially used, refund is pending, or the prior filing evidence is unavailable.
6. Confirm surcharge and penalty legal bases, calculation start/end dates, caps, filing/payment timing and applicable calendar. No universal multiplier or due date may be assumed.
7. Confirm filing deadlines for paper and electronic submission, holidays and any temporary extensions; distinguish filing deadline from Notification 89's three-working-day record-entry clock.

**Proposed product control**
- Version return form/rules by effective tax period.
- Preserve prior filed return snapshots and each additional filing as immutable revisions.
- Treat carry-forward credit and refund election as explicit reviewed records, not inferred arithmetic.
- Keep surcharge/penalty calculation disabled until the rule set and calendar are approved.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-07 — Special sales and document paths

**Questions requiring a signed decision**
1. What exact conditions apply to simplified tax invoices, full-form invoices issued on customer request, POS/cash-register systems and daily sales summaries?
2. Confirm the 100-or-more full-form invoice daily-summary exception at each establishment and the required summary fields/evidence.
3. Which retail, petroleum, temporary/mobile sales-unit, duty-free/airport, export and zero-rated transactions are relevant to target customers?
4. Which cases require a separate rule path, additional supporting evidence or manual review?
5. Confirm whether free-of-charge transactions, bad debts, returned goods and cancellations require special tax treatment outside the standard note workflow.
6. Are any of these cases excluded from the first MVP and, if so, what explicit unsupported-document status should be used?

**Proposed product control**
- Use explicit document/transaction subtypes and versioned rules; never infer a special regime from a vendor name or OCR text.
- Unsupported special cases remain visible and exportable as exceptions, but do not enter approved tax totals without review.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-08 — Establishments, temporary sales units and consolidation

**Questions requiring a signed decision**
1. Confirm branch/establishment identity and effective-date requirements for sales, purchase and PP30 filing.
2. Confirm the legal scope of Notification 89 clause 5 when a registrant is permitted to file VAT returns on a consolidated basis.
3. Confirm clause 6 treatment for temporary/mobile sales units and any airport duty-free exception relevant to target customers.
4. Which purchase invoices belong to which establishment where a shared head-office function buys for multiple branches?
5. What evidence is needed to allocate a source document to a branch, and what should happen when the source invoice identifies a different branch?
6. Confirm how the PP30 attachment represents branch-level amounts and the representative filing establishment.

**Proposed product control**
- Keep statutory register partitions by taxpayer, VAT registration, establishment, register type and tax period.
- A consolidated export package may contain multiple branch partitions; never flatten or merge statutory rows.
- Missing or conflicting establishment ownership routes to ESTABLISHMENT_REVIEW.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-09 — Three-working-day and PP30 filing calendars

**Questions requiring a signed decision**
1. Confirm which official holiday calendar, local/non-working days and emergency announcements determine a working day for each relevant record-entry obligation.
2. Confirm whether the three-working-day count includes/excludes the trigger date and how the count behaves around holidays.
3. Confirm if any taxpayer-specific approval or special document path changes the deadline.
4. Confirm separate PP30 filing due dates for paper/electronic filing and extension rules.
5. Identify the authoritative source and owner responsible for updating calendars and recording the effective date of each update.

**Proposed product control**
- Store the statutory trigger date and computed deadline separately.
- Do not generate a due date from a generic weekday calendar.
- Deadline calculation remains disabled until the calendar, counting convention and exception rules are signed off and versioned.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

### PR-10 — Record retention, computerised records and audit trail

**Questions requiring a signed decision**
1. Confirm retention periods and the event from which each period runs for invoices, supporting documents, VAT reports, working papers, correction records and electronic evidence.
2. Confirm requirements for original electronic documents, scanned copies, signatures, metadata, accessibility, retrieval and production to RD.
3. Confirm whether any software approval, registration, certification or prescribed format applies to this intended workflow; do not assume Notification 89 alone certifies the product.
4. Confirm audit-trail fields, correction controls, user access and evidence export requirements.
5. Confirm how records should be preserved after a taxpayer leaves the accounting firm or a user account is deactivated.

**Proposed product control**
- Keep immutable source evidence and append-only review/correction events with actor, timestamp, reason, before/after and source reference.
- Make no claim of RD certification or statutory compliance certification.
- Retention, backup, deletion and customer offboarding policy remain separate product/legal decisions.

**Sign-off:** Decision ______  Legal basis ______  Conditions ______  Reviewer/date ______

## 4. Proposed strict-schema fields awaiting approval

These are candidate concepts only. They must not be treated as approved field names or runtime contracts.

| Concept | Why it may be required | Approval dependency |
|---|---|---|
| tax_point_event / tax_point_date | Distinguish liability trigger from invoice issue/upload date | PR-04 |
| document_issue_date / document_received_date / upload_received_at | Preserve independent date facts and timing triggers | PR-04, PR-09 |
| original_document_ref / note_reason_code | Validate debit/credit note relationship and statutory reason | PR-01 |
| note_tax_effect_direction / effective_tax_period | Represent seller/buyer effect and timing separately | PR-01 |
| input_vat_eligibility_status / disallowance_reason | Distinguish OCR amount from deductible input VAT | PR-02 |
| allocation_category / allocation_method_version / allocation_evidence | Support directly attributable vs common input tax | PR-03 |
| printed_amounts / calculated_amounts / rounding_policy_version | Preserve evidence and explain arithmetic differences | PR-05 |
| prior_return_ref / filing_sequence / credit_balance_snapshot / refund_election | Prevent reuse or silent alteration of prior credits | PR-06 |
| special_regime_code / unsupported_reason | Route POS, temporary units, exports and other special cases | PR-07, PR-08 |
| legal_rule_version / effective_from / effective_to | Reproduce decisions under the rules effective for the tax period | All |

## 5. Minimum synthetic case pack to request from the practitioner

All amounts, names and IDs must be invented and clearly labelled synthetic.

1. Seller issues a valid debit note in the same month as the qualifying event.
2. Seller issues a valid credit note in the same month as the qualifying event.
3. Buyer receives each note in a later month than the issue month.
4. A note is issued in the following month because of a documented necessary reason.
5. A note has a missing, incorrect or ambiguous original invoice reference.
6. Purchase invoice has a material defect; practitioner classifies evidence and outcome.
7. Purchase is unrelated to business or falls under an entertainment/disallowed category.
8. Shared input tax is clearly attributable to taxable activity, clearly attributable to exempt activity, and not clearly separable.
9. New business has no prior-year revenue and uses an approved estimate; include year-end adjustment.
10. A case crosses the 90% revenue threshold under Notification 29.
11. Construction input VAT with a later change in building use.
12. A purchase invoice is received late and claimed in a later period within/outside the statutory limit.
13. Rounding differs between line-level, invoice-level and aggregate calculation.
14. POS/simplified invoice and full-form invoice issued on request.
15. 100 full-form invoices at one establishment/day with a qualifying summary, and the same count split across branches.
16. Temporary/mobile sales unit with branch-specific sales records.
17. Additional PP30 filing with a prior return, a carried-forward credit and a refund election.
18. Filing or record-entry deadline falls around a public holiday or a later RD extension.

For each case, request: source facts, applicable law, expected register row(s), expected tax period, expected PP30 effect, evidence required, reviewer action and reason code.

## 6. Release gates

| Gate | Required evidence | Current status |
|---|---|---|
| Current legal text verified for the target period | Dated source list and amendment check | PENDING practitioner/legal confirmation |
| PR-01 to PR-10 decisions recorded | Completed decision matrix and reviewer identity | PENDING |
| Synthetic cases accepted | Signed expected outcomes for each applicable case | PENDING |
| Strict source schema approved | Field dictionary, ownership and effective-dated rules | BLOCKED |
| Automated tax calculation approved | Deterministic formulas, rounding, calendar and regression fixtures | BLOCKED |
| Production/customer data or SaaS processing | Separate privacy, architecture, security, cost and Product Owner approval | NOT AUTHORIZED |
| e-Filing / payment | Separate explicit scope and authorization | OUT OF SCOPE |

**TAX-001 cannot be marked complete solely because this pack or the existing mapping documents are merged.** Acceptance requires qualified practitioner validation and the remaining user-workflow discovery in issue #349.

## 7. Reviewer sign-off record

- Reviewer name:
- Professional qualification / registration:
- Firm / organization:
- Scope of experience:
- Tax periods / business types covered:
- Documents reviewed:
- Decisions approved (PR-01 … PR-10):
- Decisions approved with conditions:
- Decisions rejected / outside scope:
- Additional authoritative sources / rulings:
- Known limitations and effective dates:
- Review date:
- Signature / approval reference:

