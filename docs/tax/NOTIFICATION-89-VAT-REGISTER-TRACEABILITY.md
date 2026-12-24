# Notification No. 89 — VAT Register Traceability and Batch Processing Design

- **Status:** Regulatory research baseline; not legal advice and not yet validated by a qualified Thai VAT practitioner.
- **Prepared:** 2026-12-24
- **Applies to:** TAX-004 bulk invoice intake and TAX-003 source-data contracts; supports ภ.พ.30 MVP.
- **Primary source:** Revenue Department, Director-General Notification on VAT (No. 89): https://www.rd.go.th/3374.html
- **Related law:** Revenue Code sections 87 and 87/3: https://www.rd.go.th/5209.html
- **Important:** This document summarizes the consolidated text currently published by the Revenue Department. Before production, verify all amendments, effective dates, taxpayer-specific permissions and practitioner interpretation.

## 1. Executive decision

The product may accept many invoice files in one upload batch and produce one consolidated *working package* for a selected taxpayer, tax period and establishment scope. That product-level consolidation must not be confused with permission to collapse statutory register rows.

Implement two layers:

1. **Evidence and transaction layer:** retain each source document, its hash, extracted fields, corrections, review decisions, tax-period assignment, establishment, source location and audit history.
2. **Regulatory register layer:** generate the sales/purchase VAT reports using the legally applicable row granularity and ordering. Only use daily summarized sales rows for cases expressly allowed by Notification No. 89. Do not aggregate purchase tax invoices into a single monthly row merely because the user uploaded them together.

A package may contain many individual register rows plus period totals, exception reports and a PP30 preparation summary.

## 2. Scope and establishment rules

| Rule ID | Regulatory requirement | Product/data requirement | Guardrail |
|---|---|---|---|
| N89-01 | Registered operators under section 82/3 prepare sales VAT and purchase VAT reports with at least the prescribed form contents (clause 2). | Separate SalesVATRegister and PurchaseVATRegister schemas; preserve all prescribed columns. | Do not treat an internal summary as a statutory register unless its fields and row granularity comply. |
| N89-02 | Reports are prepared for each establishment (clause 5), whether or not the operator has approval to file/pay VAT on a consolidated basis. | Establishment is a mandatory partition key for statutory registers. | Filing consolidation approval does not authorize combining establishment-level registers. |
| N89-03 | Reports may be separated by department/product/service category in the permitted manner (clause 4). | Optional report dimensions can be added without losing the statutory base register. | Do not let user-defined grouping remove required fields or traceability. |
| N89-04 | Special temporary/mobile sales-unit cases have specific distinctions (clause 6). | Mark these business patterns as unsupported/manual-review until validated. | Do not apply ordinary branch aggregation rules automatically to special cases. |

## 3. Sales VAT register — full tax invoices

### 3.1 Default rule

For full-form tax invoices under sections 86/4 and relevant full-form cases under 86/5, clause 7(1) requires entries **per tax invoice**. The value of goods/services and VAT amount are recorded, and the entry is due within three working days from the date shown on the tax invoice.

Minimum data model for a sales entry:

| Field | Proposed field | Notes |
|---|---|---|
| Invoice date | document.issue_date | Preserve the date printed on the tax invoice. |
| Invoice identifier | document.number; document.book_or_machine_number | Preserve exact identifier, including leading zeros and source representation. |
| Buyer name | counterparty.legal_name | Required for the prescribed sales-report form. |
| Buyer tax ID | counterparty.tax_id | Record for full tax invoices/debit-credit notes issued to a VAT registrant, as specified by clause 2/2. |
| Buyer establishment | counterparty.branch_code | Head office/branch as shown on the document, where clause 2/2 applies. |
| Taxable base | amounts.taxable_base | Store by applicable tax category/rate where needed for reconciliation. |
| VAT amount | amounts.vat_amount | Separate from taxable base. |
| Seller establishment | issuer.establishment_id | Statutory register is partitioned by the seller's establishment. |
| Document type/reference | document.type; document.original_document_id | Include tax invoice, debit note, credit note and correction relationship. |
| Source evidence | provenance.file_id/page/field | Must drill down to original document and extracted/corrected value. |

### 3.2 Daily summary exception for 100 or more full tax invoices

Clause 7(1) provides a specific exception: where **100 or more full tax invoices are issued in a day by each establishment**, and the operator has a daily sales summary report, it may enter the daily total value and VAT from that daily report instead of entering each full tax invoice as a separate sales-register row. The daily summary must include at least:

- Date.
- Tax invoice numbers and book/machine numbers, if any.
- Buyer names.
- Goods/services value and VAT, separately stated.

The operator may organize the daily summary by department or product/service category. A different set of summary fields requires approval by the Director-General.

**Product rule:** do not infer eligibility merely because a batch contains 100 files. The threshold is per day, per establishment, and the daily sales summary evidence must exist. Keep all underlying invoices and their mapping to the daily summary even when the statutory register uses a daily summary row. If the exception conditions are not positively verified, default to per-invoice sales rows.

### 3.3 Simplified tax invoices and other allowed daily totals

Clause 7(2) allows daily total entries for qualifying simplified tax invoices and relevant non-full-form invoices. The prescribed treatment differs from full tax invoices: buyer name and item description need not be recorded in the sales register under this path, but taxable value and VAT must be separated. Where simplified invoices are issued as a book or sequential series, preserve the book/number range. Where not issued as a book, preserve the invoice-number range.

**Product rule:** model this as a distinct document/reporting pathway, not as a blanket aggregation setting for all invoices. Validate the issuer's legal right to issue simplified invoices and the applicable conditions before enabling the pathway.

### 3.4 Debit notes and credit notes

Clause 7(10) requires debit notes and credit notes to be entered **per note**, within three working days from the date shown on the note. A separate report for debit/credit notes may be maintained. Link each note to its original transaction where applicable and preserve the signed adjustment amounts.

## 4. Purchase VAT register

Clause 8 has a stricter per-document pattern for full-form purchase tax invoices:

- Retain relevant full-form tax invoices and supporting evidence separately from other evidence.
- Separate documents by tax period.
- Arrange purchase tax invoices in the order they were received.
- Assign a new running control number at the upper-right of each supporting document.
- Enter each full-form purchase tax invoice separately, ordered by receipt sequence, regardless of the invoice date.
- The register date field remains the date shown on the invoice.
- The normal entry deadline is within three working days from receipt.
- A permitted delayed input-tax claim under section 82/3 paragraph four must be placed in the tax period in which the input tax is actually claimed, with its supporting document grouped with that period's invoices.

Minimum purchase record fields:

| Field | Proposed field | Notes |
|---|---|---|
| Receipt sequence | purchase_register.receipt_sequence | Monotonic sequence in order received; never sort statutory rows only by invoice date. |
| Control number | evidence.control_number | New sequence printed/linked to supporting document. |
| Invoice date | document.issue_date | Date shown on the invoice. |
| Invoice number/book | document.number; document.book_number | Preserve exact value. |
| Supplier name | counterparty.legal_name | As shown on source invoice. |
| Supplier tax ID | counterparty.tax_id | Record for full-form invoice/debit-credit note cases covered by clause 2/3. |
| Supplier establishment | counterparty.branch_code | Head office/branch as shown on the invoice where clause 2/3 applies. |
| Purchase base | amounts.taxable_base | Preserve the source amount and applicable category. |
| Input VAT | amounts.vat_amount | Separate amount. |
| Received timestamp/date | document.received_at | Evidence for receipt order and three-working-day control. |
| Claim period | tax_assignment.claim_period | May differ from invoice month only under a verified permitted rule. |
| Eligibility review | input_vat.review_status/reason | Human-reviewed; OCR confidence never proves deductibility. |
| Provenance | provenance.file_id/page/field | Source and correction traceability. |

**Product rule:** bulk upload order is not necessarily legal receipt order. Capture or confirm the actual received date/time and assign a stable receipt sequence. If receipt order cannot be established, place the batch in review and do not silently sort by invoice date or filename.

## 5. Multi-document batch processing contract

A batch is an intake convenience, not a tax reporting unit. Recommended entities:

- `DocumentBatch`: batch_id, tenant_id, taxpayer_id, selected_establishment_scope, intended_tax_period, uploaded_by, uploaded_at, status, source_manifest_hash.
- `SourceDocument`: document_id, batch_id, content_hash, media_type, original_filename, document_type, issue_date, received_at, issuer/recipient identity, branch, document_number, source_storage_ref, extraction_version.
- `ExtractedField`: document_id, field_path, raw_value, normalized_value, confidence, source_page, bounding_region/row, correction_status, corrected_by, corrected_at, correction_reason.
- `DocumentRelationship`: original_document_id, adjustment_document_id, relationship_type (debit_note/credit_note/replacement/duplicate_candidate).
- `RegisterEntry`: register_type, taxpayer_id, establishment_id, tax_period, source_document_id(s), statutory_row_type (invoice/daily_sales_summary/short_tax_invoice_daily_total/debit_credit_note), receipt_sequence, report_sequence, amounts, rule_version, review_status.
- `BatchReconciliation`: counts by status, control totals by currency/tax category/establishment/period, duplicate candidates, excluded documents, pending review, failed files, reconciliation result.
- `ExportPackage`: package_id, scope, source batch IDs, register version IDs, PP30 calculation version, exception report, manifest, checksum, generated_by, approved_by, generated_at.

### Processing lifecycle

1. Upload and create a manifest; hash every file.
2. Virus/malware and safe-file checks before parsing; reject unsupported or malformed content without losing the intake event.
3. Extract each document independently and record provenance.
4. Classify document type and sales/purchase direction; unknown cases enter review.
5. Detect exact and probable duplicates. Never silently discard; maintain duplicate relationships and reviewer resolution.
6. Validate issuer/recipient tax IDs, establishment, invoice identifiers, dates, arithmetic, VAT rate/category and document type.
7. Apply the legally correct reporting pathway: per-invoice sales, qualified daily sales summary, simplified-invoice daily total, per-note adjustments, or per-invoice purchase.
8. Assign tax period and statutory sequence. Purchase sequence is receipt order; sales deadline control is based on invoice date as prescribed.
9. Reconcile source-document counts and amounts to register rows and totals. Excluded, duplicate, pending and failed items must remain visible.
10. Human reviewer resolves exceptions and approves the period package.
11. Generate versioned Excel/CSV/PDF package with registers, PP30 preparation summary, batch manifest, exception report and source drill-down index.

## 6. Batch invariants and negative controls

- Idempotency: retrying the same file/batch must not create a second register entry or double count amounts.
- Duplicate candidates remain visible and auditable; no auto-delete or silent exclusion.
- No aggregation across taxpayers, establishments or periods by default.
- Approved consolidated PP30 filing does not collapse statutory registers across establishments.
- No monthly purchase aggregation into one row for full-form tax invoices.
- No daily sales-summary exception unless 100+ full tax invoices **for that day and establishment** and a compliant daily sales summary are evidenced.
- No daily-summary path for full-form invoices simply because a user requests a consolidated report.
- No input VAT eligibility decision based only on OCR confidence, document appearance or AI classification.
- A document with missing receipt timestamp/sequence cannot be assigned a fabricated purchase order.
- Credit/debit notes must remain separate traceable documents with correct signed effects; do not overwrite original invoices.
- Any change to a source document, correction, mapping, rule version or review decision creates a new immutable report/export version.
- Access checks apply to every file, register row, batch, job, export and source drill-down.

## 7. Timing, retention and operational controls

- Notification No. 89 clauses 7 and 8 prescribe three-working-day entry windows for the relevant sales and purchase entries, measured from different triggering dates (invoice date for sales; receipt date for purchases).
- Section 87/3 requires preservation of reports, tax invoices/copies and supporting documents for at least five years, subject to statutory exceptions and possible longer periods.
- Store both the legal trigger date and the system event timestamp. Do not calculate business-day deadlines until a verified Thai holiday calendar and applicable exceptions are available.
- Retention/deletion implementation for the cloud service remains gated by approved privacy, legal, security and data-residency decisions. This document does not authorize cloud storage of real taxpayer data.

## 8. TAX-004 acceptance criteria additions

- [ ] A batch of mixed sales and purchase documents is separated into the correct register pathways.
- [ ] Full-form sales tax invoices default to per-invoice rows.
- [ ] The 100+ per-day/per-establishment sales-summary exception is available only with verified threshold and required daily summary fields.
- [ ] Simplified tax invoice daily aggregation is modeled as a distinct legally gated pathway.
- [ ] Debit/credit notes remain per-note entries and link to their source transaction.
- [ ] Full-form purchase invoices are registered individually in receipt order, with a new control sequence and source evidence.
- [ ] Purchase invoice date and receipt sequence are stored independently.
- [ ] Three-working-day controls use the correct trigger date for sales versus purchases.
- [ ] Register outputs are partitioned by establishment even when PP30 consolidated filing is authorized.
- [ ] Every batch summary total drills down to statutory register rows and original evidence.
- [ ] Idempotent retry, duplicate, cross-period, cross-taxpayer and cross-establishment negative tests pass.
- [ ] All rules have effective dates and are reviewed by a qualified Thai VAT practitioner before production use.

## 9. Open questions for practitioner validation

1. Confirm the consolidated Notification No. 89 text and all amendments applicable to the taxpayer's activity and document types.
2. Confirm eligibility and evidence needed for the 100+ full-tax-invoices daily sales summary, including what constitutes a compliant daily sales summary in the target accounting-firm workflow.
3. Confirm simplified tax invoice and POS/receipt pathways, including range/terminal requirements and applicable approvals.
4. Confirm document receipt timestamp evidence and operational handling of late-received invoices.
5. Confirm treatment of debit/credit notes, delayed input-tax claims and section 82/5 exceptions for each intended source type.
6. Confirm retention implementation, legal holds and taxpayer access/export obligations.

## 10. Official source map

- Notification No. 89, clause 2 and clauses 2/2–2/3: minimum sales/purchase report content and buyer/supplier tax ID and establishment fields: https://www.rd.go.th/3374.html
- Notification No. 89, clauses 4–6: report separation, establishment-level reporting and special mobile-unit cases: https://www.rd.go.th/3374.html
- Notification No. 89, clause 7(1): full-form sales invoice per-row default, three-working-day deadline, and 100+ per-day/per-establishment daily summary exception with required fields: https://www.rd.go.th/3374.html
- Notification No. 89, clause 7(2)–(3): simplified invoice daily totals and authorized cash-register/POS reporting: https://www.rd.go.th/3374.html
- Notification No. 89, clause 7(10): debit/credit note per-document entries: https://www.rd.go.th/3374.html
- Notification No. 89, clause 8: purchase evidence storage, tax-period separation, receipt order, control number and per-invoice entry: https://www.rd.go.th/3374.html
- Revenue Code section 87/3: retention of reports, tax invoices and supporting documents: https://www.rd.go.th/5209.html

---
This is a product requirements and traceability artifact, not a legal opinion. No code implementation, external processor, cloud resource, production data processing, e-Filing submission or merge is authorized by this document.
