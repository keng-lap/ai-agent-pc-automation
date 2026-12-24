from __future__ import annotations
from dataclasses import dataclass
import pytest
from agent_backend.tax_invoice_reader.batch import BatchProcessor, BatchState, InputDocument
from agent_backend.tax_invoice_reader.models import DocumentKind, OCRLine, ReviewEvent, ReviewState, SourceLocation
from agent_backend.tax_invoice_reader.reader import InvoiceReader, ReaderLimits

FULL = """ใบกำกับภาษี
เลขที่ใบกำกับภาษี: INV-2026-001
วันที่: 24/12/2569
เลขประจำตัวผู้เสียภาษี: 0105551234567
สำนักงานใหญ่
มูลค่าสินค้าและบริการ: 1,000.00
ภาษีมูลค่าเพิ่ม: 70.00
จำนวนเงินรวมทั้งสิ้น: 1,070.00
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
        return tuple(OCRLine(line, self.confidence,
                             SourceLocation(page_number, ((1.0, 2.0), (3.0, 4.0))))
                     for line in self.lines)

def test_native_pdf_extracts_fields_and_reconciles() -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((FULL,))).read(
        b"%PDF native", filename="invoice.pdf", media_type="application/pdf")
    assert result.document_kind == DocumentKind.FULL_TAX_INVOICE
    assert result.review_state == ReviewState.READY
    assert result.extraction_path.value == "pdf_text"
    assert result.field("document_number").normalized_value == "INV-2026-001"
    assert result.field("issuer_tax_id").normalized_value == "0105551234567"
    assert result.field("total_amount").normalized_value == "1070.00"
    assert result.field("total_amount").location.page_number == 1

def test_thai_digits_preserve_raw_value_and_normalize() -> None:
    text = FULL.replace("24/12/2569", "๒๔/๑๒/๒๕๖๙")
    result = InvoiceReader(pdf_text_backend=FakePDF((text,))).read(
        b"%PDF thai", filename="invoice.pdf", media_type="application/pdf")
    assert result.field("issue_date").raw_value == "๒๔/๑๒/๒๕๖๙"
    assert result.field("issue_date").normalized_value == "24/12/2569"

def test_scanned_pdf_uses_local_ocr_and_preserves_polygon() -> None:
    ocr = FakeOCR(tuple(FULL.splitlines()))
    result = InvoiceReader(pdf_text_backend=FakePDF(("",)),
                           pdf_rasterizer=FakeRasterizer((b"png",)),
                           ocr_provider=ocr).read(
        b"%PDF scanned", filename="scan.pdf", media_type="application/pdf")
    assert result.extraction_path.value == "ocr"
    assert result.document_kind == DocumentKind.FULL_TAX_INVOICE
    assert ocr.calls == [1]
    assert result.field("document_number").location.polygon == ((1.0, 2.0), (3.0, 4.0))

@pytest.mark.parametrize(("title", "kind"), [
    ("ใบกำกับภาษีอย่างย่อ", DocumentKind.SIMPLIFIED_TAX_INVOICE),
    ("ใบเพิ่มหนี้", DocumentKind.DEBIT_NOTE),
    ("ใบลดหนี้", DocumentKind.CREDIT_NOTE),
    ("ใบกำกับภาษี", DocumentKind.FULL_TAX_INVOICE),
])
def test_document_classification(title: str, kind: DocumentKind) -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((title + "\n" + FULL,))).read(
        b"%PDF kind", filename="invoice.pdf", media_type="application/pdf")
    assert result.document_kind == kind

def test_amount_mismatch_requires_review_without_rewriting_source() -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((FULL.replace("1,070.00", "1,071.00"),))).read(
        b"%PDF mismatch", filename="invoice.pdf", media_type="application/pdf")
    assert result.review_state == ReviewState.NEEDS_REVIEW
    assert "amounts_do_not_reconcile" in result.issues
    assert result.field("total_amount").raw_value == "1,071.00"

def test_low_confidence_ocr_requires_review() -> None:
    result = InvoiceReader(ocr_provider=FakeOCR(tuple(FULL.splitlines()), 0.4)).read(
        b"png", filename="invoice.png", media_type="image/png")
    assert result.review_state == ReviewState.NEEDS_REVIEW

def test_correction_is_append_only_and_file_bound() -> None:
    result = InvoiceReader(pdf_text_backend=FakePDF((FULL,))).read(
        b"%PDF correction", filename="invoice.pdf", media_type="application/pdf")
    event = ReviewEvent("r1", result.source_file_id, "total_amount", "1070.00",
                        "1070.00", "reviewer-test", "checked", "2026-12-24T10:00:00+07:00")
    corrected = result.with_review_event(event)
    assert result.review_events == ()
    assert corrected.field("total_amount").raw_value == "1,070.00"
    assert corrected.corrected_value("total_amount") == "1070.00"
    with pytest.raises(ValueError, match="different source"):
        result.with_review_event(ReviewEvent("r2", "other-file", "total_amount", None,
                                             "1", "reviewer-test", "bad", "now"))

def test_batch_continues_after_bad_file_and_marks_duplicate() -> None:
    batch = BatchProcessor(InvoiceReader(pdf_text_backend=FakePDF((FULL,)))).process(
        (InputDocument("invoice.pdf", "application/pdf", b"%PDF one"),
         InputDocument("bad.exe", "application/octet-stream", b"bad"),
         InputDocument("copy.pdf", "application/pdf", b"%PDF one")),
        batch_id="synthetic-batch-001")
    assert batch.state == BatchState.COMPLETED_WITH_EXCEPTIONS
    assert batch.duplicate_count == 1
    assert [item.state for item in batch.items] == ["ready", "failed", "duplicate_candidate"]

def test_oversize_and_unknown_media_are_rejected_before_parser() -> None:
    reader = InvoiceReader(pdf_text_backend=FakePDF((FULL,)), limits=ReaderLimits(max_file_bytes=4))
    with pytest.raises(ValueError, match="file size"):
        reader.read(b"12345", filename="invoice.pdf", media_type="application/pdf")
    with pytest.raises(ValueError, match="unsupported media"):
        reader.read(b"x", filename="invoice.bin", media_type="application/octet-stream")
