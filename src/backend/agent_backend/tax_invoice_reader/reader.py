"""Deterministic Thai VAT invoice reader orchestration."""
from __future__ import annotations
import hashlib
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Protocol
from .models import (DocumentKind, ExtractionField, ExtractionPath, InvoiceReadResult,
                     OCRLine, PageContent, ReviewState, SourceLocation)
from .ocr import OCRProvider, PdfRasterizer

READER_VERSION = "tax-invoice-reader-poc/0.1.0"
SUPPORTED_MEDIA_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/tiff", "image/webp"}
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
FIELD_PATTERNS: dict[str, tuple[str, ...]] = {
    "document_number": (r"(?:เลขที่ใบกำกับภาษี|เลขที่เอกสาร|เลขที่)\s*[:：#]?\s*([A-Za-z0-9ก-๙/_-]+)",
                        r"(?:Invoice\s*(?:No\.?|Number))\s*[:：#]?\s*([A-Za-z0-9/_-]+)"),
    "issue_date": (r"(?:วันที่|วันเดือนปี)\s*[:：]?\s*([0-9๐-๙]{1,2}[/-][0-9๐-๙]{1,2}[/-][0-9๐-๙]{2,4})",
                   r"(?:Date)\s*[:：]?\s*([0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})"),
    "taxable_base": (r"(?:มูลค่าสินค้าและบริการ|มูลค่าก่อนภาษี|จำนวนเงินก่อนภาษี|Taxable\s*(?:Amount|Base))\s*[:：]?\s*([0-9,]+(?:\.[0-9]{1,2})?)",),
    "vat_amount": (r"(?:ภาษีมูลค่าเพิ่ม|จำนวนภาษี|VAT)\s*[:：]?\s*([0-9,]+(?:\.[0-9]{1,2})?)",),
    "total_amount": (r"(?:จำนวนเงินรวมทั้งสิ้น|รวมทั้งสิ้น|ยอดรวมสุทธิ|Grand\s*Total|Total\s*Amount)\s*[:：]?\s*([0-9,]+(?:\.[0-9]{1,2})?)",),
    "issuer_tax_id": (r"(?:เลขประจำตัวผู้เสียภาษี(?:อากร)?|Tax\s*ID)\s*[:：]?\s*([0-9๐-๙ -]{13,20})",),
    "issuer_branch": (r"(สำนักงานใหญ่|สาขา\s*[0-9๐-๙]{1,5}|Head\s*Office|Branch\s*[0-9]{1,5})",),
    "recipient_tax_id": (r"(?:ผู้ซื้อ|ผู้รับบริการ|เลขประจำตัวผู้เสียภาษีผู้ซื้อ).*?([0-9๐-๙ -]{13,20})",),
    "original_document_reference": (r"(?:อ้างอิงใบกำกับภาษีเดิม|อ้างถึงเอกสารเลขที่|Original\s*(?:Invoice|Document)\s*(?:No\.?|Reference))\s*[:：]?\s*([A-Za-z0-9ก-๙/_-]+)",),
}

class PDFTextBackend(Protocol):
    def extract_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[str, ...]: ...

class PypdfTextBackend:
    """Optional native-text PDF adapter; scanned pages need separate OCR."""
    def extract_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[str, ...]:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("PDF support requires optional pypdf") from exc
        reader = PdfReader(BytesIO(pdf_bytes), strict=True)
        if reader.is_encrypted:
            raise ValueError("encrypted PDFs are not supported")
        if len(reader.pages) > max_pages:
            raise ValueError("PDF page limit exceeded")
        return tuple(page.extract_text() or "" for page in reader.pages)

@dataclass(frozen=True)
class ReaderLimits:
    max_file_bytes: int = 15 * 1024 * 1024
    max_pdf_pages: int = 30
    min_native_text_characters: int = 24
    review_confidence_threshold: float = 0.85

class InvoiceReader:
    def __init__(self, *, pdf_text_backend: PDFTextBackend | None = None,
                 pdf_rasterizer: PdfRasterizer | None = None,
                 ocr_provider: OCRProvider | None = None,
                 limits: ReaderLimits | None = None) -> None:
        self._pdf_text = pdf_text_backend or PypdfTextBackend()
        self._pdf_rasterizer = pdf_rasterizer
        self._ocr = ocr_provider
        self._limits = limits or ReaderLimits()

    def read(self, content: bytes, *, filename: str, media_type: str,
             source_file_id: str | None = None) -> InvoiceReadResult:
        if not content:
            raise ValueError("empty document")
        if len(content) > self._limits.max_file_bytes:
            raise ValueError("file size limit exceeded")
        if media_type not in SUPPORTED_MEDIA_TYPES:
            raise ValueError("unsupported media type")
        allowed_ext = {"pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp"}
        if not filename or filename.rsplit(".", 1)[-1].lower() not in allowed_ext:
            raise ValueError("unsupported file extension")
        digest = hashlib.sha256(content).hexdigest()
        pages = (self._read_pdf_pages(content) if media_type == "application/pdf"
                 else self._read_image_page(content))
        text = "\n".join(page.text for page in pages)
        kind = self._classify(text)
        fields = self._extract_fields(pages)
        issues = self._validate(fields, kind)
        if kind == DocumentKind.UNKNOWN:
            issues.append("unsupported_or_unrecognized_document_type")
        low_confidence = any(f.confidence < self._limits.review_confidence_threshold for f in fields)
        missing_core = any(self._field_value(fields, name) is None
                           for name in ("document_number", "issue_date", "total_amount"))
        state = (ReviewState.UNSUPPORTED if kind == DocumentKind.UNKNOWN else
                 ReviewState.NEEDS_REVIEW if issues or low_confidence or missing_core else
                 ReviewState.READY)
        path = ExtractionPath.OCR if any(p.extraction_path == ExtractionPath.OCR for p in pages) else ExtractionPath.PDF_TEXT
        return InvoiceReadResult(
            source_file_id=source_file_id or digest[:24], original_filename=filename,
            content_sha256=digest, media_type=media_type, document_kind=kind,
            extraction_path=path, fields=tuple(fields), review_state=state,
            issues=tuple(dict.fromkeys(issues)), reader_version=READER_VERSION,
            page_count=len(pages))

    def _read_pdf_pages(self, content: bytes) -> tuple[PageContent, ...]:
        texts = self._pdf_text.extract_pages(content, max_pages=self._limits.max_pdf_pages)
        if not texts:
            raise ValueError("PDF contains no pages")
        if all(len(re.sub(r"\s", "", t)) >= self._limits.min_native_text_characters for t in texts):
            return tuple(PageContent(i + 1, t, ExtractionPath.PDF_TEXT) for i, t in enumerate(texts))
        if self._pdf_rasterizer is None or self._ocr is None:
            raise RuntimeError("scanned PDF requires local PDF rasterizer and OCR provider")
        images = self._pdf_rasterizer.render_pages(content, max_pages=self._limits.max_pdf_pages)
        if len(images) != len(texts):
            raise ValueError("PDF rasterizer page count mismatch")
        pages = []
        for i, image in enumerate(images):
            lines = self._ocr.recognize(image, page_number=i + 1)
            pages.append(PageContent(i + 1, "\n".join(line.text for line in lines),
                                     ExtractionPath.OCR, lines))
        return tuple(pages)

    def _read_image_page(self, content: bytes) -> tuple[PageContent, ...]:
        if self._ocr is None:
            raise RuntimeError("image intake requires a local OCR provider")
        lines = self._ocr.recognize(content, page_number=1)
        return (PageContent(1, "\n".join(line.text for line in lines), ExtractionPath.OCR, lines),)

    @staticmethod
    def _classify(text: str) -> DocumentKind:
        compact = re.sub(r"\s+", "", text).lower()
        if "ใบเพิ่มหนี้" in compact or "debitnote" in compact: return DocumentKind.DEBIT_NOTE
        if "ใบลดหนี้" in compact or "creditnote" in compact: return DocumentKind.CREDIT_NOTE
        if "ใบกำกับภาษีอย่างย่อ" in compact or "simplifiedtaxinvoice" in compact: return DocumentKind.SIMPLIFIED_TAX_INVOICE
        if "ใบกำกับภาษี" in compact or "taxinvoice" in compact: return DocumentKind.FULL_TAX_INVOICE
        return DocumentKind.UNKNOWN

    def _extract_fields(self, pages: tuple[PageContent, ...]) -> list[ExtractionField]:
        output: list[ExtractionField] = []
        for page in pages:
            lines = page.lines or tuple(OCRLine(line, 1.0, SourceLocation(page.page_number))
                                         for line in page.text.splitlines() if line.strip())
            for name, patterns in FIELD_PATTERNS.items():
                if any(item.field_name == name for item in output): continue
                for line in lines:
                    match = next((m for p in patterns
                                  if (m := re.search(p, line.text, flags=re.IGNORECASE))), None)
                    if match:
                        raw = match.group(1).strip()
                        output.append(ExtractionField(name, raw, self._normalize(name, raw),
                                                      line.confidence, line.text, line.location,
                                                      READER_VERSION))
                        break
        return output

    @staticmethod
    def _normalize(name: str, raw: str) -> str | None:
        value = raw.translate(THAI_DIGITS).strip()
        if name in {"taxable_base", "vat_amount", "total_amount"}:
            try: return format(Decimal(value.replace(",", "")).quantize(Decimal("0.01")), "f")
            except InvalidOperation: return None
        if name in {"issuer_tax_id", "recipient_tax_id"}:
            digits = re.sub(r"\D", "", value)
            return digits if len(digits) == 13 else None
        if name == "issuer_branch":
            if "สำนักงานใหญ่" in value or "head office" in value.lower(): return "00000"
            match = re.search(r"([0-9]{1,5})", value)
            return match.group(1).zfill(5) if match else None
        return value

    @staticmethod
    def _field_value(fields: list[ExtractionField], name: str) -> str | None:
        item = next((value for value in fields if value.field_name == name), None)
        return item.normalized_value if item else None

    def _validate(self, fields: list[ExtractionField], kind: DocumentKind) -> list[str]:
        issues: list[str] = []
        base, vat, total = (self._field_value(fields, n) for n in
                            ("taxable_base", "vat_amount", "total_amount"))
        if base is not None and vat is not None and total is not None:
            if abs(Decimal(base) + Decimal(vat) - Decimal(total)) > Decimal("0.01"):
                issues.append("amounts_do_not_reconcile")
        for name in ("issuer_tax_id", "recipient_tax_id"):
            item = next((value for value in fields if value.field_name == name), None)
            if item and item.normalized_value is None: issues.append(f"invalid_{name}")
        if kind in {DocumentKind.DEBIT_NOTE, DocumentKind.CREDIT_NOTE} and self._field_value(fields, "original_document_reference") is None:
            issues.append("adjustment_missing_original_document_reference")
        return issues
