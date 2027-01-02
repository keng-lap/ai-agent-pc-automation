# Safe Invoice Auto-Correction

## Scope
The first implementation slice exposes deterministic formatting corrections as
auditable candidates. It reuses the reader's existing normalizer and retains
both raw OCR evidence and normalized values.

## Allowed candidates
- Issuer/recipient display-name whitespace normalization.
- Unambiguous date normalization (including Buddhist Era to Gregorian year).
- Explicit head-office/branch-code formatting.
- Currency-label normalization.

## Prohibited automatic changes
Taxpayer IDs, monetary amounts, VAT rates, missing values, document numbers,
tax eligibility, and any ambiguous date or branch value are never guessed or
rewritten. Invalid normalizations are not correction candidates.

## Review boundary
An auto-correction candidate is not a reviewer approval and does not make an
invoice eligible for a VAT register or return. OCR provenance remains recorded.
Material validation issues remain exceptions. The next integration slice must
persist correction events append-only, expose them in the workspace, and use
risk triage/sampling to reduce routine manual review without weakening report
acceptance gates.
