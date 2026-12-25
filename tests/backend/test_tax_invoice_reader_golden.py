from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_backend.tax_invoice_reader.models import DocumentKind, ReviewState
from agent_backend.tax_invoice_reader.reader import InvoiceReader


GOLDEN_PATH = Path(__file__).parent / "fixtures" / "tax_invoice_golden_v1.json"
GOLDEN_CASES = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


class FixturePDFText:
    def __init__(self, text: str) -> None:
        self.text = text

    def extract_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[str, ...]:
        assert max_pages >= 1
        return (self.text,)


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=lambda case: case["id"])
def test_golden_invoice_fields_and_review_routing(case: dict[str, object]) -> None:
    result = InvoiceReader(pdf_text_backend=FixturePDFText(case["text"])).read(
        b"%PDF synthetic golden fixture",
        filename=f"{case['id']}.pdf",
        media_type="application/pdf",
    )

    assert result.document_kind == DocumentKind(case["class"])
    assert result.review_state == ReviewState(case["expected_review_state"])
    assert set(result.issues) == set(case["expected_issues"])

    actual_fields = {field.field_name: field.normalized_value for field in result.fields}
    for field_name, expected_value in case["expected"].items():
        assert actual_fields.get(field_name) == expected_value, (
            f"{case['id']} field {field_name}: "
            f"expected {expected_value!r}, got {actual_fields.get(field_name)!r}"
        )


def test_golden_dataset_has_unique_ids_and_expected_coverage() -> None:
    ids = [case["id"] for case in GOLDEN_CASES]
    classes = {case["class"] for case in GOLDEN_CASES}
    layouts = {case["layout"] for case in GOLDEN_CASES}

    assert len(ids) == len(set(ids))
    assert {"full_tax_invoice", "simplified_tax_invoice", "debit_note", "credit_note"} <= classes
    assert {
        "thai_labelled_standard",
        "thai_digits_and_ocr_spacing",
        "english_labels",
        "simplified_invoice",
        "debit_note_reference",
        "credit_note_reference",
        "arithmetic_mismatch",
        "invalid_tax_id_and_date",
    } <= layouts
