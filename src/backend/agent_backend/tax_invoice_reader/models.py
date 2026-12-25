"""Typed evidence and review models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

SCHEMA_VERSION = "tax-invoice-reader-schema/1"
NORMALIZER_VERSION = "tax-invoice-normalizer/0.2.0"


class DocumentKind(StrEnum):
    FULL_TAX_INVOICE = "full_tax_invoice"
    SIMPLIFIED_TAX_INVOICE = "simplified_tax_invoice"
    DEBIT_NOTE = "debit_note"
    CREDIT_NOTE = "credit_note"
    UNKNOWN = "unknown"


class ExtractionPath(StrEnum):
    PDF_TEXT = "pdf_text"
    OCR = "ocr"
    MIXED = "mixed"


class ReviewState(StrEnum):
    READY = "ready"
    NEEDS_REVIEW = "needs_review"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class SourceLocation:
    page_number: int
    polygon: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True)
class OCRLine:
    text: str
    confidence: float
    location: SourceLocation


@dataclass(frozen=True)
class PageContent:
    page_number: int
    text: str
    extraction_path: ExtractionPath
    lines: tuple[OCRLine, ...] = ()


@dataclass(frozen=True)
class ExtractionField:
    field_name: str
    raw_value: str
    normalized_value: str | None
    confidence: float
    source_text: str
    location: SourceLocation
    reader_version: str
    normalizer_version: str = NORMALIZER_VERSION
    normalization_issue: str | None = None


@dataclass(frozen=True)
class ReviewEvent:
    event_id: str
    source_file_id: str
    field_name: str
    previous_value: str | None
    corrected_value: str
    reviewer_id: str
    reason: str
    created_at: str


@dataclass(frozen=True)
class InvoiceReadResult:
    source_file_id: str
    original_filename: str
    content_sha256: str
    media_type: str
    document_kind: DocumentKind
    extraction_path: ExtractionPath
    fields: tuple[ExtractionField, ...]
    review_state: ReviewState
    issues: tuple[str, ...]
    reader_version: str
    page_count: int
    review_events: tuple[ReviewEvent, ...] = field(default_factory=tuple)
    schema_version: str = SCHEMA_VERSION
    normalizer_version: str = NORMALIZER_VERSION
    processed_at: str = ""

    def field(self, name: str) -> ExtractionField | None:
        return next((item for item in self.fields if item.field_name == name), None)

    def corrected_value(self, name: str) -> str | None:
        for event in reversed(self.review_events):
            if event.field_name == name:
                return event.corrected_value
        item = self.field(name)
        return item.normalized_value if item else None

    def with_review_event(self, event: ReviewEvent) -> InvoiceReadResult:
        if event.source_file_id != self.source_file_id:
            raise ValueError("review event belongs to a different source file")
        if not event.reviewer_id.strip() or not event.reason.strip():
            raise ValueError("reviewer and correction reason are required")
        if self.field(event.field_name) is None:
            raise ValueError("cannot correct a field that was not extracted")
        if event.previous_value != self.corrected_value(event.field_name):
            raise ValueError("review event has a stale previous value")
        if not event.corrected_value.strip():
            raise ValueError("corrected value is required")
        return InvoiceReadResult(
            source_file_id=self.source_file_id,
            original_filename=self.original_filename,
            content_sha256=self.content_sha256,
            media_type=self.media_type,
            document_kind=self.document_kind,
            extraction_path=self.extraction_path,
            fields=self.fields,
            review_state=self.review_state,
            issues=self.issues,
            reader_version=self.reader_version,
            page_count=self.page_count,
            review_events=(*self.review_events, event),
            schema_version=self.schema_version,
            normalizer_version=self.normalizer_version,
            processed_at=self.processed_at,
        )
