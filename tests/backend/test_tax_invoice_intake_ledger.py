from __future__ import annotations

import hashlib
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from agent_backend.tax_invoice_intake_ledger import (
    SQLiteTaxInvoiceIntakeLedger,
    TaxInvoiceIntakeLedgerConflict,
    TaxInvoiceIntakeLedgerUnavailable,
)


class _Lease:
    def __init__(self, path: Path):
        self.path = path

    def verify(self):
        if not self.path.is_file():
            raise AssertionError("ledger DB missing while lease is active")


class _TestSecureStorage:
    @contextmanager
    def protect_database(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        lease = _Lease(path)
        try:
            yield lease
        finally:
            lease.verify()


def make_ledger(tmp_path: Path) -> SQLiteTaxInvoiceIntakeLedger:
    return SQLiteTaxInvoiceIntakeLedger(
        tmp_path / "private-state" / "intake.sqlite3",
        secure_storage=_TestSecureStorage(),
    )


def observe(ledger, *, data=b"synthetic invoice", path="2026/invoice.pdf"):
    return ledger.observe(
        owner_id="synthetic-owner",
        relative_path=path,
        content_sha256=hashlib.sha256(data).hexdigest(),
    )


def test_content_identity_is_sha256_and_same_content_at_other_path_is_duplicate(tmp_path):
    ledger = make_ledger(tmp_path)

    first = observe(ledger, path="one/invoice.pdf")
    second = observe(ledger, path="two/copy.pdf")

    assert first["source_id"] == second["source_id"]
    assert first["duplicate_content"] is False
    assert second["duplicate_content"] is True
    assert second["new_path"] is True


def test_changed_bytes_at_same_path_create_new_source_identity(tmp_path):
    ledger = make_ledger(tmp_path)

    first = observe(ledger, data=b"version one", path="invoice.pdf")
    changed = observe(ledger, data=b"version two", path="invoice.pdf")

    assert first["source_id"] != changed["source_id"]
    assert changed["duplicate_content"] is False


def test_explicit_reread_creates_a_new_immutable_attempt(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)
    first = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])
    ledger.finish_attempt(
        first, owner_id="synthetic-owner", state="NEEDS_REVIEW", result_code="review_required"
    )
    second = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])
    ledger.finish_attempt(
        second, owner_id="synthetic-owner", state="SUCCEEDED", result_code="extraction_complete"
    )

    attempts = ledger.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=hashlib.sha256(b"synthetic invoice").hexdigest(),
    )
    assert [item["attempt_id"] for item in attempts] == [first, second]
    assert [item["state"] for item in attempts] == ["NEEDS_REVIEW", "SUCCEEDED"]
    assert [item["attempt_number"] for item in attempts] == [1, 2]


def test_restart_reconciles_running_attempt_to_unknown_without_replaying_it(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)
    interrupted = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])

    restarted = make_ledger(tmp_path)
    attempts = restarted.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=hashlib.sha256(b"synthetic invoice").hexdigest(),
    )

    assert attempts[0]["attempt_id"] == interrupted
    assert attempts[0]["state"] == "UNKNOWN"
    assert attempts[0]["result_code"] == "process_interrupted"


def test_stale_worker_cannot_commit_after_a_newer_attempt_starts(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)
    old_attempt = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])
    new_attempt = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])

    with pytest.raises(TaxInvoiceIntakeLedgerConflict, match="stale"):
        ledger.finish_attempt(
            old_attempt, owner_id="synthetic-owner", state="SUCCEEDED",
            result_code="extraction_complete",
        )

    ledger.finish_attempt(
        new_attempt, owner_id="synthetic-owner", state="FAILED", result_code="document_read_failed"
    )


def test_owner_scope_and_relative_path_validation(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)

    with pytest.raises(TaxInvoiceIntakeLedgerConflict, match="not found"):
        ledger.begin_attempt(owner_id="other-owner", source_id=source["source_id"])
    with pytest.raises(ValueError, match="relative source path"):
        ledger.observe(
            owner_id="synthetic-owner", relative_path="../escape.pdf",
            content_sha256=hashlib.sha256(b"x").hexdigest(),
        )


def test_ledger_does_not_store_invoice_bytes_or_extracted_text(tmp_path):
    ledger = make_ledger(tmp_path)
    observe(ledger, data=b"PRIVATE-SYNTHETIC-INVOICE-BYTES", path="invoice.pdf")

    connection = sqlite3.connect(ledger.path)
    try:
        names = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert names == {
            "tax_source_documents",
            "tax_source_observations",
            "tax_extraction_attempts",
        }
        stored = " ".join(
            str(value)
            for table in names
            for row in connection.execute(f"SELECT * FROM {table}")
            for value in row
        )
        assert "PRIVATE-SYNTHETIC-INVOICE-BYTES" not in stored
    finally:
        connection.close()


def test_schema_version_mismatch_fails_closed(tmp_path):
    path = tmp_path / "private-state" / "intake.sqlite3"
    path.parent.mkdir(parents=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 99")
    connection.close()

    with pytest.raises(TaxInvoiceIntakeLedgerUnavailable, match="schema version"):
        SQLiteTaxInvoiceIntakeLedger(path, secure_storage=_TestSecureStorage())


@pytest.mark.skipif(
    sys.platform not in {"win32", "linux"},
    reason="native secure SQLite adapter is enabled only on Windows and Linux",
)
def test_native_platform_storage_lease_supports_ledger_restart_recovery(tmp_path):
    path = tmp_path / "private-state" / "intake.sqlite3"
    first = SQLiteTaxInvoiceIntakeLedger(path)
    source = observe(first, path="native/invoice.pdf")
    attempt_id = first.begin_attempt(
        owner_id="synthetic-owner", source_id=source["source_id"]
    )

    restarted = SQLiteTaxInvoiceIntakeLedger(path)
    attempts = restarted.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=hashlib.sha256(b"synthetic invoice").hexdigest(),
    )

    assert attempts[0]["attempt_id"] == attempt_id
    assert attempts[0]["state"] == "UNKNOWN"
    assert attempts[0]["result_code"] == "process_interrupted"
