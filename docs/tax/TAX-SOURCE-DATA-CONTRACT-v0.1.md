# Tax Source Data Contract — ภ.พ.30 MVP

- Version: 0.1 (logical design; not an implementation schema)
- Status: Draft for product and accounting-practitioner review
- Prepared: 2026-12-24
- Related: Epic #348; TAX-001 #349; TAX-002 #350; TAX-003 #351; TAX-004 #352
- Legal baseline: Revenue Code sections 87 and 87/3; Director-General Notification No. 89; current ภ.พ.30 form and attachment.

> This document defines a domain contract only. It does not authorize cloud provisioning, real taxpayer data, OCR/LLM processing, production use, automatic filing/payment, or AI tax decisions.

## 1. Purpose and repository findings

The MVP accepts many source documents in one intake batch and produces one reviewable working package for a selected taxpayer, tax period and establishment scope.

**Consolidation means one package and reconciled period summaries; it does not mean flattening statutory VAT register rows.** Every source document and its evidence remains traceable. Register rows follow the applicable Notification No. 89 granularity.

Repository impact review of the inspected baseline found no existing Invoice AI / invoice-extraction module or document-intake pipeline to reuse. Do not claim an existing OCR pipeline is available and do not create a second pipeline by assumption. TAX-004 must first identify and obtain approval for the document-intake implementation boundary. The existing Workflow Node Registry has only pure control nodes (core.start, core.end, core.condition) marked implemented; no executable invoice, OCR or tax nodes exist.

## 2. Separate contract layers

Keep the following entities distinct, each with its own stable identifier:

1. Tenant and taxpayer scope: accounting firm tenant, users/roles, client taxpayer, VAT registration and establishment.
2. Import batch: one user-initiated intake operation with immutable intended scope and per-file outcomes.
3. Source file: immutable original bytes and file metadata, identified by a cryptographic content hash.
4. Source document: one logical invoice, note or document represented by a file or page/document segment.
5. Extraction snapshot: versioned machine-read candidates and confidence; never authoritative tax facts by itself.
6. Review/correction event: append-only human decisions, corrected values, actor, timestamp and reason.
7. VAT source transaction: normalized reviewed business facts used to construct a register entry.
8. Statutory register projection: establishment-scoped sales or purchase VAT rows generated under a versioned rule set.
9. PP30 preparation projection: period totals and adjustments under a separately versioned form/rule contract.
10. Export package: reviewed deliverable containing registers, PP30 preparation summary, exceptions and a manifest.

A batch ID is never a document ID or register-row ID. An extraction snapshot is not a source transaction. A PP30 preparation summary is not a filed return.

## 3. Scope and ownership keys

Canonical ownership path:

tenant_id → taxpayer_id → vat_registration_id → establishment_id → tax_period_id

- Each taxpayer belongs to exactly one tenant in this MVP model.
- A VAT registration and its effective-dated status are explicit; do not assume one registration per legal entity.
- Each registration has one or more explicit establishments. Head office and branch codes are explicit values; null must not silently mean head office.
- Every statutory register row belongs to exactly one tenant, taxpayer, registration, establishment and tax period.
- Enforce ownership server-side on every read, write, job, correction, reconciliation and export. Client-supplied scope IDs are not authorization.
- Cross-tenant references are invalid. Cross-taxpayer, registration, establishment or period aggregation is never implicit.
- A multi-establishment delivery bundle may be explicitly selected, but statutory register contents remain partitioned by establishment. Consolidated filing permission does not merge statutory registers.

### 3.1 Taxpayer and registration

| Field | Contract meaning |
|---|---|
| taxpayer_id | Internal immutable ID; distinct from Thai tax ID. |
| tax_id | Thai taxpayer ID; preserve raw source and normalized value separately. |
| legal_name, registered_address | Effective-dated registered identity details. |
| vat_registration_id | Internal immutable registration identity. |
| registration_status | Explicit status with valid-from/valid-to dates. |
| filing_mode | Branch-specific or consolidated only when approval evidence is recorded. |
| approval_evidence_ref | Evidence reference; missing evidence never implies approval. |

### 3.2 Establishment

| Field | Contract meaning |
|---|---|
| establishment_id | Internal immutable ID. |
| branch_code_raw | Exact source representation, including leading zeros. |
| branch_code_normalized | Canonical identity; head office is explicit. |
| name/address, valid_from, valid_to | Effective-dated registered details. |
| special_sales_unit_flag | Temporary/mobile sales-unit cases route to manual legal review. |

### 3.3 Tax period and filing

| Field | Contract meaning |
|---|---|
| tax_period_id | Immutable ID bound to taxpayer, registration and establishment scope. |
| period_month, period_year_be | Thai VAT month and Buddhist Era year, plus normalized date boundaries. |
| period_start, period_end | Explicit calendar dates. |
| filing_type | NORMAL or ADDITIONAL; retries never imply an additional filing. |
| filing_sequence | Explicit sequence for additional filings. |
| prior_credit_reference | Link to verified, non-refunded carry-forward credit. |
| rule_set_version | Effective-dated tax/form rule version. |
| locked_at, locked_by | Optional finalization lock; later changes require a new revision and audit event. |

## 4. Batch, file and document contract

### 4.1 Import batch and source file

| Field | Contract meaning |
|---|---|
| batch_id | Stable ID for one intake request. |
| declared_scope | Tenant, taxpayer, registration, establishment(s), period and intended register type. |
| idempotency_key | Unique within authenticated owner/scope; retries return the same logical outcome. |
| batch_status | Derived from per-file statuses; partial failure remains visible. |
| file_id | Stable ID for each original uploaded file. |
| content_sha256 | Hash of original bytes for exact duplicate detection; duplicate evidence is retained. |
| original_filename, media_type, byte_size | Untrusted metadata, validated against actual content. |
| received_at | Server-observed upload time; not the invoice date or purchase receipt date. |
| file_status | RECEIVED, VALIDATING, READY_FOR_EXTRACTION, EXTRACTED, REVIEW_REQUIRED, ACCEPTED, DUPLICATE_REVIEW, REJECTED or FAILED. |
| failure_code | Allowlisted reason; no secrets or unbounded parser output. |

Archive intake is not approved or implemented by this document. If later proposed, it must enforce entry-count, decompressed-size, nesting-depth, path and processing-time limits; reject traversal and unsupported/encrypted archives explicitly.

### 4.2 Source document and extraction fields

Minimum logical fields:

- document_id, file_id, page_or_segment_refs, document_type.
- document_number_raw, document_number_normalized, optional book_or_machine_number.
- issue_date_raw and issue_date_normalized.
- issuer and recipient identity: legal name, tax ID and establishment/branch where present and required.
- seller_establishment_id and buyer_establishment_identity as separate concepts.
- currency; taxable base, VAT and total using exact decimal representation and explicit scale/currency. Never use binary floating point for money.
- tax_category, tax_rate and tax_rate_rule_version; rates are effective-dated, not timeless constants.
- document type: full tax invoice, simplified tax invoice, debit note, credit note, other supported evidence, or unsupported/unknown.
- original_document_id / adjusts_document_id for debit/credit-note relationships; missing or ambiguous links require review.
- extraction_snapshot_id and extractor/version only if an approved in-scope extractor exists. No external processor is authorized.
- review_status and correction-history reference.

Every extracted field carries its own provenance:
- source file/document ID;
- page and, where available, bounded region, cell or row reference;
- raw extracted value and normalized candidate value;
- confidence as a non-authoritative extraction-quality signal;
- extractor/version and extraction timestamp;
- corrected value, reviewer, timestamp and reason when changed.

Never overwrite original evidence with a correction. Confidence is not proof of authenticity, correctness, tax treatment or input-tax eligibility.

## 5. VAT source transaction and statutory register projection

A VAT source transaction records reviewed business facts, not a final tax conclusion. It includes:
- source document and accepted review snapshot;
- tenant/taxpayer/registration/establishment/period keys;
- sales or purchase direction;
- document type and original/adjusted-document relationship;
- issue date and, for purchase documents, operator receipt date plus deterministic receipt sequence;
- counterparty identity;
- base, VAT, total, currency, tax category/rate and rounding metadata;
- review state and explicit exception references.

Register rows are deterministic projections, not raw OCR output. Store the rule version, projection version, source transaction IDs and reconciliation trace.

### 5.1 Notification No. 89 row-granularity invariants

- Sales full-form tax invoices: default one row per invoice.
- Narrow daily-summary exception: only where at least 100 qualifying full-form invoices are issued per day per establishment and the required daily sales summary evidence exists. Preserve invoice-level source evidence even when a permitted daily total row is used.
- Simplified tax invoices and other clause 7 cases have their own conditions. Do not apply the 100-invoice exception as a blanket switch.
- Debit and credit notes are separate entries; preserve their relationship to the original document where known.
- Purchase full-form tax invoices: one row per invoice, in receipt order regardless of invoice date, with the required control number. Never collapse purchases into one monthly row merely because they arrived in one batch.
- Statutory reports remain per establishment even when consolidated filing is approved.
- Temporary/mobile sales-unit cases remain manual-review until the applicable treatment is validated.

## 6. Reconciliation and export package

Batch reconciliation shows counts and monetary control totals separately for accepted, excluded, duplicate-review, failed and pending-review documents. Pending/rejected documents never silently enter approved totals.

The export package has explicit scope:
- one taxpayer and VAT registration;
- one tax period;
- one establishment per statutory register partition;
- explicit filing type/sequence;
- rule/form version and generated-at timestamp.

A delivery bundle may contain several establishment-specific register sets only when explicitly selected. It must not merge their statutory rows.

MVP package contents:
1. Sales VAT register dataset.
2. Purchase VAT register dataset.
3. PP30 preparation summary (not a filed return).
4. Batch and period reconciliation.
5. Exception/review report.
6. Manifest with scope, source document IDs/hashes, included/excluded/pending counts, row counts, totals, rule/form versions and export version.

Every total and register row drills down to contributing source transactions, documents, pages/fields and correction history. Initial Excel/CSV/PDF layouts require regulatory and practitioner validation. No .rdx, RD Prep or e-Filing compatibility claim is made.

## 7. Lifecycle and integrity invariants

- Original files and source evidence are immutable after acceptance; corrections create append-only review events/snapshots.
- Failed-file retries are idempotent and cannot create a second logical transaction or register row.
- Exact-file hash duplicates and likely semantic duplicates are separate signals. Surface suspected duplicates for review; do not silently discard them.
- A document conflicting with batch taxpayer, registration, establishment or period scope cannot be accepted without explicit reassignment/correction and audit evidence.
- A register projection is reproducible from the exact accepted source snapshot plus rule/form versions.
- Locking freezes scope and included source snapshot. Later corrections create a new revision, never mutate a locked artifact in place.
- Missing/ambiguous required fields, unknown document types, uncertain note relationships and unsupported business patterns become visible exceptions.
- Input VAT eligibility under section 82/5 is not inferred from OCR or auto-approved; it requires qualified human review.

## 8. Timing, retention and legal controls

- Sales full-form register timing uses the invoice issue-date trigger in Notification No. 89.
- Purchase full-form register timing uses the operator's receipt date, not upload time or invoice issue date. Preserve receipt date and receipt sequence separately.
- Three-working-day controls require a verified Thai working-day/holiday calendar and evidence for the triggering event. Do not calculate deadlines from upload time alone.
- Section 87/3 provides a minimum five-year retention baseline, subject to statutory exceptions and potentially longer retention. Product retention/deletion policy requires separate legal/privacy approval.
- Late-filing/payment surcharge, penalty, refund and carry-forward calculations require current legal/form verification and practitioner sign-off before calculation code is authorized.
- Tax rates and parameters must be effective-dated and sourced to applicable instruments.

## 9. Security and deployment boundary

Until separately approved, this design does not authorize:
- real taxpayer/client data, live invoices, cloud storage, provider/region selection, production accounts or cloud provisioning;
- external OCR, LLM, AI review, analytics or document-processing destinations;
- new credentials or persistent telemetry;
- automatic filing/payment, e-Filing login or RD Prep integration;
- Tax SaaS access to Local PC Automation, Local Agent, installer/uninstaller, shell, process or machine-changing capabilities.

Future implementation requires a threat model and controls for tenant isolation, server-side object authorization, safe file parsing, malware/content validation, archive resource limits, encryption/key ownership, audit/redaction, backup/restore, retention/deletion, incident response, data residency and processor contracts. Synthetic non-identifying fixtures only until separate approval.

## 10. Open decisions for product/practitioner review

1. Mandatory pilot inputs: PDF, image, CSV/XLSX VAT registers and/or GL exports?
2. Is an intake batch limited to one establishment, or may it contain multiple establishments while keeping separate projections?
3. What evidence establishes purchase-document receipt date and receipt order?
4. Which simplified tax invoice and special sales cases are supported versus manual review?
5. What rounding/tolerance rules apply by document type and source system?
6. How are voided/cancelled invoices and missing debit/credit-note references represented?
7. What are the preparer, reviewer, firm-admin and client read-only roles?
8. What practitioner-approved rules govern additional returns, carry-forward, refunds, surcharge and penalty?
9. What pilot export layout and sign-off process are accepted?
10. Which local/on-premises or cloud processing model is permitted for the pilot? This remains unapproved.

## 11. Acceptance criteria for TAX-003 / TAX-004

- Versioned ownership keys and immutable identities are explicit.
- File, document, extraction, review, transaction, register row and export package are distinct and traceable.
- Money uses exact decimals and explicit currency/scale.
- Extracted fields preserve raw, normalized and corrected values with page/field provenance.
- Register projections enforce Notification No. 89 row granularity and establishment partitioning.
- Purchase receipt date and receipt sequence are first-class.
- Idempotent retries and duplicate review cannot double-count.
- Consolidated package totals drill down to every included source record.
- Unsupported/ambiguous cases remain visible for human review.
- No external processor, real data, cloud provisioning, auto-filing or AI tax-eligibility automation is enabled.

## 12. Handoff and implementation order

1. Complete TAX-001 requirements/practitioner validation against current official Revenue Department sources.
2. Complete TAX-002 deployment/data-flow/security gates. The SaaS architecture ADR is not cloud-processing authorization.
3. Review and approve this logical contract under TAX-003; resolve open decisions and then produce strict schemas plus synthetic golden fixtures.
4. TAX-004 performs repository impact review and proposes document-intake architecture. No existing Invoice AI module was found in the inspected baseline; the Product Owner must explicitly approve any new pipeline and processing boundary before code is written.
5. Only after TAX-003/004 approval, define register projection interfaces and tests. Do not start the PP30 calculation engine until statutory source fields and form mappings have practitioner validation.

## 13. References

- Notification No. 89: https://www.rd.go.th/3374.html
- Revenue Code sections 87 and 87/3: https://www.rd.go.th/5209.html
- Current VAT forms index: https://www.rd.go.th/7066.html
- Current ภ.พ.30 form (revised 1 September 2568): https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/pp30_010968.pdf
- Current ภ.พ.30 attachment: https://www.rd.go.th/fileadmin/tax_pdf/vat/2568/AttachPP30_010968.pdf
- Tax SaaS ADR: docs/tax/TAX-CLOUD-SAAS-ADR-001.md
- Notification 89 traceability: docs/tax/NOTIFICATION-89-VAT-REGISTER-TRACEABILITY.md
- PP30 mapping baseline: docs/tax/PP30-REGULATORY-TRACEABILITY-MATRIX.md
