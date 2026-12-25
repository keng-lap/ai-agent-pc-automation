from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pytest

from agent_backend.tax_invoice_reader.batch import BatchProcessor, InputDocument
from agent_backend.tax_invoice_reader.folder_source import (
    FolderEntryState,
    FolderScanMode,
    FolderScanner,
    FolderSourceConfig,
    FolderWatchSession,
)
from agent_backend.tax_invoice_reader.models import OCRLine, SourceLocation
from agent_backend.tax_invoice_reader.reader import InvoiceReader
from agent_backend.tax_invoice_reader.review_queue import (
    ExceptionCategory,
    ExceptionReviewQueue,
)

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
        return self.pages


class FakeOCR:
    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]:
        return tuple(OCRLine(line, 0.99, SourceLocation(page_number)) for line in FULL.splitlines())


def test_manual_folder_scan_is_read_only_and_finds_nested_supported_files(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    nested = root / "2026" / "12"
    nested.mkdir(parents=True)
    invoice = nested / "invoice.pdf"
    invoice.write_bytes(b"%PDF synthetic invoice")
    (root / "notes.txt").write_text("ignore", encoding="utf-8")
    (root / ".hidden.pdf").write_bytes(b"hidden")
    (root / "upload.pdf.part").write_bytes(b"partial")

    result = FolderScanner().scan(FolderSourceConfig(root, recursive=True))

    assert [doc.filename for doc in result.documents] == ["invoice.pdf"]
    assert result.entries[0].state == FolderEntryState.QUEUED
    assert invoice.read_bytes() == b"%PDF synthetic invoice"
    assert (root / "notes.txt").exists()


def test_non_recursive_scan_only_reads_top_level_files(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    (root / "nested").mkdir(parents=True)
    (root / "top.pdf").write_bytes(b"%PDF top")
    (root / "nested" / "child.pdf").write_bytes(b"%PDF child")

    result = FolderScanner().scan(FolderSourceConfig(root, recursive=False))

    assert [doc.filename for doc in result.documents] == ["top.pdf"]


def test_duplicate_content_is_flagged_and_never_queued_twice(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    (root / "a.pdf").write_bytes(b"%PDF same")
    (root / "b.pdf").write_bytes(b"%PDF same")

    result = FolderScanner().scan(FolderSourceConfig(root))

    assert len(result.documents) == 1
    assert [entry.state for entry in result.entries] == [
        FolderEntryState.QUEUED,
        FolderEntryState.DUPLICATE,
    ]


def test_known_hashes_are_not_requeued(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    data = b"%PDF already processed"
    (root / "invoice.pdf").write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    result = FolderScanner().scan(FolderSourceConfig(root), known_sha256=frozenset({digest}))

    assert result.documents == ()
    assert result.entries[0].state == FolderEntryState.DUPLICATE


def test_watch_poll_processes_only_new_or_changed_files(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    first = root / "first.pdf"
    first.write_bytes(b"%PDF first")
    session = FolderWatchSession(
        FolderScanner(), FolderSourceConfig(root, mode=FolderScanMode.WATCH, settle_seconds=0)
    )

    initial = session.poll()
    unchanged = session.poll()
    first.write_bytes(b"%PDF changed")
    changed = session.poll()
    (root / "second.pdf").write_bytes(b"%PDF second")
    added = session.poll()

    assert [doc.filename for doc in initial.documents] == ["first.pdf"]
    assert unchanged.documents == ()
    assert [doc.filename for doc in changed.documents] == ["first.pdf"]
    assert [doc.filename for doc in added.documents] == ["second.pdf"]


def test_watch_session_rejects_manual_mode(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="mode=watch"):
        FolderWatchSession(FolderScanner(), FolderSourceConfig(tmp_path))


def test_folder_limits_and_invalid_roots_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="max_files_per_scan"):
        FolderSourceConfig(tmp_path, max_files_per_scan=0)
    with pytest.raises(ValueError, match="settle_seconds"):
        FolderSourceConfig(tmp_path, settle_seconds=301)
    with pytest.raises(ValueError, match="directory"):
        FolderScanner().scan(FolderSourceConfig(tmp_path / "missing"))
    file_path = tmp_path / "not-a-folder"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="directory"):
        FolderScanner().scan(FolderSourceConfig(file_path))


def test_oversized_or_empty_files_are_visible_as_failures(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    (root / "empty.pdf").write_bytes(b"")
    (root / "large.pdf").write_bytes(b"x" * 20)
    result = FolderScanner().scan(
        FolderSourceConfig(root, max_file_bytes=10)
    )

    assert [entry.state for entry in result.entries] == [
        FolderEntryState.FAILED,
        FolderEntryState.FAILED,
    ]
    assert {entry.error_code for entry in result.entries} == {"empty_file", "file_too_large"}


def test_exception_queue_excludes_ready_and_groups_only_exceptions() -> None:
    reader = InvoiceReader(pdf_text_backend=FakePDF((FULL,)), ocr_provider=FakeOCR())
    batch = BatchProcessor(reader).process(
        (
            InputDocument("native.pdf", "application/pdf", b"%PDF native"),
            InputDocument("scan.png", "image/png", b"synthetic image"),
            InputDocument("bad.exe", "application/octet-stream", b"bad"),
            InputDocument("copy.pdf", "application/pdf", b"%PDF native"),
        ),
        batch_id="folder-batch-001",
    )

    queue = ExceptionReviewQueue.from_batch(batch)

    assert len(queue.items) == 3
    assert {item.category for item in queue.items} == {
        ExceptionCategory.OCR_REVIEW,
        ExceptionCategory.READ_FAILURE,
        ExceptionCategory.DUPLICATE_CANDIDATE,
    }
    assert queue.summary.total_items == 3
    assert queue.summary.by_category["ocr_review"] == 1
    assert all(item.filename != "native.pdf" for item in queue.items)


def test_amount_mismatch_is_prioritized_above_ocr_review() -> None:
    mismatch = FULL.replace("1,070.00", "1,071.00")
    reader = InvoiceReader(pdf_text_backend=FakePDF((mismatch,)), ocr_provider=FakeOCR())
    batch = BatchProcessor(reader).process(
        (
            InputDocument("scan.png", "image/png", b"synthetic image"),
            InputDocument("mismatch.pdf", "application/pdf", b"%PDF mismatch"),
        ),
        batch_id="folder-batch-002",
    )

    queue = ExceptionReviewQueue.from_batch(batch)

    assert queue.items[0].filename == "mismatch.pdf"
    assert queue.items[0].category == ExceptionCategory.AMOUNT_MISMATCH


def test_aggregate_scan_size_limit_bounds_memory_and_reports_partial_scan(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    (root / "a.pdf").write_bytes(b"123456")
    (root / "b.pdf").write_bytes(b"abcdef")

    result = FolderScanner().scan(
        FolderSourceConfig(root, max_total_bytes_per_scan=8)
    )

    assert [entry.state for entry in result.entries] == [
        FolderEntryState.QUEUED,
        FolderEntryState.FAILED,
    ]
    assert result.entries[1].error_code == "scan_total_size_limit"
    assert result.limit_reached is True
    assert [doc.filename for doc in result.documents] == ["a.pdf"]


def test_watch_marks_recently_written_file_as_skipped_until_settled(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    (root / "uploading.pdf").write_bytes(b"%PDF partial")
    session = FolderWatchSession(
        FolderScanner(),
        FolderSourceConfig(root, mode=FolderScanMode.WATCH, settle_seconds=300),
    )

    result = session.poll()

    assert result.documents == ()
    assert result.entries[0].state == FolderEntryState.SKIPPED
    assert result.entries[0].error_code == "file_not_settled"
    assert result.cursor == {}


def test_folder_root_rejects_a_symlinked_parent_component(tmp_path: Path) -> None:
    real_parent = tmp_path / "real-parent"
    selected = real_parent / "Invoices"
    selected.mkdir(parents=True)
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(real_parent, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlink creation is unavailable on this host")

    with pytest.raises(ValueError, match="symbolic link or junction"):
        FolderScanner().scan(
            FolderSourceConfig(linked_parent / "Invoices", recursive=False)
        )


def test_watch_cursor_never_skips_changed_bytes_based_on_metadata_alone(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    invoice = root / "invoice.pdf"
    invoice.write_bytes(b"%PDF changed bytes")
    stat = invoice.stat()
    stale_digest = hashlib.sha256(b"%PDF original bytes").hexdigest()
    cursor = {
        "invoice.pdf": (
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
            stale_digest,
        )
    }

    result = FolderScanner().scan(
        FolderSourceConfig(root, mode=FolderScanMode.WATCH, settle_seconds=0),
        cursor=cursor,
    )

    assert result.entries[0].state == FolderEntryState.QUEUED
    assert result.entries[0].content_sha256 == hashlib.sha256(b"%PDF changed bytes").hexdigest()


def test_persisted_cursor_hash_prevents_new_duplicate_path_from_being_reprocessed(tmp_path: Path) -> None:
    root = tmp_path / "invoices"
    root.mkdir()
    invoice_bytes = b"%PDF already processed"
    first = root / "a.pdf"
    first.write_bytes(invoice_bytes)
    stat = first.stat()
    digest = hashlib.sha256(invoice_bytes).hexdigest()
    (root / "b.pdf").write_bytes(invoice_bytes)
    cursor = {
        "a.pdf": (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, digest)
    }

    result = FolderScanner().scan(
        FolderSourceConfig(root, mode=FolderScanMode.WATCH, settle_seconds=0),
        cursor=cursor,
    )

    assert [entry.state for entry in result.entries] == [
        FolderEntryState.SKIPPED,
        FolderEntryState.DUPLICATE,
    ]
