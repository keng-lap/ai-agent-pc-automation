from __future__ import annotations

from dataclasses import dataclass

from agent_backend.tax_invoice_reader.models import (
    ExtractionField,
    InvoiceReadResult,
    DocumentKind,
    ExtractionPath,
    ReviewState,
    SourceLocation,
)
from agent_backend.tax_invoice_auto_correction import (
    build_auto_corrections,
    has_material_exception,
)


def _field(name: str, raw: str, normalized: str | None, issue: str | None = None):
    return ExtractionField(
        field_name=name,
        raw_value=raw,
        normalized_value=normalized,
        confidence=0.98,
        source_text=f"{name}: {raw}",
        location=SourceLocation(1),
        reader_version="test",
        normalization_issue=issue,
    )


def _result(fields, issues=()):
    return InvoiceReadResult(
        source_file_id="source-1",
        original_filename="invoice.png",
        content_sha256="a" * 64,
        media_type="image/png",
        document_kind=DocumentKind.FULL_TAX_INVOICE,
        extraction_path=ExtractionPath.OCR,
        fields=tuple(fields),
        review_state=ReviewState.NEEDS_REVIEW,
        issues=tuple(issues),
        reader_version="test",
        page_count=1,
    )


def test_safe_formatting_candidates_preserve_original_and_source_location():
    result = _result([
        _field("issuer_name", "บริษัท  ตัวอย่าง จำกัด", "บริษัท ตัวอย่าง จำกัด"),
        _field("issue_date", "24/12/2569", "2026-12-24"),
        _field("issuer_branch", "สำนักงานใหญ่", "00000"),
    ])
    corrections = build_auto_corrections(result)
    assert [(item.field_name, item.original_value, item.corrected_value) for item in corrections] == [
        ("issuer_name", "บริษัท  ตัวอย่าง จำกัด", "บริษัท ตัวอย่าง จำกัด"),
        ("issue_date", "24/12/2569", "2026-12-24"),
        ("issuer_branch", "สำนักงานใหญ่", "00000"),
    ]
    assert all(item.page_number == 1 and item.confidence == 0.98 for item in corrections)
    assert result.field("issue_date").raw_value == "24/12/2569"


def test_never_auto_correct_tax_ids_money_or_invalid_values():
    result = _result([
        _field("issuer_tax_id", "0105551234567", "0105551234567"),
        _field("total_amount", "1,070", "1070.00"),
        _field("recipient_name", "Unknown", None, "ambiguous"),
    ])
    assert build_auto_corrections(result) == ()


def test_ocr_provenance_is_not_a_material_exception_but_other_issues_are():
    result = _result([], ("ocr_requires_human_review",))
    assert not has_material_exception(result)
    assert has_material_exception(_result([], ("ocr_requires_human_review", "invalid_issue_date")))
