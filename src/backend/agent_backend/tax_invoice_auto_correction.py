"""Auditable, deterministic invoice field auto-correction candidates.

Only formatting/representation changes already validated by the reader are
eligible. This module never guesses missing values or changes taxpayer IDs,
monetary values, tax rates, or document identity. It does not approve invoices.
"""
from __future__ import annotations

from dataclasses import dataclass

from .tax_invoice_reader.models import ExtractionField, InvoiceReadResult

SAFE_FIELDS = frozenset({
    "issue_date",
    "issuer_branch",
    "recipient_branch",
    "issuer_name",
    "recipient_name",
    "currency",
})


@dataclass(frozen=True)
class AutoCorrection:
    field_name: str
    original_value: str
    corrected_value: str
    rule: str
    page_number: int
    confidence: float


def build_auto_corrections(result: InvoiceReadResult) -> tuple[AutoCorrection, ...]:
    """Return safe formatting corrections with original evidence preserved.

    A candidate is emitted only when the existing deterministic normalizer
    produced a valid, non-empty value and the field is explicitly allowlisted.
    No OCR-confidence threshold is used to turn uncertain data into truth;
    confidence is carried forward for review/triage.
    """
    corrections: list[AutoCorrection] = []
    for item in result.fields:
        if (
            item.field_name not in SAFE_FIELDS
            or item.normalization_issue is not None
            or item.normalized_value is None
            or item.raw_value == item.normalized_value
        ):
            continue
        corrections.append(
            AutoCorrection(
                field_name=item.field_name,
                original_value=item.raw_value,
                corrected_value=item.normalized_value,
                rule=f"deterministic_{item.field_name}_normalization",
                page_number=item.location.page_number,
                confidence=item.confidence,
            )
        )
    return tuple(corrections)


def has_material_exception(result: InvoiceReadResult) -> bool:
    """True when a reader issue other than OCR provenance needs attention."""
    return any(issue != "ocr_requires_human_review" for issue in result.issues)
