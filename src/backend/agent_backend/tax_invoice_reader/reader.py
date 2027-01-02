"""Deterministic Thai VAT invoice reader orchestration."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Protocol

from ..runtime_diagnostics import (
    current_tax_invoice_name_trace_context,
    emit_event,
)
from ..runtime_diagnostics import is_enabled as diagnostics_enabled
from .models import (
    NORMALIZER_VERSION,
    DocumentKind,
    ExtractionField,
    ExtractionPath,
    InvoiceReadResult,
    OCRLine,
    PageContent,
    ReviewState,
    SourceLocation,
)
from .ocr import OCRProvider, PdfRasterizer

READER_VERSION = "tax-invoice-reader-poc/0.3.0"


def _normalize_thai_ocr_text(value: str) -> str:
    """Normalize NFC and the decomposed Thai sara-am sequence emitted by OCR."""
    normalized = unicodedata.normalize("NFC", value)
    return normalized.replace("\u0E4D\u0E32", "\u0E33")

SUPPORTED_EXTENSIONS = {
    "application/pdf": {"pdf"},
    "image/png": {"png"},
    "image/jpeg": {"jpg", "jpeg"},
    "image/tiff": {"tif", "tiff"},
    "image/webp": {"webp"},
}
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
FIELD_PATTERNS: dict[str, tuple[str, ...]] = {
    "document_number": (
        r"(?:เลขที่ใบกำกับภาษี|เลขที่ใบคำคับภาษี|เลขที่เอกสาร|เลขที่)\s*[:：#]?\s*([A-Za-z0-9ก-๙/_-]+)",
        r"(?:Invoice\s*(?:No\.?|Number))\s*[:：#]?\s*([A-Za-z0-9/_-]+)",
    ),
    "issue_date": (
        r"(?:วันที่ออกเอกสาร|วันที่|วันเดือนปี)\s*[:：]?\s*([0-9๐-๙]{1,4}[/-][0-9๐-๙]{1,2}[/-][0-9๐-๙]{1,4})",
        r"(?:Date)\s*[:：]?\s*([0-9]{1,4}[/-][0-9]{1,2}[/-][0-9]{1,4})",
    ),
    "issuer_name": (
        r"(?:ชื่อผู้ประกอบการ|ชื่อผู้ขาย|ผู้ขาย|Seller|Supplier)\s*[:：]?\s*(.{2,120})",
    ),
    "issuer_tax_id": (
        r"(?:เลขประจำตัวผู้เสียภาษี(?:อากร)?|Tax\s*ID)\s*[:：]?\s*([0-9๐-๙ -]{13,20})",
    ),
    "issuer_branch": (
        r"(สำนักงานใหญ่|สาขา\s*[^\r\n]{1,20}|Head\s*Office|Branch\s*[^\r\n]{1,20})",
    ),
    "recipient_name": (
        r"(?:ชื่อผู้ซื้อ|ชื่อลูกค้า|ผู้ซื้อ\s*/\s*ลูกค้า|ผู้ซื้อ|Customer|Buyer)\s*[:：]?\s*(.{2,120})",
    ),
    "recipient_tax_id": (
        r"(?:เลขประจำตัวผู้เสียภาษีผู้ซื้อ|เลขประจำตัวผู้เสียภาษี.*ผู้ซื้อ|ผู้ซื้อ).*?([0-9๐-๙ -]{13,20})",
        r"Buyer\s*Tax\s*ID\s*[:：]?\s*([0-9 -]{13,20})",
    ),
    "recipient_branch": (
        r"(?:สถานประกอบการผู้ซื้อ|สาขาผู้ซื้อ|Buyer\s*Branch)\s*[:：]?\s*(สำนักงานใหญ่|สาขา\s*[^\r\n]{1,20}|Head\s*Office|Branch\s*[^\r\n]{1,20})",
    ),
    "book_or_machine_number": (
        r"(?:เล่มที่|เลขที่เล่ม|เครื่องหมายเลข|Book\s*No\.?|Machine\s*No\.?)\s*[:：]?\s*([A-Za-z0-9ก-๙/_-]+)",
    ),
    "taxable_base": (
        r"(?:มูลค่าสินค้าและบริการ|มูลค่าก่อนภาษี|จำนวนเงินก่อนภาษี|รวมเป็นเงินก่อนภาษี|Taxable\s*(?:Amount|Base))\s*[:：]?\s*([0-9,]+(?:\.[0-9]{1,2})?)",
    ),
    "tax_rate": (
        r"(?:อัตราภาษี|VAT\s*Rate)\s*[:：]?\s*([0-9]{1,2}(?:\.[0-9]+)?\s*%)",
        r"ภาษีมูลค่าเพิ่ม\s*([0-9]{1,2}(?:\.[0-9]+)?\s*%)",
    ),
    "vat_amount": (
        r"ภาษีมูลค่าเพิ่ม\s*[0-9]{1,2}(?:\.[0-9]+)?\s*%\s*[:：]\s*([0-9,]+(?:\.[0-9]{1,2})?)",
        r"(?:ภาษีมูลค่าเพิ่ม|จำนวนภาษี|VAT)\s*[:：]?\s*([0-9,]+(?:\.[0-9]{1,2})?)(?!\s*%)",
    ),
    "total_amount": (
        r"(?:จำนวนเงินรวมทั้งสิ้น|รวมทั้งสิ้น|ยอดรวมสุทธิ|Grand\s*Total|Total\s*Amount)\s*[:：]?\s*([0-9,]+(?:\.[0-9]{1,2})?)",
    ),
    "currency": (
        r"(?:สกุลเงิน|สคุลเงิน|Currency)\s*[:：]?\s*(THB|บาท|Baht|USD|EUR)",
    ),
    "original_document_reference": (
        r"(?:อ้างอิงใบกำกับภาษีเดิม|อ้างถึงเอกสารเลขที่|Original\s*(?:Invoice|Document)\s*(?:No\.?|Reference))\s*[:：]?\s*([A-Za-z0-9ก-๙/_-]+)",
    ),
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
    def __init__(
        self,
        *,
        pdf_text_backend: PDFTextBackend | None = None,
        pdf_rasterizer: PdfRasterizer | None = None,
        ocr_provider: OCRProvider | None = None,
        limits: ReaderLimits | None = None,
        clock: Callable[[], datetime] | None = None,
        date_order: str = "auto",
        calendar: str = "auto",
    ) -> None:
        self._pdf_text = pdf_text_backend or PypdfTextBackend()
        self._pdf_rasterizer = pdf_rasterizer
        self._ocr = ocr_provider
        self._limits = limits or ReaderLimits()
        if date_order not in {"auto", "dmy", "mdy", "ymd"}:
            raise ValueError("unsupported invoice date order")
        if calendar not in {"auto", "be", "ce"}:
            raise ValueError("unsupported invoice calendar")
        self._date_order = date_order
        self._calendar = calendar
        self._clock = clock or (lambda: datetime.now(UTC))

    def read(
        self,
        content: bytes,
        *,
        filename: str,
        media_type: str,
        source_file_id: str | None = None,
    ) -> InvoiceReadResult:
        if not content:
            raise ValueError("empty document")
        if len(content) > self._limits.max_file_bytes:
            raise ValueError("file size limit exceeded")
        extension = filename.rsplit(".", 1)[-1].lower() if filename else ""
        if extension not in SUPPORTED_EXTENSIONS.get(media_type, set()):
            raise ValueError("unsupported media type or file extension mismatch")
        digest = hashlib.sha256(content).hexdigest()
        pages = (
            self._read_pdf_pages(content)
            if media_type == "application/pdf"
            else self._read_image_page(content)
        )
        text = "\n".join(page.text for page in pages)
        kind = self._classify(text)
        fields = self._extract_fields(pages)
        issues = self._validate(fields, kind)
        if kind == DocumentKind.UNKNOWN:
            issues.append("unsupported_or_unrecognized_document_type")
        low_confidence = any(
            item.confidence < self._limits.review_confidence_threshold for item in fields
        )
        missing_core = any(
            self._field_value(fields, name) is None
            for name in ("document_number", "issue_date", "total_amount")
        )
        paths = {page.extraction_path for page in pages}
        uses_ocr = ExtractionPath.OCR in paths
        if uses_ocr:
            issues.append("ocr_requires_human_review")
        extraction_path = paths.pop() if len(paths) == 1 else ExtractionPath.MIXED
        state = (
            ReviewState.UNSUPPORTED
            if kind == DocumentKind.UNKNOWN
            else ReviewState.NEEDS_REVIEW
            if uses_ocr or issues or low_confidence or missing_core
            else ReviewState.READY
        )
        processed_at = self._clock()
        if processed_at.tzinfo is None or processed_at.utcoffset() is None:
            raise ValueError("reader clock must return a timezone-aware datetime")
        return InvoiceReadResult(
            source_file_id=source_file_id or digest[:24],
            original_filename=filename,
            content_sha256=digest,
            media_type=media_type,
            document_kind=kind,
            extraction_path=extraction_path,
            fields=tuple(fields),
            review_state=state,
            issues=tuple(dict.fromkeys(issues)),
            reader_version=READER_VERSION,
            page_count=len(pages),
            normalizer_version=NORMALIZER_VERSION,
            processed_at=processed_at.astimezone(UTC).isoformat(),
        )

    def _read_pdf_pages(self, content: bytes) -> tuple[PageContent, ...]:
        texts = self._pdf_text.extract_pages(content, max_pages=self._limits.max_pdf_pages)
        if not texts:
            raise ValueError("PDF contains no pages")
        ocr_indexes = [
            index
            for index, text in enumerate(texts)
            if len(re.sub(r"\s", "", text)) < self._limits.min_native_text_characters
        ]
        if not ocr_indexes:
            return tuple(
                PageContent(index + 1, text, ExtractionPath.PDF_TEXT)
                for index, text in enumerate(texts)
            )
        if self._pdf_rasterizer is None or self._ocr is None:
            raise RuntimeError("scanned PDF requires local PDF rasterizer and OCR provider")
        images = self._pdf_rasterizer.render_pages(
            content, max_pages=self._limits.max_pdf_pages
        )
        if len(images) != len(texts):
            raise ValueError("PDF rasterizer page count mismatch")
        pages = []
        for index, text in enumerate(texts):
            if index not in ocr_indexes:
                pages.append(PageContent(index + 1, text, ExtractionPath.PDF_TEXT))
                continue
            lines = self._ocr.recognize(images[index], page_number=index + 1)
            pages.append(
                PageContent(
                    index + 1,
                    "\n".join(line.text for line in lines),
                    ExtractionPath.OCR,
                    lines,
                )
            )
        return tuple(pages)

    def _read_image_page(self, content: bytes) -> tuple[PageContent, ...]:
        if self._ocr is None:
            raise RuntimeError("image intake requires a local OCR provider")
        lines = self._ocr.recognize(content, page_number=1)
        return (
            PageContent(
                1,
                "\n".join(line.text for line in lines),
                ExtractionPath.OCR,
                lines,
            ),
        )

    @staticmethod
    def _classify(text: str) -> DocumentKind:
        compact = _normalize_thai_ocr_text(text)
        compact = re.sub(r"\s+", "", compact).lower()
        if "ใบเพิ่มหนี้" in compact or "debitnote" in compact:
            return DocumentKind.DEBIT_NOTE
        if "ใบลดหนี้" in compact or "creditnote" in compact:
            return DocumentKind.CREDIT_NOTE
        if (
            "ใบกำกับภาษีอย่างย่อ" in compact
            or "ใบคำคับภาษีอย่างย่อ" in compact
            or "simplifiedtaxinvoice" in compact
        ):
            return DocumentKind.SIMPLIFIED_TAX_INVOICE
        if (
            "ใบกำกับภาษี" in compact
            or "ใบคำคับภาษี" in compact
            or "taxinvoice" in compact
        ):
            return DocumentKind.FULL_TAX_INVOICE
        return DocumentKind.UNKNOWN

    @staticmethod
    def _pattern_allowing_thai_spacing(pattern: str) -> str:
        return re.sub(
            r"(?<=[\u0E00-\u0E7F])(?=[\u0E00-\u0E7F])",
            lambda _: r"\s*",
            pattern,
        )

    def _extract_fields(
        self,
        pages: tuple[PageContent, ...],
    ) -> list[ExtractionField]:
        output: list[ExtractionField] = []
        trace_context = current_tax_invoice_name_trace_context()
        diagnostic_correlation, diagnostic_document_index = trace_context or (None, 0)
        trace_enabled = bool(diagnostic_correlation and diagnostics_enabled())
        label_patterns = {
            "issuer_name": re.compile(
                self._pattern_allowing_thai_spacing(
                    r"(?:ชื่อผู้ประกอบการ|ชื่อผู้ขาย|ผู้ขาย|seller|supplier)"
                ),
                re.IGNORECASE,
            ),
            "recipient_name": re.compile(
                self._pattern_allowing_thai_spacing(
                    r"(?:ชื่อผู้ซื้อ|ชื่อลูกค้า|ผู้ซื้อ|ลูกค้า|customer|buyer)"
                ),
                re.IGNORECASE,
            ),
        }
        for page in pages:
            lines = page.lines or tuple(
                OCRLine(line, 1.0, SourceLocation(page.page_number))
                for line in page.text.splitlines()
                if line.strip()
            )
            for name, patterns in FIELD_PATTERNS.items():
                if any(item.field_name == name for item in output):
                    continue
                match = None
                matched_line_index = -1
                matched_pattern_index = 0
                for line_index, line in enumerate(lines):
                    for pattern_index, pattern in enumerate(patterns, start=1):
                        tolerant_pattern = self._pattern_allowing_thai_spacing(
                            _normalize_thai_ocr_text(pattern)
                        )
                        match_text = _normalize_thai_ocr_text(line.text)
                        match = re.search(tolerant_pattern, match_text, flags=re.IGNORECASE)
                        if match:
                            matched_line_index = min(line_index, 199)
                            matched_pattern_index = pattern_index
                            break
                    if match:
                        raw = match.group(1).strip()
                        normalized, normalization_issue = self._normalize_with_issue(name, raw)
                        output.append(
                            ExtractionField(
                                name,
                                raw,
                                normalized,
                                max(0.0, min(1.0, line.confidence)),
                                line.text,
                                line.location,
                                READER_VERSION,
                                NORMALIZER_VERSION,
                                normalization_issue,
                            )
                        )
                        break
                if match is None and name in label_patterns:
                    for label_index, label_line in enumerate(lines[:-1]):
                        if not label_patterns[name].search(
                            _normalize_thai_ocr_text(label_line.text)
                        ):
                            continue
                        value_line = lines[label_index + 1]
                        raw = value_line.text.strip()
                        if not 2 <= len(raw) <= 120:
                            continue
                        if not re.search(r"[\u0E00-\u0E7F]|[A-Za-z]", raw):
                            continue
                        if re.match(
                            r"^(?:สำนักงานใหญ่|สาขา|head\s*office|branch)\b",
                            raw,
                            flags=re.IGNORECASE,
                        ):
                            continue
                        # Only reject a candidate when it begins with another
                        # field's label. A valid company name may contain words such
                        # as "สำนักงานใหญ่", which also appear in branch patterns.
                        looks_like_other_field = any(
                            (other_match := re.search(
                                self._pattern_allowing_thai_spacing(
                                    _normalize_thai_ocr_text(other_pattern)
                                ),
                                raw,
                                flags=re.IGNORECASE,
                            )) is not None
                            and other_match.start() == 0
                            for other_name, other_patterns in FIELD_PATTERNS.items()
                            if other_name != name
                            for other_pattern in other_patterns
                        )
                        if looks_like_other_field:
                            continue
                        normalized, normalization_issue = self._normalize_with_issue(
                            name, raw
                        )
                        if not normalized or normalization_issue:
                            continue
                        matched_line_index = min(label_index + 1, 199)
                        matched_pattern_index = 0
                        output.append(
                            ExtractionField(
                                name,
                                raw,
                                normalized,
                                max(0.0, min(1.0, value_line.confidence)),
                                value_line.text,
                                value_line.location,
                                READER_VERSION,
                                NORMALIZER_VERSION,
                                None,
                            )
                        )
                        break
                if match is None and name in {"issuer_tax_id", "recipient_tax_id"}:
                    # Tax IDs are frequently printed on the line after their label.
                    # Keep seller and buyer labels distinct; never infer a party from
                    # an unlabelled 13-digit value alone.
                    for label_index, label_line in enumerate(lines[:-1]):
                        label_text = _normalize_thai_ocr_text(label_line.text)
                        if name == "recipient_tax_id":
                            is_party_label = bool(re.search(
                                r"(?:เลขประจำตัวผู้เสียภาษี.*ผู้ซื้อ|ผู้ซื้อ.*เลขประจำตัวผู้เสียภาษี|Buyer\s*Tax\s*ID)",
                                label_text, flags=re.IGNORECASE,
                            ))
                        else:
                            is_party_label = bool(re.search(
                                r"(?:เลขประจำตัวผู้เสียภาษี(?:อากร)?|Tax\s*ID)",
                                label_text, flags=re.IGNORECASE,
                            )) and not bool(re.search(
                                r"(?:ผู้ซื้อ|ลูกค้า|buyer|customer)",
                                label_text, flags=re.IGNORECASE,
                            ))
                        if not is_party_label:
                            continue
                        value_line = lines[label_index + 1]
                        raw = value_line.text.strip()
                        candidate = raw.translate(THAI_DIGITS)
                        digits = re.sub(r"[^0-9]", "", candidate)
                        if len(digits) != 13 or not re.fullmatch(r"[0-9๐-๙\s-]+", raw):
                            continue
                        normalized, normalization_issue = self._normalize_with_issue(name, raw)
                        if not normalized or normalization_issue:
                            continue
                        output.append(ExtractionField(
                            name,
                            raw,
                            normalized,
                            max(0.0, min(1.0, label_line.confidence, value_line.confidence)),
                            f"{label_line.text}\n{value_line.text}",
                            value_line.location,
                            READER_VERSION,
                            NORMALIZER_VERSION,
                            None,
                        ))
                        break
                if trace_enabled and name in label_patterns:
                    label_indexes = [
                        index for index, line in enumerate(lines[:200])
                        if label_patterns[name].search(_normalize_thai_ocr_text(line.text))
                    ]
                    candidate_indexes = [
                        index + 1
                        for index in label_indexes
                        if index + 1 < len(lines)
                        and 2 <= len(lines[index + 1].text.strip()) <= 120
                        and bool(
                            re.search(
                                r"[\u0E00-\u0E7F]|[A-Za-z]",
                                lines[index + 1].text,
                            )
                        )
                    ]
                    if matched_line_index >= 0:
                        match_status = (
                            "MATCHED_NEXT_LINE" if matched_pattern_index == 0 else "MATCHED"
                        )
                        confidence_milli = round(
                            max(0.0, min(1.0, lines[matched_line_index].confidence)) * 1000
                        )
                    elif not label_indexes:
                        match_status = "NO_LABEL"
                        confidence_milli = 0
                    elif any(index + 1 < len(lines) for index in label_indexes):
                        match_status = "LABEL_WITHOUT_VALUE"
                        confidence_milli = 0
                    else:
                        match_status = "NO_PATTERN_MATCH"
                        confidence_milli = 0
                    emit_event(
                        event_code="TAX_INVOICE_NAME_MATCH_TRACE",
                        component="tax_invoice_reader",
                        stage="company_name_extraction",
                        correlation=diagnostic_correlation or "",
                        fields={
                            "document_index": diagnostic_document_index,
                            "field_code": name,
                            "page_number": page.page_number,
                            "line_count": min(len(lines), 200),
                            "lines_truncated": len(lines) > 200,
                            "label_line_indexes": ",".join(str(i) for i in label_indexes[:20]),
                            "name_candidate_line_indexes": ",".join(
                                str(i) for i in candidate_indexes[:20]
                            ),
                            "matched_line_index": matched_line_index,
                            "matched_pattern_index": matched_pattern_index,
                            "match_status": match_status,
                            "confidence_milli": confidence_milli,
                        },
                    )
            # Recover buyer-side fields when OCR separates labels and values,
            # or emits generic tax/branch labels inside the buyer block.
            buyer_anchor_indexes = [
                index for index, line in enumerate(lines)
                if re.search(
                    self._pattern_allowing_thai_spacing(
                        r"(?:ชื่อผู้ซื้อ|ชื่อลูกค้า|ผู้ซื้อ|ลูกค้า|customer|buyer)"
                    ),
                    _normalize_thai_ocr_text(line.text),
                    flags=re.IGNORECASE,
                )
            ]
            buyer_anchor = max(buyer_anchor_indexes, default=-1)

            if not any(item.field_name == "recipient_tax_id" for item in output) and buyer_anchor >= 0:
                for label_index in range(buyer_anchor + 1, len(lines) - 1):
                    label_text = _normalize_thai_ocr_text(lines[label_index].text)
                    if not re.search(
                        self._pattern_allowing_thai_spacing(
                            r"(?:เลขประจำตัวผู้เสียภาษี(?:อากร)?|Tax\s*ID)"
                        ),
                        label_text,
                        flags=re.IGNORECASE,
                    ):
                        continue
                    inline_value = re.search(r"([0-9๐-๙][0-9๐-๙\s-]{11,19})", label_text)
                    value_line = lines[label_index] if inline_value else lines[label_index + 1]
                    raw = inline_value.group(1).strip() if inline_value else value_line.text.strip()
                    digits = re.sub(r"[^0-9]", "", raw.translate(THAI_DIGITS))
                    if len(digits) != 13 or not re.fullmatch(r"[0-9๐-๙\s-]+", raw):
                        continue
                    normalized, issue = self._normalize_with_issue("recipient_tax_id", raw)
                    if normalized and not issue:
                        source_text = (
                            lines[label_index].text if inline_value
                            else f"{lines[label_index].text}\n{value_line.text}"
                        )
                        output.append(ExtractionField(
                            "recipient_tax_id", raw, normalized,
                            max(0.0, min(1.0, lines[label_index].confidence, value_line.confidence)),
                            source_text, value_line.location, READER_VERSION, NORMALIZER_VERSION, None,
                        ))
                        break

            if not any(item.field_name == "recipient_branch" for item in output) and buyer_anchor >= 0:
                for branch_index in range(buyer_anchor + 1, len(lines)):
                    branch_text = _normalize_thai_ocr_text(lines[branch_index].text).strip()
                    branch_match = re.search(
                        r"(สำนักงานใหญ่|สาขา\s*[0-9๐-๙]{1,5}|Head\s*Office|Branch\s*[0-9]{1,5})",
                        branch_text,
                        flags=re.IGNORECASE,
                    )
                    if not branch_match and re.search(
                        r"(?:สถานประกอบการผู้ซื้อ|สาขาผู้ซื้อ|Buyer\s*Branch)",
                        branch_text,
                        flags=re.IGNORECASE,
                    ) and branch_index + 1 < len(lines):
                        branch_index += 1
                        branch_text = _normalize_thai_ocr_text(lines[branch_index].text).strip()
                        branch_match = re.search(
                            r"(สำนักงานใหญ่|สาขา\s*[0-9๐-๙]{1,5}|Head\s*Office|Branch\s*[0-9]{1,5})",
                            branch_text,
                            flags=re.IGNORECASE,
                        )
                    if not branch_match:
                        continue
                    raw = branch_match.group(1)
                    normalized, issue = self._normalize_with_issue("recipient_branch", raw)
                    if normalized and not issue:
                        output.append(ExtractionField(
                            "recipient_branch", raw, normalized,
                            max(0.0, min(1.0, lines[branch_index].confidence)),
                            lines[branch_index].text, lines[branch_index].location,
                            READER_VERSION, NORMALIZER_VERSION, None,
                        ))
                        break

            if not any(item.field_name == "vat_amount" for item in output):
                vat_label = re.compile(
                    self._pattern_allowing_thai_spacing(
                        r"(?:ภาษีมูลค่าเพิ่ม|จำนวนภาษี|VAT)"
                    ),
                    flags=re.IGNORECASE,
                )
                for label_index, label_line in enumerate(lines):
                    label_text = _normalize_thai_ocr_text(label_line.text)
                    label_match = vat_label.search(label_text)
                    if not label_match:
                        continue
                    # A percentage printed beside the VAT label is a rate, not
                    # the monetary amount. Prefer the amount after the colon.
                    inline_amount = re.search(
                        r"[:：]\s*([0-9๐-๙,]+(?:\.[0-9]{1,2})?)\s*$",
                        label_text[label_match.end():],
                    )
                    candidate = inline_amount.group(1) if inline_amount else None
                    source_text = label_line.text
                    value_line = label_line
                    if candidate is None:
                        for offset in range(1, min(4, len(lines) - label_index)):
                            next_line = lines[label_index + offset]
                            raw_next = next_line.text.strip()
                            if re.fullmatch(r"[0-9๐-๙]{1,2}(?:\.[0-9]+)?\s*%", raw_next):
                                continue
                            if re.fullmatch(r"[0-9๐-๙,]+(?:\.[0-9]{1,2})?", raw_next):
                                candidate = raw_next
                                value_line = next_line
                                source_text = "\n".join(
                                    line.text for line in lines[label_index:label_index + offset + 1]
                                )
                                break
                            # Stop at the next recognizable field label; do not
                            # borrow an unrelated amount farther down the invoice.
                            if re.search(
                                r"(?:รวมเป็นเงิน|มูลค่า|จำนวนเงินรวม|รวมทั้งสิ้น|เลขที่|วันที่)",
                                raw_next,
                            ):
                                break
                    if candidate is None:
                        continue
                    normalized, issue = self._normalize_with_issue("vat_amount", candidate)
                    if normalized and not issue:
                        output.append(ExtractionField(
                            "vat_amount", candidate, normalized,
                            max(0.0, min(1.0, label_line.confidence, value_line.confidence)),
                            source_text, value_line.location,
                            READER_VERSION, NORMALIZER_VERSION, None,
                        ))
                        break

            if not any(item.field_name == "taxable_base" for item in output):
                for label_index, label_line in enumerate(lines[:-1]):
                    if not re.search(
                        self._pattern_allowing_thai_spacing(
                            r"(?:มูลค่าสินค้าและบริการ|มูลค่าก่อนภาษี|จำนวนเงินก่อนภาษี|รวมเป็นเงินก่อนภาษี|Taxable\s*(?:Amount|Base))"
                        ),
                        _normalize_thai_ocr_text(label_line.text),
                        flags=re.IGNORECASE,
                    ):
                        continue
                    value_line = lines[label_index + 1]
                    raw = value_line.text.strip()
                    if not re.fullmatch(r"[0-9๐-๙,]+(?:\.[0-9]{1,2})?", raw):
                        continue
                    normalized, issue = self._normalize_with_issue("taxable_base", raw)
                    if normalized and not issue:
                        output.append(ExtractionField(
                            "taxable_base", raw, normalized,
                            max(0.0, min(1.0, label_line.confidence, value_line.confidence)),
                            f"{label_line.text}\n{value_line.text}",
                            value_line.location, READER_VERSION, NORMALIZER_VERSION, None,
                        ))
                        break
        return output

    def _normalize_with_issue(self, name: str, raw: str) -> tuple[str | None, str | None]:
        """Return a deterministic candidate and a stable reason code; never rewrite raw evidence."""
        value = _normalize_thai_ocr_text(raw.translate(THAI_DIGITS)).strip()
        if not value:
            return None, "empty_value"
        if name in {"taxable_base", "vat_amount", "total_amount"}:
            if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", value):
                return None, "invalid_decimal_format"
            try:
                amount = Decimal(value.replace(",", ""))
                return format(amount.quantize(Decimal("0.01")), "f"), None
            except InvalidOperation:
                return None, "invalid_decimal_format"
        if name == "issue_date":
            parts = re.split(r"[/-]", value)
            if len(parts) != 3 or any(not part.isdigit() for part in parts):
                return None, "invalid_date_format"
            if any(len(part) not in {1, 2, 4} for part in parts):
                return None, "unsupported_date_component_width"
            order = self._date_order
            if order == "auto":
                if len(parts[0]) == 4:
                    order = "ymd"
                elif len(parts[2]) == 4 and int(parts[0]) > 12:
                    order = "dmy"
                elif len(parts[2]) == 4 and int(parts[1]) > 12:
                    order = "mdy"
                elif len(parts[2]) == 4:
                    return None, "ambiguous_date_order"
                else:
                    return None, "unsupported_year_width"
            if order == "ymd":
                if len(parts[0]) != 4:
                    return None, "unsupported_year_width"
                year, month, day = (int(part) for part in parts)
            elif order == "mdy":
                day, month, year = int(parts[1]), int(parts[0]), int(parts[2])
            else:
                day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
            if (order != "ymd" and len(parts[2]) != 4) or (order == "ymd" and len(parts[0]) != 4):
                return None, "unsupported_year_width"
            if self._calendar == "be":
                if year < 2400:
                    return None, "calendar_year_mismatch"
                year -= 543
            elif self._calendar == "ce":
                if year >= 2400:
                    return None, "calendar_year_mismatch"
            elif year >= 2400:
                year -= 543
            try:
                return date(year, month, day).isoformat(), None
            except ValueError:
                return None, "invalid_calendar_date"
        if name in {"issuer_tax_id", "recipient_tax_id"}:
            digits = re.sub(r"\D", "", value)
            return (digits, None) if len(digits) == 13 else (None, "invalid_tax_id_format")
        if name in {"issuer_branch", "recipient_branch"}:
            if "สำนักงานใหญ่" in value or "head office" in value.lower():
                return "00000", None
            match = re.search(r"(?:สาขา\s*|branch\s*)([0-9]{1,5})", value, flags=re.IGNORECASE)
            return (match.group(1).zfill(5), None) if match else (None, "invalid_branch_code")
        if name in {"issuer_name", "recipient_name"}:
            # OCR may leak the tail of a field label into the captured value,
            # e.g. "/ ลูกค้า: นายสมชาย ใจดี". Strip only a known leading label.
            label_patterns = (
                r"^\s*[/|:：\-–—]?\s*(?:ลูกค้า|ผู้ซื้อ|ชื่อผู้ซื้อ|ชื่อลูกค้า|customer|buyer)\s*[:：]\s*",
                r"^\s*[/|:：\-–—]?\s*(?:ผู้ขาย|ชื่อผู้ขาย|ชื่อผู้ประกอบการ|seller|supplier)\s*[:：]\s*",
                # Generic OCR label: strip only when followed by an explicit colon.
                r"^\s*ชื่อ\s*[:：]\s*",
            )
            for pattern in label_patterns:
                value = re.sub(pattern, "", value, count=1, flags=re.IGNORECASE)
            return re.sub(r"\s+", " ", value).strip(), None
        if name == "tax_rate":
            candidate = value.replace("%", "").strip()
            if not re.fullmatch(r"\d{1,2}(?:\.\d{1,2})?", candidate):
                return None, "invalid_rate_format"
            try:
                return format(Decimal(candidate).quantize(Decimal("0.01")), "f"), None
            except InvalidOperation:
                return None, "invalid_rate_format"
        if name == "currency":
            if value.lower() in {"บาท", "baht", "thb"}:
                return "THB", None
            if value.upper() in {"USD", "EUR"}:
                return value.upper(), None
            return None, "unsupported_currency"
        return value, None

    @staticmethod
    def _field_value(fields: list[ExtractionField], name: str) -> str | None:
        item = next((value for value in fields if value.field_name == name), None)
        return item.normalized_value if item else None

    @staticmethod
    def _valid_thai_tax_id(value: str) -> bool:
        if len(value) != 13 or not value.isdigit():
            return False
        checksum = sum(int(value[index]) * (13 - index) for index in range(12))
        return (11 - checksum % 11) % 10 == int(value[12])

    def _validate(self, fields: list[ExtractionField], kind: DocumentKind) -> list[str]:
        issues: list[str] = []
        base, vat, total = (
            self._field_value(fields, name)
            for name in ("taxable_base", "vat_amount", "total_amount")
        )
        if (
            base is not None
            and vat is not None
            and total is not None
            and abs(Decimal(base) + Decimal(vat) - Decimal(total)) > Decimal("0.01")
        ):
            issues.append("amounts_do_not_reconcile")
        for name in ("issuer_tax_id", "recipient_tax_id"):
            item = next((value for value in fields if value.field_name == name), None)
            if item and (
                item.normalized_value is None
                or not self._valid_thai_tax_id(item.normalized_value)
            ):
                issues.append(f"invalid_{name}")
        for name in ("issuer_branch", "recipient_branch"):
            item = next((value for value in fields if value.field_name == name), None)
            if item and item.normalization_issue:
                issues.append(f"invalid_{name}")
        date_field = next((item for item in fields if item.field_name == "issue_date"), None)
        if date_field and date_field.normalized_value is None:
            issues.append("invalid_issue_date")
        for name in ("taxable_base", "vat_amount", "total_amount"):
            item = next((value for value in fields if value.field_name == name), None)
            if item and item.normalized_value is None:
                issues.append(f"invalid_{name}")
        if (
            kind in {DocumentKind.DEBIT_NOTE, DocumentKind.CREDIT_NOTE}
            and self._field_value(fields, "original_document_reference") is None
        ):
            issues.append("adjustment_missing_original_document_reference")
        return issues
