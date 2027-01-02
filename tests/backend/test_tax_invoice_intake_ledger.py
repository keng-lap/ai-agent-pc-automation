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
    folder_key = "0" * 64
    digest = hashlib.sha256(b"synthetic invoice").hexdigest()
    source = ledger.observe(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="2026/invoice.pdf",
        content_sha256=digest,
    )
    interrupted = ledger.begin_attempt(
        owner_id="synthetic-owner",
        source_id=source["source_id"],
        folder_key=folder_key,
        relative_path="2026/invoice.pdf",
    )

    restarted = make_ledger(tmp_path)
    attempts = restarted.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=digest,
    )

    assert attempts[0]["attempt_id"] == interrupted
    assert attempts[0]["state"] == "UNKNOWN"
    assert attempts[0]["result_code"] == "process_interrupted"
    checkpoint = restarted.get_checkpoint(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="2026/invoice.pdf",
    )
    assert checkpoint["state"] == "UNKNOWN"
    assert restarted.should_process(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="2026/invoice.pdf",
        content_sha256=digest,
    ) is True
    assert "2026/invoice.pdf" not in restarted.get_folder_cursor(
        owner_id="synthetic-owner", folder_key=folder_key
    )


def test_stale_worker_cannot_commit_after_a_newer_attempt_starts(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)
    old_attempt = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])
    new_attempt = ledger.begin_attempt(
        owner_id="synthetic-owner",
        source_id=source["source_id"],
        force_reread=True,
    )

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
            "tax_folder_checkpoints",
            "tax_import_batches",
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
        owner_id="synthetic-owner",
        source_id=source["source_id"],
        folder_key="0" * 64,
        relative_path="native/invoice.pdf",
    )

    restarted = SQLiteTaxInvoiceIntakeLedger(path)
    attempts = restarted.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=hashlib.sha256(b"synthetic invoice").hexdigest(),
    )

    assert attempts[0]["attempt_id"] == attempt_id
    assert attempts[0]["state"] == "UNKNOWN"
    assert attempts[0]["result_code"] == "process_interrupted"


def test_checkpoint_uses_sha256_not_file_metadata_for_idempotency(tmp_path):
    ledger = make_ledger(tmp_path)
    folder_key = "1" * 64
    digest = hashlib.sha256(b"stable bytes").hexdigest()
    source = ledger.observe(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="invoice.pdf",
        content_sha256=digest,
        file_size=100,
        mtime_ns=200,
        ctime_ns=300,
    )
    attempt = ledger.begin_attempt(
        owner_id="synthetic-owner",
        source_id=source["source_id"],
        folder_key=folder_key,
        relative_path="invoice.pdf",
    )
    ledger.finish_attempt(
        attempt,
        owner_id="synthetic-owner",
        state="SUCCEEDED",
        result_code="extraction_complete",
    )

    # Metadata changes do not create new content identity or a new attempt.
    ledger.observe(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="invoice.pdf",
        content_sha256=digest,
        file_size=100,
        mtime_ns=999,
        ctime_ns=1000,
    )
    assert ledger.should_process(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="invoice.pdf",
        content_sha256=digest,
    ) is False
    assert ledger.get_folder_cursor(
        owner_id="synthetic-owner", folder_key=folder_key
    ) == {"invoice.pdf": (100, 999, 1000, digest)}

    # Different bytes are new content even when all discovery hints are unchanged.
    changed = hashlib.sha256(b"different bytes").hexdigest()
    changed_source = ledger.observe(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="invoice.pdf",
        content_sha256=changed,
        file_size=100,
        mtime_ns=999,
        ctime_ns=1000,
    )
    assert changed_source["source_id"] != source["source_id"]
    assert ledger.should_process(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="invoice.pdf",
        content_sha256=changed,
    ) is True


def test_checkpoint_folder_identity_separates_same_relative_path(tmp_path):
    ledger = make_ledger(tmp_path)
    digest = hashlib.sha256(b"same bytes").hexdigest()
    first = ledger.observe(
        owner_id="synthetic-owner",
        folder_key="2" * 64,
        relative_path="invoice.pdf",
        content_sha256=digest,
    )
    second = ledger.observe(
        owner_id="synthetic-owner",
        folder_key="3" * 64,
        relative_path="invoice.pdf",
        content_sha256=digest,
    )

    assert first["source_id"] == second["source_id"]
    assert first["new_path"] is True
    assert second["new_path"] is True
    assert ledger.get_checkpoint(
        owner_id="synthetic-owner", folder_key="2" * 64, relative_path="invoice.pdf"
    )["source_id"] == first["source_id"]
    assert ledger.get_checkpoint(
        owner_id="synthetic-owner", folder_key="3" * 64, relative_path="invoice.pdf"
    )["source_id"] == second["source_id"]


def test_interrupted_folder_checkpoint_becomes_unknown_and_retryable(tmp_path):
    ledger = make_ledger(tmp_path)
    folder_key = "4" * 64
    digest = hashlib.sha256(b"recover me").hexdigest()
    source = ledger.observe(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="recover.pdf",
        content_sha256=digest,
    )
    attempt = ledger.begin_attempt(
        owner_id="synthetic-owner",
        source_id=source["source_id"],
        folder_key=folder_key,
        relative_path="recover.pdf",
    )

    restarted = make_ledger(tmp_path)
    checkpoint = restarted.get_checkpoint(
        owner_id="synthetic-owner", folder_key=folder_key, relative_path="recover.pdf"
    )

    assert checkpoint["last_attempt_id"] == attempt
    assert checkpoint["state"] == "UNKNOWN"
    assert restarted.should_process(
        owner_id="synthetic-owner",
        folder_key=folder_key,
        relative_path="recover.pdf",
        content_sha256=digest,
    ) is True
    assert "recover.pdf" not in restarted.get_folder_cursor(
        owner_id="synthetic-owner", folder_key=folder_key
    )


def test_concurrent_attempt_is_rejected_unless_reread_is_explicit(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)
    first = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])

    with pytest.raises(TaxInvoiceIntakeLedgerConflict, match="active attempt"):
        ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])

    second = ledger.begin_attempt(
        owner_id="synthetic-owner",
        source_id=source["source_id"],
        force_reread=True,
    )
    attempts = ledger.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=hashlib.sha256(b"synthetic invoice").hexdigest(),
    )
    assert [item["state"] for item in attempts] == ["UNKNOWN", "RUNNING"]
    assert attempts[0]["attempt_id"] == first
    assert attempts[1]["attempt_id"] == second


def test_v1_ledger_migrates_attempt_columns_and_recovers_running_attempt(tmp_path):
    path = tmp_path / "private-state" / "intake.sqlite3"
    path.parent.mkdir(parents=True)
    digest = hashlib.sha256(b"legacy synthetic invoice").hexdigest()
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE tax_source_documents (
            source_id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            latest_attempt_id TEXT,
            version INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE tax_source_observations (
            observation_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            relative_path TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            UNIQUE(source_id, relative_path)
        );
        CREATE TABLE tax_extraction_attempts (
            attempt_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            attempt_number INTEGER NOT NULL,
            state TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            result_code TEXT,
            UNIQUE(source_id, attempt_number)
        );
        PRAGMA user_version = 1;
        """
    )
    connection.execute(
        "INSERT INTO tax_source_documents VALUES (?, ?, ?, ?, ?, ?)",
        ("a" * 32, "synthetic-owner", digest, "2026-12-26T00:00:00Z", "b" * 32, 1),
    )
    connection.execute(
        "INSERT INTO tax_source_observations VALUES (?, ?, ?, ?, ?)",
        ("c" * 32, "a" * 32, "native/invoice.pdf", "2026-12-26T00:00:00Z", "2026-12-26T00:00:00Z"),
    )
    connection.execute(
        "INSERT INTO tax_extraction_attempts VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("b" * 32, "a" * 32, 1, "RUNNING", "2026-12-26T00:00:00Z", None, None),
    )
    connection.commit()
    connection.close()

    migrated = SQLiteTaxInvoiceIntakeLedger(path, secure_storage=_TestSecureStorage())

    attempts = migrated.list_attempts(owner_id="synthetic-owner", content_sha256=digest)
    observation = migrated.observe(
        owner_id="synthetic-owner",
        folder_key="5" * 64,
        relative_path="native/invoice.pdf",
        content_sha256=digest,
    )
    connection = sqlite3.connect(path)
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(tax_extraction_attempts)"
            )
        }
    finally:
        connection.close()

    assert version == 3
    assert {"folder_key", "relative_path"}.issubset(columns)
    assert attempts[0]["state"] == "UNKNOWN"
    assert attempts[0]["result_code"] == "process_interrupted"
    assert observation["new_path"] is False
    assert migrated.list_cleanup_scopes(owner_id="synthetic-owner")["unassigned"] == [
        {"scope_id": "legacy", "documents": 1}
    ]


def test_v2_ledger_with_missing_tables_fails_closed(tmp_path):
    path = tmp_path / "private-state" / "intake.sqlite3"
    path.parent.mkdir(parents=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 2")
    connection.close()

    with pytest.raises(TaxInvoiceIntakeLedgerUnavailable, match="schema is incomplete"):
        SQLiteTaxInvoiceIntakeLedger(path, secure_storage=_TestSecureStorage())


def test_clear_owner_data_removes_import_history_and_allows_clean_reimport(tmp_path):
    ledger = make_ledger(tmp_path)
    first = observe(ledger)
    folder_key = "0" * 64
    attempt_id = ledger.begin_attempt(
        owner_id="synthetic-owner",
        source_id=first["source_id"],
        folder_key=folder_key,
        relative_path="2026/invoice.pdf",
    )
    ledger.finish_attempt(
        attempt_id,
        owner_id="synthetic-owner",
        state="NEEDS_REVIEW",
        result_code="review_required",
    )

    counts = ledger.clear_owner_data(owner_id="synthetic-owner")

    assert counts == {"sources": 1, "attempts": 1, "observations": 1}
    assert ledger.list_attempts(
        owner_id="synthetic-owner",
        content_sha256=hashlib.sha256(b"synthetic invoice").hexdigest(),
    ) == []
    second = observe(ledger)
    assert second["source_id"] != first["source_id"]
    assert second["duplicate_content"] is False


def test_scoped_cleanup_preserves_shared_source_and_other_imports(tmp_path):
    ledger = make_ledger(tmp_path)
    first = observe(ledger, data=b"shared invoice", path="jan/invoice.pdf")
    import_one = ledger.create_import_batch(owner_id="synthetic-owner")
    attempt_one = ledger.begin_attempt(
        owner_id="synthetic-owner", source_id=first["source_id"], import_id=import_one,
    )
    ledger.finish_attempt(
        attempt_one, owner_id="synthetic-owner", state="NEEDS_REVIEW", result_code="review_required",
    )
    second = ledger.begin_attempt(
        owner_id="synthetic-owner", source_id=first["source_id"], import_id=ledger.create_import_batch(owner_id="synthetic-owner"),
        force_reread=True,
    )
    ledger.finish_attempt(
        second, owner_id="synthetic-owner", state="SUCCEEDED", result_code="auto_checks_passed",
    )

    selected = ledger.resolve_cleanup_attempts(
        owner_id="synthetic-owner", scope_type="import", scope_id=import_one,
    )
    assert selected == [attempt_one]
    counts = ledger.delete_scoped_attempts(owner_id="synthetic-owner", attempt_ids=selected)

    assert counts["attempts"] == 1
    assert counts["sources"] == 0
    remaining = ledger.list_attempts(
        owner_id="synthetic-owner", content_sha256=hashlib.sha256(b"shared invoice").hexdigest(),
    )
    assert [item["attempt_id"] for item in remaining] == [second]
    assert ledger.resolve_cleanup_attempts(
        owner_id="synthetic-owner", scope_type="import", scope_id=import_one,
    ) == []


def test_scoped_cleanup_period_is_owner_scoped_and_validated(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger)
    import_id = ledger.create_import_batch(owner_id="synthetic-owner")
    attempt = ledger.begin_attempt(
        owner_id="synthetic-owner", source_id=source["source_id"], import_id=import_id,
    )
    company_id = "c" * 32
    ledger.set_attempt_scope(
        owner_id="synthetic-owner", attempt_id=attempt,
        period_id="2026-12", company_id=company_id,
    )
    assert ledger.resolve_cleanup_attempts(
        owner_id="synthetic-owner", scope_type="period", scope_id="2026-12",
    ) == [attempt]
    assert ledger.resolve_cleanup_attempts(
        owner_id="synthetic-owner", scope_type="company", scope_id=company_id,
    ) == [attempt]
    assert ledger.resolve_cleanup_attempts(
        owner_id="different-owner", scope_type="period", scope_id="2026-12",
    ) == []
    with pytest.raises(ValueError):
        ledger.resolve_cleanup_attempts(
            owner_id="synthetic-owner", scope_type="period", scope_id="2026-13",
        )


def test_v2_ledger_migrates_to_scoped_schema_without_losing_attempts(tmp_path):
    ledger = make_ledger(tmp_path)
    source = observe(ledger, data=b"legacy v2 document")
    attempt = ledger.begin_attempt(owner_id="synthetic-owner", source_id=source["source_id"])
    ledger.finish_attempt(
        attempt, owner_id="synthetic-owner", state="NEEDS_REVIEW", result_code="review_required",
    )
    connection = sqlite3.connect(ledger.path)
    try:
        connection.execute("DROP INDEX IF EXISTS idx_tax_attempts_import")
        connection.execute("ALTER TABLE tax_extraction_attempts DROP COLUMN import_id")
        connection.execute("ALTER TABLE tax_extraction_attempts DROP COLUMN period_id")
        connection.execute("ALTER TABLE tax_extraction_attempts DROP COLUMN company_id")
        connection.execute("DROP TABLE tax_import_batches")
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    finally:
        connection.close()

    migrated = SQLiteTaxInvoiceIntakeLedger(
        ledger.path, secure_storage=_TestSecureStorage(),
    )
    attempts = migrated.list_attempts(
        owner_id="synthetic-owner", content_sha256=hashlib.sha256(b"legacy v2 document").hexdigest(),
    )
    assert [item["attempt_id"] for item in attempts] == [attempt]
    scopes = migrated.list_cleanup_scopes(owner_id="synthetic-owner")
    assert scopes["unassigned"] == [{"scope_id": "legacy", "documents": 1}]


def test_company_assignment_only_updates_explicit_matching_attempts(tmp_path):
    ledger = make_ledger(tmp_path)
    source_one = observe(ledger, data=b"matching company document", path="matching.pdf")
    source_two = observe(ledger, data=b"unrelated company document", path="unrelated.pdf")
    import_id = ledger.create_import_batch(owner_id="synthetic-owner")
    matching = ledger.begin_attempt(
        owner_id="synthetic-owner", source_id=source_one["source_id"], import_id=import_id,
    )
    unrelated = ledger.begin_attempt(
        owner_id="synthetic-owner", source_id=source_two["source_id"], import_id=import_id,
    )
    company_id = "d" * 32

    assigned = ledger.assign_company_to_unassigned(
        owner_id="synthetic-owner", company_id=company_id, attempt_ids=[matching],
    )

    assert assigned == 1
    assert ledger.resolve_cleanup_attempts(
        owner_id="synthetic-owner", scope_type="company", scope_id=company_id,
    ) == [matching]
    assert unrelated not in ledger.resolve_cleanup_attempts(
        owner_id="synthetic-owner", scope_type="company", scope_id=company_id,
    )


def test_scoped_cleanup_removes_all_orphaned_checkpoints_for_unreferenced_source(tmp_path):
    ledger = make_ledger(tmp_path)
    first = observe(ledger, data=b"same source bytes", path="one/invoice.pdf")
    ledger.observe(
        owner_id="synthetic-owner", relative_path="two/invoice-copy.pdf",
        content_sha256=hashlib.sha256(b"same source bytes").hexdigest(),
    )
    import_id = ledger.create_import_batch(owner_id="synthetic-owner")
    attempt = ledger.begin_attempt(
        owner_id="synthetic-owner", source_id=first["source_id"], import_id=import_id,
    )

    counts = ledger.delete_scoped_attempts(owner_id="synthetic-owner", attempt_ids=[attempt])

    assert counts["sources"] == 1
    with ledger._connection() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM tax_folder_checkpoints WHERE source_id=?",
            (first["source_id"],),
        ).fetchone()[0] == 0
