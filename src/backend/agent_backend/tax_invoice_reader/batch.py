"""In-memory idempotent batch orchestration."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum

from .models import InvoiceReadResult, ReviewState
from .reader import InvoiceReader


class BatchState(StrEnum):
    COMPLETED = "completed"
    COMPLETED_WITH_EXCEPTIONS = "completed_with_exceptions"
    FAILED = "failed"


@dataclass(frozen=True)
class InputDocument:
    filename: str
    media_type: str
    content: bytes


@dataclass(frozen=True)
class BatchItem:
    content_sha256: str
    filename: str
    state: str
    result: InvoiceReadResult | None
    error_code: str | None = None


@dataclass(frozen=True)
class BatchResult:
    batch_id: str
    items: tuple[BatchItem, ...]
    state: BatchState
    duplicate_count: int


class BatchProcessor:
    def __init__(self, reader: InvoiceReader) -> None:
        self._reader = reader

    def process(self, documents: tuple[InputDocument, ...], *, batch_id: str) -> BatchResult:
        if not batch_id.strip():
            raise ValueError("batch_id is required")
        items: list[BatchItem] = []
        seen: dict[str, InvoiceReadResult] = {}
        duplicates = 0
        for document in documents:
            digest = hashlib.sha256(document.content).hexdigest()
            if digest in seen:
                duplicates += 1
                items.append(
                    BatchItem(digest, document.filename, "duplicate_candidate", seen[digest])
                )
                continue
            try:
                result = self._reader.read(
                    document.content,
                    filename=document.filename,
                    media_type=document.media_type,
                )
                seen[digest] = result
                state = (
                    "needs_review"
                    if result.review_state in {ReviewState.NEEDS_REVIEW, ReviewState.UNSUPPORTED}
                    else "ready"
                )
                items.append(BatchItem(digest, document.filename, state, result))
            except Exception as exc:  # noqa: BLE001 - isolate one bad document from its batch peers.
                items.append(
                    BatchItem(digest, document.filename, "failed", None, type(exc).__name__)
                )
        if not items or all(item.state == "failed" for item in items):
            state = BatchState.FAILED
        elif any(
            item.state in {"failed", "needs_review", "duplicate_candidate"} for item in items
        ):
            state = BatchState.COMPLETED_WITH_EXCEPTIONS
        else:
            state = BatchState.COMPLETED
        return BatchResult(batch_id, tuple(items), state, duplicates)
