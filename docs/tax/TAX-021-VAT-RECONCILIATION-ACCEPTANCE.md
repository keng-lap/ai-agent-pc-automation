# TAX-021 — VAT register / ภ.พ.30 reconciliation acceptance suite

- Status: Initial synthetic acceptance contract; statutory calculation and mapping gates remain open.
- Scope: deterministic sales/purchase register projection, human-review gates, provenance, duplicate/failure isolation, scope isolation and replay manifest.
- Data: synthetic records only. No customer invoices, cloud OCR, e-Filing or payment.

## Implemented contract

The acceptance suite exercises `agent_backend.tax_vat_reconciliation`:

1. Only explicitly accepted records with reviewer identity and append-only reviewer event may enter a register.
2. Sales and purchase records remain separate. Purchase rows enter the eligible-input register only when an explicit human decision is `eligible`; unresolved input VAT blocks export and is not counted.
3. Excluded, duplicate, failed and pending-review records never contribute to accepted totals. Pending-review records remain visible as export blockers.
4. Taxpayer, establishment and tax-period scope is exact; out-of-scope records are counted but never projected.
5. Debit/credit notes require an original-document reference. Their signed source amounts are preserved; this module does not infer statutory timing or sign treatment.
6. Every accepted row retains source hash, source file, page, field references, reviewer and reviewer-event identifiers.
7. Totals use `Decimal` without implicit rounding. A rounding policy must be explicitly supplied to the rounding helper.
8. The manifest hash is deterministic for the same scoped rows, source hashes and reviewer events. A changed reviewer event changes the manifest.

## Explicitly not implemented / acceptance blockers

- **No PP30 statutory line calculation is enabled.** TAX-001/#349 remains research-only and has no qualified-practitioner sign-off. The current regulatory matrix marks adjustment signs, rounding order, effective-date treatment and several line interpretations as pending. Do not turn those open questions into code defaults.
- **No tax-rate constant is embedded.** Effective-dated rule selection and signed-off rule records must be integrated when the legal rule register is approved.
- **No automatic input-VAT eligibility decision.** Only an explicit reviewer decision is accepted.
- **No export renderer yet.** Excel/CSV/PDF parity, attachment mapping and export package checksum require the reviewed report contract and renderer work under TAX-016/#370.
- **No persistent review store or Workflow Monitor integration is introduced by this acceptance contract.**

## Verification

Run focused tests:

```powershell
python -m pytest tests/backend/test_tax_vat_reconciliation_acceptance.py -q
```

Full backend CI remains authoritative. TAX-021 must not be marked complete until the signed-off mapping, report renderer, export parity and independent source-to-report reproduction gates are satisfied.
