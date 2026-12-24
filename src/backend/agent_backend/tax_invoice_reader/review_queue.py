"""Exception-only review queue projection for invoice batches.

This module organizes evidence and never makes tax eligibility or legal decisions.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from .batch import BatchItem, BatchResult


class ExceptionCategory(StrEnum):
    OCR_REVIEW = "ocr_review"
    AMOUNT_MISMATCH = "amount_mismatch"
    INVALID_TAX_ID = "invalid_tax_id"
    MISSING_REQUIRED_DATA = "missing_required_data"
    UNKNOWN_DOCUMENT = "unknown_document"
    DUPLICATE_CANDIDATE = "duplicate_candidate"
    READ_FAILURE = "read_failure"
    OTHER_VALIDATION = "other_validation"


_ISSUE_CATEGORIES = {
    "ocr_requires_human_review": ExceptionCategory.OCR_REVIEW,
    "amounts_do_not_reconcile": ExceptionCategory.AMOUNT_MISMATCH,
    "invalid_issuer_tax_id": ExceptionCategory.INVALID_TAX_ID,
    "invalid_recipient_tax_id": ExceptionCategory.INVALID_TAX_ID,
    "unsupported_or_unrecognized_document_type": ExceptionCategory.UNKNOWN_DOCUMENT,
    "missing_document_number": ExceptionCategory.MISSING_REQUIRED_DATA,
    "missing_issue_date": ExceptionCategory.MISSING_REQUIRED_DATA,
    "missing_total_amount": ExceptionCategory.MISSING_REQUIRED_DATA,
}


@dataclass(frozen=True)
class ReviewQueueItem:
    content_sha256: str
    filename: str
    category: ExceptionCategory
    reason_codes: tuple[str, ...]
    source_file_id: str | None
    document_kind: str | None
    priority: int


@dataclass(frozen=True)
class ReviewQueueSummary:
    total_items: int
    by_category: dict[str, int]


@dataclass(frozen=True)
class ExceptionReviewQueue:
    items: tuple[ReviewQueueItem, ...]

    @property
    def summary(self) -> ReviewQueueSummary:
        counts = Counter(item.category.value for item in self.items)
        return ReviewQueueSummary(len(self.items), dict(sorted(counts.items())))

    @classmethod
    def from_batch(cls, batch: BatchResult) -> ExceptionReviewQueue:
        items = tuple(
            queue_item
            for batch_item in batch.items
            if (queue_item := _to_queue_item(batch_item)) is not None
        )
        return cls(tuple(sorted(items, key=lambda item: (item.priority, item.filename.casefold()))))


def _to_queue_item(item: BatchItem) -> ReviewQueueItem | None:
    if item.state == "ready":
        return None
    if item.state == "duplicate_candidate":
        return ReviewQueueItem(
            item.content_sha256,
            item.filename,
            ExceptionCategory.DUPLICATE_CANDIDATE,
            ("exact_content_hash_duplicate",),
            item.result.source_file_id if item.result else None,
            item.result.document_kind.value if item.result else None,
            2,
        )
    if item.state == "failed" or item.result is None:
        return ReviewQueueItem(
            item.content_sha256,
            item.filename,
            ExceptionCategory.READ_FAILURE,
            (item.error_code or "document_read_failed",),
            None,
            None,
            0,
        )

    issues = item.result.issues
    categories = {_ISSUE_CATEGORIES.get(issue, ExceptionCategory.OTHER_VALIDATION) for issue in issues}
    if ExceptionCategory.AMOUNT_MISMATCH in categories:
        category, priority = ExceptionCategory.AMOUNT_MISMATCH, 0
    elif ExceptionCategory.INVALID_TAX_ID in categories:
        category, priority = ExceptionCategory.INVALID_TAX_ID, 0
    elif ExceptionCategory.MISSING_REQUIRED_DATA in categories:
        category, priority = ExceptionCategory.MISSING_REQUIRED_DATA, 1
    elif ExceptionCategory.UNKNOWN_DOCUMENT in categories:
        category, priority = ExceptionCategory.UNKNOWN_DOCUMENT, 1
    elif ExceptionCategory.OCR_REVIEW in categories:
        category, priority = ExceptionCategory.OCR_REVIEW, 2
    else:
        category, priority = ExceptionCategory.OTHER_VALIDATION, 1
    return ReviewQueueItem(
        item.content_sha256,
        item.filename,
        category,
        tuple(issues) or ("manual_review_required",),
        item.result.source_file_id,
        item.result.document_kind.value,
        priority,
    )
