from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from agent_backend.tax_invoice_reader.batch import BatchProcessor, BatchState, InputDocument
from agent_backend.tax_invoice_reader.models import (
    DocumentKind,
    OCRLine,
    ReviewEvent,
    ReviewState,
    SourceLocation,
)
from agent_backend.tax_invoice_reader.ocr import PaddleOCRProvider
from agent_backend.tax_invoice_reader.reader import InvoiceReader, ReaderLimits

FULL = """ใบกำกับภาษี
เลขที่ใบกำกับภาษี: INV-2026-001
วันที่: 24/12/2569
ชื่อผู้ประกอบการ: บริษัท ตัวอย่าง จำกัด
เลขประจำตัวผู้เสียภาษี: 0105551234567
สำนักงานใหญ่
ชื่อผู้ซื้อ: บริษัท ผู้ซื้อ จำกัด
เลขประจำตัวผู้เสียภาษีผู้ซื้อ: 0105551234567
มูลค่าสินค้าและบริการ: 1,000.00
อัตราภาษี: 7%
ภาษีมูลค่าเพิ่ม: 70.00
จำนวนเงินรวมทั้งสิ้น: 1,070.00
สกุลเงิน: THB
"""


@dataclass
class FakePDF:
    pages: tuple[str, ...]

    def extract_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[str, ...]:
        assert len(self.pages) <= max_pages
        return self.pages


@dataclass
class FakeRasterizer:
    pages: tuple[bytes, ...]

    def render_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[bytes, ...]:
        assert len(self.pages) <= max_pages
        return self.pages


class FakeOCR:
    def __init__(self, lines: tuple[str, ...], confidence: float = 0.97) -> None:
        self.lines, self.confidence, self.calls = lines, confidence, []

    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]:
        self.calls.append(page_number)
        return tuple(
            OCRLine(
                line,
                self.confidence,
                SourceLocation(page_number, ((1.0, 2.0), (3.0, 4.0))),
            )
            for line in self.lines
        )


def test_document_number_and_issue_date_on_same_line_are_both_extracted() -> None:
    text = FULL.replace(
        "เลขที่ใบกำกับภาษี: INV-2026-001\nวันที่: 24/12/2569",
        "เลขที่เอกสาร: INV-P2027-0002 วันที่ออกเอกสาร: 2027-03-02",
    )
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF same-line-labels", filename="invoice.pdf", media_type="application/pdf"
    )
    assert result.field("document_number").raw_value == "INV-P2027-0002"
    assert result.field("document_number").normalized_value == "INV-P2027-0002"
    assert result.field("issue_date").raw_value == "2027-03-02"
    assert result.field("issue_date").normalized_value == "2027-03-02"


def test_native_pdf_extracts_fields_and_reconciles() -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((FULL,))).read(
        b"%PDF native", filename="invoice.pdf", media_type="application/pdf"
    )
    assert result.document_kind == DocumentKind.FULL_TAX_INVOICE
    assert result.review_state == ReviewState.READY
    assert result.extraction_path.value == "pdf_text"
    assert result.field("document_number").normalized_value == "INV-2026-001"
    assert result.field("issuer_tax_id").normalized_value == "0105551234567"
    assert result.field("issuer_name").normalized_value == "บริษัท ตัวอย่าง จำกัด"
    assert result.field("recipient_name").normalized_value == "บริษัท ผู้ซื้อ จำกัด"
    assert result.field("issue_date").normalized_value == "2026-12-24"
    assert result.field("tax_rate").normalized_value == "7.00"
    assert result.field("currency").normalized_value == "THB"
    assert result.field("total_amount").normalized_value == "1070.00"
    assert result.field("total_amount").location.page_number == 1


def test_tax_ids_are_extracted_when_values_are_on_the_following_line() -> None:
    seller_tax_id = "0105559999996"
    buyer_tax_id = "0105560000042"
    text = """ใบกำกับภาษี
เลขที่ใบกำกับภาษี: INV-P2027-0002
วันที่ออกเอกสาร: 2027-03-02
ชื่อผู้ประกอบการ:
บริษัท ตัวอย่างเทคโนโลยี จำกัด (สำนักงานใหญ่)
เลขประจำตัวผู้เสียภาษี:
0105559999996
สำนักงานใหญ่
ชื่อผู้ซื้อ:
บริษัท ดีเอ็นเตอร์ไพรส์ จำกัด
เลขประจำตัวผู้เสียภาษีผู้ซื้อ:
0105560000042
มูลค่าสินค้าและบริการ: 1,000.00
อัตราภาษี: 7%
ภาษีมูลค่าเพิ่ม: 70.00
จำนวนเงินรวมทั้งสิ้น: 1,070.00
"""
    result = InvoiceReader(ocr_provider=FakeOCR(tuple(text.splitlines()))).read(
        b"synthetic-multiline-party-tax-ids", filename="invoice.png", media_type="image/png"
    )
    assert result.field("issuer_name").normalized_value == "บริษัท ตัวอย่างเทคโนโลยี จำกัด (สำนักงานใหญ่)"
    assert result.field("issuer_tax_id").normalized_value == seller_tax_id
    assert result.field("issuer_tax_id").source_text == "เลขประจำตัวผู้เสียภาษี:" + "\n" + seller_tax_id
    assert result.field("recipient_name").normalized_value == "บริษัท ดีเอ็นเตอร์ไพรส์ จำกัด"
    assert result.field("recipient_tax_id").normalized_value == buyer_tax_id
    assert result.field("recipient_tax_id").source_text == "เลขประจำตัวผู้เสียภาษีผู้ซื้อ:" + "\n" + buyer_tax_id


def test_name_normalizer_removes_leaked_customer_label_prefix() -> None:
    normalized, issue = InvoiceReader()._normalize_with_issue(
        "recipient_name", "/ ลูกค้า: นายสมชาย ใจดี"
    )
    assert normalized == "นายสมชาย ใจดี"
    assert issue is None


@pytest.mark.parametrize("raw", ["ชื่อ : นาย ก", "ชื่อ:นาย ก", "ชื่อ  :  นาย ก"])
def test_name_normalizer_removes_generic_name_label_prefix(raw: str) -> None:
    normalized, issue = InvoiceReader()._normalize_with_issue("recipient_name", raw)
    assert normalized == "นาย ก"
    assert issue is None


def test_name_normalizer_preserves_label_word_inside_company_name() -> None:
    normalized, issue = InvoiceReader()._normalize_with_issue(
        "recipient_name", "บริษัท ลูกค้าไทย จำกัด"
    )
    assert normalized == "บริษัท ลูกค้าไทย จำกัด"
    assert issue is None


def test_buyer_customer_label_preserves_company_name() -> None:
    company = "บริษัท เอไอ เอเจนท์ ออโตเมชั่น จำกัด"
    text = FULL.replace(
        "ชื่อผู้ซื้อ: บริษัท ผู้ซื้อ จำกัด",
        f"ผู้ซื้อ / ลูกค้า: {company}",
    )
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF buyer-customer-label",
        filename="buyer-customer.pdf",
        media_type="application/pdf",
    )
    field = result.field("recipient_name")
    assert field is not None
    assert field.raw_value == company
    assert field.normalized_value == company
    assert field.source_text == f"ผู้ซื้อ / ลูกค้า: {company}"


def test_thai_digits_preserve_raw_value_and_normalize_date() -> None:
    text = FULL.replace("24/12/2569", "๒๔/๑๒/๒๕๖๙")
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF thai", filename="invoice.pdf", media_type="application/pdf"
    )
    assert result.field("issue_date").raw_value == "๒๔/๑๒/๒๕๖๙"
    assert result.field("issue_date").normalized_value == "2026-12-24"


def test_ocr_inserted_spaces_inside_thai_labels_are_tolerated() -> None:
    spaced = (
        FULL.replace("เลขที่ใบกำกับภาษี", "เลข ที่ ใบ กำ กับ ภาษี")
        .replace("วันที่", "วัน ที่")
        .replace("ชื่อผู้ประกอบการ", "ชื่อ ผู้ ประกอบ การ")
        .replace("เลขประจำตัวผู้เสียภาษี", "เลข ประ จำ ตัว ผู้ เสีย ภาษี")
        .replace("มูลค่าสินค้าและบริการ", "มูล ค่า สิน ค้า และ บริ การ")
        .replace("ภาษีมูลค่าเพิ่ม", "ภาษี มูล ค่า เพิ่ม")
        .replace("จำนวนเงินรวมทั้งสิ้น", "จำนวน เงิน รวม ทั้ง สิ้น")
    )
    result = InvoiceReader(ocr_provider=FakeOCR(tuple(spaced.splitlines()))).read(
        b"synthetic-spaced-ocr", filename="invoice.png", media_type="image/png"
    )
    assert result.document_kind == DocumentKind.FULL_TAX_INVOICE
    assert result.field("document_number").normalized_value == "INV-2026-001"
    assert result.field("issue_date").normalized_value == "2026-12-24"
    assert result.field("issuer_tax_id").normalized_value == "0105551234567"
    assert result.field("taxable_base").normalized_value == "1000.00"
    assert result.field("vat_amount").normalized_value == "70.00"
    assert result.field("total_amount").normalized_value == "1070.00"



@pytest.mark.parametrize(
    "label_line,value_line",
    [
        ("รวมเป็นเงินก่อนภาษี: 1,000.00", None),
        ("รวมเป็นเงินก่อนภาษี", "1,000.00"),
        ("รวม เป็น เงิน ก่อน ภาษี", "1,000.00"),
    ],
)
def test_taxable_base_extracts_common_thai_label_on_same_or_following_line(
    label_line: str, value_line: str | None
) -> None:
    lines = FULL.replace("มูลค่าสินค้าและบริการ: 1,000.00", label_line)
    if value_line is not None:
        lines = lines.replace(label_line, f"{label_line}\n{value_line}")
    result = InvoiceReader(ocr_provider=FakeOCR(tuple(lines.splitlines()))).read(
        b"synthetic-taxable-base-label",
        filename="invoice.png",
        media_type="image/png",
    )
    field = result.field("taxable_base")
    assert field is not None
    assert field.normalized_value == "1000.00"
    assert "รวม" in field.source_text

def test_scanned_pdf_uses_local_ocr_and_preserves_polygon() -> None:
    ocr = FakeOCR(tuple(FULL.splitlines()))
    result = InvoiceReader(
        pdf_text_backend=FakePDF(("",)),
        pdf_rasterizer=FakeRasterizer((b"png",)),
        ocr_provider=ocr,
    ).read(b"%PDF scanned", filename="scan.pdf", media_type="application/pdf")
    assert result.extraction_path.value == "ocr"
    assert result.document_kind == DocumentKind.FULL_TAX_INVOICE
    assert ocr.calls == [1]
    assert result.field("document_number").location.polygon == ((1.0, 2.0), (3.0, 4.0))


def test_mixed_pdf_pages_keep_native_text_and_ocr_paths() -> None:
    ocr = FakeOCR(tuple(FULL.splitlines()))
    result = InvoiceReader(
        pdf_text_backend=FakePDF((FULL, "")),
        pdf_rasterizer=FakeRasterizer((b"native-page", b"scanned-page")),
        ocr_provider=ocr,
    ).read(b"%PDF mixed", filename="mixed.pdf", media_type="application/pdf")
    assert result.extraction_path.value == "mixed"
    assert result.page_count == 2
    assert ocr.calls == [2]


def test_scanned_pdf_without_local_ocr_fails_closed() -> None:
    reader = InvoiceReader(pdf_text_backend=FakePDF(("",)))
    with pytest.raises(RuntimeError, match="local PDF rasterizer and OCR"):
        reader.read(b"%PDF scanned", filename="scan.pdf", media_type="application/pdf")


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("ใบกำกับภาษีอย่างย่อ", DocumentKind.SIMPLIFIED_TAX_INVOICE),
        ("ใบเพิ่มหนี้", DocumentKind.DEBIT_NOTE),
        ("ใบลดหนี้", DocumentKind.CREDIT_NOTE),
        ("ใบกำกับภาษี", DocumentKind.FULL_TAX_INVOICE),
    ],
)
def test_document_classification(title: str, kind: DocumentKind) -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((title + "\n" + FULL,))).read(
        b"%PDF kind", filename="invoice.pdf", media_type="application/pdf"
    )
    assert result.document_kind == kind


def test_amount_mismatch_requires_review_without_rewriting_source() -> None:
    result = InvoiceReader(
        pdf_text_backend=FakePDF((FULL.replace("1,070.00", "1,071.00"),))
    ).read(b"%PDF mismatch", filename="invoice.pdf", media_type="application/pdf")
    assert result.review_state == ReviewState.NEEDS_REVIEW
    assert "amounts_do_not_reconcile" in result.issues
    assert result.field("total_amount").raw_value == "1,071.00"


def test_high_confidence_ocr_still_requires_human_review() -> None:
    result = InvoiceReader(ocr_provider=FakeOCR(tuple(FULL.splitlines()), 0.99)).read(
        b"synthetic-high-confidence", filename="invoice.png", media_type="image/png"
    )
    assert result.review_state == ReviewState.NEEDS_REVIEW
    assert "ocr_requires_human_review" in result.issues


def test_tesseract_style_thai_unicode_variants_still_extract_critical_fields() -> None:
    lines = (
        "ใบคําคับภาษี",
        "เลขที่ใบคําคับภาษี:INV-2569-0001",
        "วันที่:24/12/2569",
        "ชื่อผู้ประกอบการ:บริษัทตัวอย่างทดสอบจํากัด",
        "เลขประจําตัวผู้เสียภาษี:0105551234567",
        "สํานักงานใหญ่",
        "ชื่อผู้ซื้อ:บริษัทลูกค้าทดสอบจํากัด",
        "เลขประจําตัวผู้เสียภาษีผู้ซื้อ:0105551234567",
        "มูลค่าสินค้าและบริการ:1,000.00",
        "อัตราภาษี:7%",
        "ภาษีมูลค่าเพิ่ม:70.00",
        "จํานวนเงินรวมทั้งสิ้น:1,070.00",
        "สคุลเงิน:THB",
    )
    result = InvoiceReader(ocr_provider=FakeOCR(lines, 0.94)).read(
        b"synthetic-tesseract-style", filename="invoice.png", media_type="image/png"
    )
    assert result.document_kind == DocumentKind.FULL_TAX_INVOICE
    assert result.field("document_number").normalized_value == "INV-2569-0001"
    assert result.field("issuer_tax_id").normalized_value == "0105551234567"
    assert result.field("recipient_tax_id").normalized_value == "0105551234567"
    assert result.field("issuer_name").normalized_value == "บริษัทตัวอย่างทดสอบจำกัด"
    assert result.field("taxable_base").normalized_value == "1000.00"
    assert result.field("vat_amount").normalized_value == "70.00"
    assert result.field("total_amount").normalized_value == "1070.00"
    assert result.review_state == ReviewState.NEEDS_REVIEW


def test_low_confidence_ocr_requires_review() -> None:
    result = InvoiceReader(ocr_provider=FakeOCR(tuple(FULL.splitlines()), 0.4)).read(
        b"png", filename="invoice.png", media_type="image/png"
    )
    assert result.review_state == ReviewState.NEEDS_REVIEW


def test_invalid_tax_id_requires_review() -> None:
    text = FULL.replace("0105551234567", "0105551234568")
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF invalid-tax-id", filename="invoice.pdf", media_type="application/pdf"
    )
    assert "invalid_issuer_tax_id" in result.issues
    assert result.review_state == ReviewState.NEEDS_REVIEW


def test_correction_is_append_only_and_file_bound() -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((FULL,))).read(
        b"%PDF correction", filename="invoice.pdf", media_type="application/pdf"
    )
    event = ReviewEvent(
        "r1", result.source_file_id, "total_amount", "1070.00", "1070.00",
        "reviewer-test", "checked", "2026-12-24T10:00:00+07:00"
    )
    corrected = result.with_review_event(event)
    assert result.review_events == ()
    assert corrected.field("total_amount").raw_value == "1,070.00"
    assert corrected.corrected_value("total_amount") == "1070.00"
    with pytest.raises(ValueError, match="different source"):
        result.with_review_event(
            ReviewEvent("r2", "other-file", "total_amount", None, "1",
                        "reviewer-test", "bad", "now")
        )
    with pytest.raises(ValueError, match="stale previous"):
        result.with_review_event(
            ReviewEvent("r3", result.source_file_id, "total_amount", "wrong", "2",
                        "reviewer-test", "stale", "now")
        )


def test_batch_continues_after_bad_file_and_marks_duplicate() -> None:
    batch = BatchProcessor(InvoiceReader(pdf_text_backend=FakePDF((FULL,)))).process(
        (
            InputDocument("invoice.pdf", "application/pdf", b"%PDF one"),
            InputDocument("bad.exe", "application/octet-stream", b"bad"),
            InputDocument("copy.pdf", "application/pdf", b"%PDF one"),
        ),
        batch_id="synthetic-batch-001",
    )
    assert batch.state == BatchState.COMPLETED_WITH_EXCEPTIONS
    assert batch.duplicate_count == 1
    assert [item.state for item in batch.items] == ["ready", "failed", "duplicate_candidate"]


def test_mime_and_extension_must_match() -> None:
    reader = InvoiceReader(pdf_text_backend=FakePDF((FULL,)))
    with pytest.raises(ValueError, match="extension mismatch"):
        reader.read(b"%PDF wrong", filename="invoice.png", media_type="application/pdf")


def test_oversize_and_unknown_media_are_rejected_before_parser() -> None:
    reader = InvoiceReader(
        pdf_text_backend=FakePDF((FULL,)), limits=ReaderLimits(max_file_bytes=4)
    )
    with pytest.raises(ValueError, match="file size"):
        reader.read(b"12345", filename="invoice.pdf", media_type="application/pdf")
    with pytest.raises(ValueError, match="media type"):
        reader.read(b"x", filename="invoice.bin", media_type="application/octet-stream")


def test_paddle_adapter_reads_result_objects_and_preserves_box() -> None:
    class ResultObject:
        def __init__(self) -> None:
            self.json = {
                "res": {
                    "rec_texts": ["ใบกำกับภาษี"],
                    "rec_scores": [0.92],
                    "rec_polys": [[[1, 2], [3, 2], [3, 4], [1, 4]]],
                }
            }

    class Engine:
        def predict(self, image):
            assert image == b"decoded"
            return [ResultObject()]

    provider = PaddleOCRProvider(Engine(), lambda raw: b"decoded")
    lines = provider.recognize(b"image", page_number=4)
    assert lines[0].text == "ใบกำกับภาษี"
    assert lines[0].confidence == 0.92
    assert lines[0].location.page_number == 4
    assert lines[0].location.polygon == (
        (1.0, 2.0), (3.0, 2.0), (3.0, 4.0), (1.0, 4.0)
    )



def test_field_provenance_versions_and_timestamp_are_explicit_and_reproducible() -> None:
    fixed_time = datetime(2026, 12, 25, 10, 30, tzinfo=UTC)
    reader = InvoiceReader(
        pdf_text_backend=FakePDF((FULL,)),
        clock=lambda: fixed_time,
    )
    first = reader.read(
        b"%PDF deterministic", filename="invoice.pdf", media_type="application/pdf",
        source_file_id="source-001",
    )
    replay = reader.read(
        b"%PDF deterministic", filename="invoice.pdf", media_type="application/pdf",
        source_file_id="source-001",
    )
    field = first.field("issue_date")
    assert first.processed_at == "2026-12-25T10:30:00+00:00"
    assert first.schema_version == replay.schema_version
    assert first.normalizer_version == replay.normalizer_version
    assert field.normalizer_version == first.normalizer_version
    assert field.reader_version == first.reader_version
    assert field.raw_value == "24/12/2569"
    assert field.source_text == "วันที่: 24/12/2569"
    assert field.location.page_number == 1
    assert field.normalized_value == replay.field("issue_date").normalized_value
    assert first.content_sha256 == replay.content_sha256


def test_ambiguous_date_is_not_silently_normalized() -> None:
    text = FULL.replace("24/12/2569", "01/02/2569")
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF ambiguous-date", filename="invoice.pdf", media_type="application/pdf"
    )
    field = result.field("issue_date")
    assert field.raw_value == "01/02/2569"
    assert field.normalized_value is None
    assert field.normalization_issue == "ambiguous_date_order"
    assert "invalid_issue_date" in result.issues
    assert result.review_state == ReviewState.NEEDS_REVIEW


@pytest.mark.parametrize(
    ("field_name", "raw", "reason"),
    [
        ("taxable_base", "1,00.00", "invalid_decimal_format"),
        ("vat_amount", "70.123", "invalid_decimal_format"),
        ("total_amount", "1,070.00", None),
        ("issue_date", "31/13/2569", "invalid_calendar_date"),
        ("issue_date", "1/2/69", "unsupported_year_width"),
        ("issuer_branch", "สาขาไม่ทราบ", "invalid_branch_code"),
        ("tax_rate", "seven percent", "invalid_rate_format"),
        ("currency", "JPY", "unsupported_currency"),
    ],
)
def test_normalization_returns_explicit_stable_reason_codes(
    field_name: str, raw: str, reason: str | None
) -> None:
    value, issue = InvoiceReader()._normalize_with_issue(field_name, raw)
    assert issue == reason
    if field_name == "total_amount":
        assert value == "1070.00"
    elif reason is not None:
        assert value is None


@pytest.mark.parametrize(
    ("raw", "order", "calendar", "expected"),
    [
        ("02/01/2570", "dmy", "be", "2027-01-02"),
        ("01/02/2027", "mdy", "ce", "2027-01-02"),
        ("2027-01-02", "ymd", "ce", "2027-01-02"),
        ("02/01/2570", "auto", "auto", None),
    ],
)
def test_configurable_invoice_date_parsing(raw, order, calendar, expected) -> None:
    reader = InvoiceReader(date_order=order, calendar=calendar)
    value, issue = reader._normalize_with_issue("issue_date", raw)
    assert value == expected
    assert issue == ("ambiguous_date_order" if expected is None else None)


def test_configured_date_order_does_not_silently_accept_wrong_calendar() -> None:
    reader = InvoiceReader(date_order="dmy", calendar="ce")
    value, issue = reader._normalize_with_issue("issue_date", "02/01/2570")
    assert value is None
    assert issue == "calendar_year_mismatch"


def test_naive_reader_clock_is_rejected() -> None:
    reader = InvoiceReader(
        pdf_text_backend=FakePDF((FULL,)),
        clock=lambda: datetime(2026, 12, 25, 10, 30),
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        reader.read(b"%PDF naive-clock", filename="invoice.pdf", media_type="application/pdf")



def test_unrecognized_issuer_branch_is_preserved_and_requires_review() -> None:
    text = FULL.replace("สำนักงานใหญ่", "สาขาไม่ทราบ")
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF invalid-branch", filename="invoice.pdf", media_type="application/pdf"
    )
    field = result.field("issuer_branch")
    assert field.raw_value == "สาขาไม่ทราบ"
    assert field.normalized_value is None
    assert field.normalization_issue == "invalid_branch_code"
    assert "invalid_issuer_branch" in result.issues
    assert result.review_state == ReviewState.NEEDS_REVIEW


def test_tesseract_provider_parses_lines_and_preserves_page_region(monkeypatch) -> None:
    from types import SimpleNamespace

    from agent_backend.tax_invoice_reader import ocr
    from agent_backend.tax_invoice_reader.ocr import TesseractOCRProvider

    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num"
        "\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t95\tใบกำกับ\n"
        "5\t1\t1\t1\t1\t2\t45\t20\t20\t12\t85\tภาษี\n"
        "5\t1\t1\t1\t2\t1\t10\t50\t20\t10\t-1\t\n"
    )
    from pathlib import Path

    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        assert Path(args[1]).is_file()
        assert Path(args[1]).read_bytes() == b"synthetic-image"
        return SimpleNamespace(returncode=0, stdout=tsv, stderr="")

    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    lines = TesseractOCRProvider("C:/Tools/Tesseract-OCR/tesseract.exe").recognize(
        b"synthetic-image", page_number=3
    )

    assert len(lines) == 1
    assert lines[0].text == "ใบกำกับภาษี"
    assert lines[0].confidence == pytest.approx(0.9)
    assert lines[0].location.page_number == 3
    assert lines[0].location.polygon == (
        (10.0, 20.0), (65.0, 20.0), (65.0, 32.0), (10.0, 32.0)
    )
    assert captured["args"][2:] == ["stdout", "-l", "tha+eng", "--psm", "6", "tsv"]
    assert captured["kwargs"]["check"] is False
    assert captured["kwargs"]["timeout"] == 45.0
    assert captured["kwargs"]["capture_output"] is True


def test_tesseract_provider_rejects_empty_images_and_invalid_configuration() -> None:
    from agent_backend.tax_invoice_reader.ocr import TesseractOCRProvider

    with pytest.raises(ValueError, match="executable path"):
        TesseractOCRProvider("")
    with pytest.raises(ValueError, match="timeout"):
        TesseractOCRProvider("tesseract", timeout_seconds=0)
    with pytest.raises(ValueError, match="image bytes"):
        TesseractOCRProvider("tesseract").recognize(b"", page_number=1)


def test_tesseract_provider_converts_timeout_and_process_errors(monkeypatch) -> None:
    from types import SimpleNamespace

    from agent_backend.tax_invoice_reader import ocr
    from agent_backend.tax_invoice_reader.ocr import TesseractOCRProvider

    def timeout(*args, **kwargs):
        raise ocr.subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(ocr.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="timed out"):
        TesseractOCRProvider("tesseract", timeout_seconds=2).recognize(
            b"synthetic", page_number=1
        )

    monkeypatch.setattr(
        ocr.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="private"),
    )
    with pytest.raises(RuntimeError, match="OCR failed"):
        TesseractOCRProvider("tesseract").recognize(b"synthetic", page_number=1)


def test_tesseract_provider_converts_missing_executable_without_leaking_details(monkeypatch) -> None:
    from agent_backend.tax_invoice_reader import ocr
    from agent_backend.tax_invoice_reader.ocr import TesseractOCRProvider

    def missing(*args, **kwargs):
        raise FileNotFoundError("private executable path")

    monkeypatch.setattr(ocr.subprocess, "run", missing)
    with pytest.raises(RuntimeError, match="could not be started") as error:
        TesseractOCRProvider("missing-tesseract").recognize(b"synthetic", page_number=1)
    assert "private executable path" not in str(error.value)

def test_name_extraction_trace_identifies_split_label_without_logging_invoice_text(monkeypatch) -> None:
    from agent_backend.runtime_diagnostics import (
        reset_tax_invoice_name_trace_context,
        set_enabled,
        set_tax_invoice_name_trace_context,
    )
    from agent_backend.tax_invoice_reader import reader as reader_module

    captured = []
    monkeypatch.setattr(reader_module, "emit_event", lambda **kwargs: captured.append(kwargs))
    set_enabled(True)
    trace_token = set_tax_invoice_name_trace_context(
        "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21", 7
    )
    try:
        lines = (
            "ใบกำกับภาษี",
            "ชื่อ ผู้ ประกอบ การ:",
            "บริษัทตัวอย่างทดสอบ จำกัด",
            "เลขประจำตัวผู้เสียภาษี: 0105551234567",
        )
        result = InvoiceReader(ocr_provider=FakeOCR(lines)).read(
            b"synthetic-name-trace",
            filename="invoice.png",
            media_type="image/png",
        )
        event = next(
            item for item in captured
            if item["fields"].get("field_code") == "issuer_name"
        )
        assert event["fields"]["match_status"] == "MATCHED_NEXT_LINE"
        assert result.field("issuer_name").normalized_value == "บริษัทตัวอย่างทดสอบ จำกัด"
        assert event["fields"]["document_index"] == 7
        assert event["fields"]["label_line_indexes"] == "1"
        assert event["fields"]["name_candidate_line_indexes"] == "2"
        assert "บริษัทตัวอย่างทดสอบ" not in str(event["fields"])
        assert "0105551234567" not in str(event["fields"])
    finally:
        reset_tax_invoice_name_trace_context(trace_token)
        set_enabled(False)



def test_name_extraction_keeps_searching_after_diagnostic_line_limit() -> None:
    lines = tuple(["metadata"] * 205 + ["ชื่อผู้ประกอบการ: บริษัทตัวอย่าง จำกัด"])
    result = InvoiceReader(ocr_provider=FakeOCR(lines)).read(
        b"synthetic-long-document",
        filename="invoice.png",
        media_type="image/png",
    )
    assert result.field("issuer_name").normalized_value == "บริษัทตัวอย่าง จำกัด"



def test_name_extraction_does_not_treat_next_field_label_as_company_name() -> None:
    lines = (
        "ชื่อผู้ประกอบการ:",
        "เลขประจำตัวผู้เสียภาษี: 0105551234567",
        "สำนักงานใหญ่",
        "ชื่อผู้ซื้อ:",
        "เลขที่เอกสาร: INV-001",
    )
    result = InvoiceReader(ocr_provider=FakeOCR(lines)).read(
        b"synthetic-label-only",
        filename="invoice.png",
        media_type="image/png",
    )
    assert result.field("issuer_name") is None
    assert result.field("recipient_name") is None


def test_name_extraction_keeps_inline_value_preferred_over_next_line() -> None:
    lines = (
        "ชื่อผู้ประกอบการ: บริษัทอินไลน์ จำกัด",
        "บริษัทชื่ออื่น จำกัด",
    )
    result = InvoiceReader(ocr_provider=FakeOCR(lines)).read(
        b"synthetic-inline-name",
        filename="invoice.png",
        media_type="image/png",
    )
    assert result.field("issuer_name").normalized_value == "บริษัทอินไลน์ จำกัด"


def test_sales_party_and_taxable_base_fields_extract_when_labels_and_values_are_split():
    lines = (
        "ใบกำกับภาษี",
        "ชื่อผู้ประกอบการ: บริษัท ผู้ขาย จำกัด",
        "เลขประจำตัวผู้เสียภาษี: 0105551234583",
        "ชื่อผู้ซื้อ:",
        "บริษัท ลูกค้า จำกัด",
        "เลขประจำตัวผู้เสียภาษี:",
        "0105551234567",
        "สถานประกอบการ",
        "สำนักงานใหญ่",
        "มูลค่าสินค้าและบริการ",
        "2,000.00",
        "ภาษีมูลค่าเพิ่ม: 140.00",
        "จำนวนเงินรวมทั้งสิ้น: 2,140.00",
    )
    result = InvoiceReader(ocr_provider=FakeOCR(lines)).read(
        b"synthetic-sales-register-multiline",
        filename="sales-multiline.png",
        media_type="image/png",
    )
    assert result.field("issuer_tax_id").normalized_value == "0105551234583"
    assert result.field("recipient_tax_id").normalized_value == "0105551234567"
    assert result.field("recipient_branch").normalized_value == "00000"
    assert result.field("taxable_base").normalized_value == "2000.00"
    assert result.field("recipient_tax_id").source_text == (
        "เลขประจำตัวผู้เสียภาษี:\n0105551234567"
    )
    assert result.field("taxable_base").source_text == (
        "มูลค่าสินค้าและบริการ\n2,000.00"
    )


@pytest.mark.parametrize(
    ("lines", "expected", "source_text"),
    [
        (
            ("ภาษีมูลค่าเพิ่ม 7%: 665.00",),
            "665.00",
            "ภาษีมูลค่าเพิ่ม 7%: 665.00",
        ),
        (
            ("ภาษีมูลค่าเพิ่ม 7%:", "665.00"),
            "665.00",
            "ภาษีมูลค่าเพิ่ม 7%:\n665.00",
        ),
        (
            ("ภาษีมูลค่าเพิ่ม", "7%", "665.00"),
            "665.00",
            "ภาษีมูลค่าเพิ่ม\n7%\n665.00",
        ),
    ],
)
def test_vat_amount_is_extracted_after_separate_seven_percent_rate(
    lines, expected, source_text
) -> None:
    result = InvoiceReader(ocr_provider=FakeOCR(lines, 0.96)).read(
        b"synthetic-vat-amount-after-rate",
        filename="vat-amount.png",
        media_type="image/png",
    )
    field = result.field("vat_amount")
    assert field is not None
    assert field.raw_value == expected
    assert field.normalized_value == expected
    assert field.source_text == source_text
    assert result.field("tax_rate") is None or result.field("tax_rate").normalized_value == "7.00"
