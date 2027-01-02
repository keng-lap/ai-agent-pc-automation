from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest

from agent_backend.tax_invoice_review_store import (
    SQLiteTaxInvoiceReviewStore,
    TaxInvoiceReviewConflict,
    TaxInvoiceReviewNotFound,
)


class TestStorage:
    @contextmanager
    def protect_database(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        class Lease:
            def verify(self):
                assert path.is_file()
        lease = Lease()
        try:
            yield lease
        finally:
            lease.verify()

OWNER = "synthetic-owner"
SOURCE = "a" * 32
ATTEMPT = "b" * 32
DIGEST = "c" * 64
PAYLOAD = {
    "document_kind": "full_tax_invoice",
    "issues": ["missing_issue_date"],
    "fields": [{
        "field_name": "document_number",
        "raw_value": "INV-RAW-1",
        "normalized_value": "INV-001",
        "confidence": 0.82,
        "page_number": 1,
        "source_text": "Invoice no: INV-RAW-1",
        "region": None,
    }],
}

def make_store(tmp_path: Path) -> SQLiteTaxInvoiceReviewStore:
    return SQLiteTaxInvoiceReviewStore(
        tmp_path / "Tax" / "review.sqlite3",
        secure_storage=TestStorage(),
    )

def save(store: SQLiteTaxInvoiceReviewStore) -> None:
    store.save_snapshot(
        owner_id=OWNER,
        source_id=SOURCE,
        attempt_id=ATTEMPT,
        filename="synthetic-invoice.pdf",
        content_sha256=DIGEST,
        payload=PAYLOAD,
    )

def test_snapshot_survives_reopen_and_keeps_raw_candidate_separate(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)

    reopened = make_store(tmp_path)
    item = reopened.get_snapshot(owner_id=OWNER, attempt_id=ATTEMPT)

    assert item is not None
    assert item["status"] == "PENDING_REVIEW"
    assert item["payload"]["fields"][0]["raw_value"] == "INV-RAW-1"
    assert item["payload"]["fields"][0]["normalized_value"] == "INV-001"
    assert item["events"] == []

def test_corrections_are_append_only_and_bound_to_source_field(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)

    first = store.append_action(
        owner_id=OWNER, reviewer_id="reviewer-one", attempt_id=ATTEMPT,
        action="correct", field_name="document_number",
        corrected_value="INV-CORRECTED-1", reason_code="ocr_transcription_error",
    )
    second = store.append_action(
        owner_id=OWNER, reviewer_id="reviewer-two", attempt_id=ATTEMPT,
        action="correct", field_name="document_number",
        corrected_value="INV-CORRECTED-2", reason_code="verified_against_source",
    )

    assert first["payload"] == PAYLOAD
    assert second["payload"] == PAYLOAD
    assert [event["corrected_value"] for event in second["events"]] == [
        "INV-CORRECTED-1", "INV-CORRECTED-2",
    ]
    assert [event["reviewer_id"] for event in second["events"]] == [
        "reviewer-one", "reviewer-two",
    ]
    assert second["status"] == "PENDING_REVIEW"

def test_accept_requires_reason_and_finalizes_without_mutating_snapshot(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)

    accepted = store.append_action(
        owner_id=OWNER, reviewer_id=OWNER, attempt_id=ATTEMPT,
        action="accept", reason_code="verified_against_source",
    )

    assert accepted["status"] == "HUMAN_VERIFIED"
    assert accepted["payload"] == PAYLOAD
    assert accepted["events"][0]["reason_code"] == "verified_against_source"
    with pytest.raises(TaxInvoiceReviewConflict):
        store.append_action(
            owner_id=OWNER, reviewer_id=OWNER, attempt_id=ATTEMPT,
            action="defer", reason_code="need_more_evidence",
        )

def test_rejects_unknown_owner_attempt_and_field(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)

    assert store.get_snapshot(owner_id="other-owner", attempt_id=ATTEMPT) is None
    with pytest.raises(TaxInvoiceReviewNotFound):
        store.append_action(
            owner_id="other-owner", reviewer_id="other-owner", attempt_id=ATTEMPT,
            action="accept", reason_code="verified_against_source",
        )
    with pytest.raises(ValueError):
        store.append_action(
            owner_id=OWNER, reviewer_id=OWNER, attempt_id=ATTEMPT,
            action="correct", field_name="tax_id",
            corrected_value="123", reason_code="ocr_transcription_error",
        )

def test_database_triggers_prevent_update_or_delete_of_audit_events(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)
    store.append_action(
        owner_id=OWNER, reviewer_id=OWNER, attempt_id=ATTEMPT,
        action="defer", reason_code="need_more_evidence",
    )

    with store._connection() as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE review_events SET reason_code='other'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM review_events")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE review_snapshots SET filename='changed.pdf'")

def test_duplicate_candidates_are_attached_to_original_review_without_reextracting(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)

    flagged = store.record_duplicate_candidate(
        owner_id=OWNER,
        source_id=SOURCE,
        candidate_path="archive/copy-of-invoice.pdf",
    )

    assert flagged is not None
    assert flagged["status"] == "PENDING_REVIEW"
    event = flagged["events"][0]
    assert event["action"] == "duplicate_candidate"
    assert event["reason_code"] == "duplicate_document"
    assert event["corrected_value"] == "archive/copy-of-invoice.pdf"
    assert event["reviewer_id"] == "system:folder-scan"
    repeated = store.record_duplicate_candidate(
        owner_id=OWNER,
        source_id=SOURCE,
        candidate_path="archive/copy-of-invoice.pdf",
    )
    assert len(repeated["events"]) == 1

@pytest.mark.skipif(os.name != "nt", reason="native Windows storage integration test")
def test_native_windows_review_database_protects_snapshot_and_audit_events(tmp_path: Path):
    store = SQLiteTaxInvoiceReviewStore(tmp_path / "Tax" / "review.sqlite3")
    save(store)

    reviewed = store.append_action(
        owner_id=OWNER,
        reviewer_id=OWNER,
        attempt_id=ATTEMPT,
        action="accept",
        reason_code="verified_against_source",
    )

    assert reviewed["status"] == "HUMAN_VERIFIED"
    assert reviewed["events"][0]["reviewer_id"] == OWNER


def test_triage_status_survives_reopen_and_exception_queue_is_prioritized(tmp_path: Path):
    store = make_store(tmp_path)
    store.save_snapshot(
        owner_id=OWNER,
        source_id=SOURCE,
        attempt_id=ATTEMPT,
        filename="sampled.pdf",
        content_sha256=DIGEST,
        payload={**PAYLOAD, "triage_status": "SAMPLE_PENDING",
                 "sampling_algorithm_version": "sha256-threshold-minimum-one/1",
                 "sample_rate_percent": 5},
    )
    store.save_snapshot(
        owner_id=OWNER,
        source_id="d" * 32,
        attempt_id="e" * 32,
        filename="automatic.pdf",
        content_sha256="f" * 64,
        payload={**PAYLOAD, "triage_status": "AUTO_CHECKED",
                 "sampling_algorithm_version": "sha256-threshold-minimum-one/1",
                 "sample_rate_percent": 5},
    )

    reopened = make_store(tmp_path)
    sample = reopened.get_snapshot(owner_id=OWNER, attempt_id=ATTEMPT)
    assert sample is not None
    assert sample["status"] == "SAMPLE_PENDING"
    assert sample["payload"]["sampling_algorithm_version"] == (
        "sha256-threshold-minimum-one/1"
    )
    assert [item["status"] for item in reopened.list_snapshots(owner_id=OWNER)] == [
        "SAMPLE_PENDING", "AUTO_CHECKED",
    ]


def test_explicit_full_clean_removes_owner_history_and_restores_immutability(tmp_path: Path):
    store = make_store(tmp_path)
    save(store)
    store.append_action(
        owner_id=OWNER, reviewer_id=OWNER, attempt_id=ATTEMPT,
        action="defer", reason_code="need_more_evidence",
    )

    counts = store.clear_owner_history(owner_id=OWNER)

    assert counts == {"snapshots": 1, "review_events": 1}
    assert store.list_snapshots(owner_id=OWNER) == []
    assert store.get_snapshot(owner_id=OWNER, attempt_id=ATTEMPT) is None
    save(store)
    store.append_action(
        owner_id=OWNER, reviewer_id=OWNER, attempt_id=ATTEMPT,
        action="defer", reason_code="need_more_evidence",
    )
    with store._connection() as db, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM review_events")


def test_delete_attempt_history_permanently_removes_only_selected_snapshot_and_events(tmp_path):
    store = make_store(tmp_path)
    selected = "a" * 32
    retained = "b" * 32
    store.save_snapshot(
        owner_id=OWNER, source_id="c" * 32, attempt_id=selected,
        filename="selected.pdf", content_sha256="d" * 64,
        payload={"fields": [], "triage_status": "NEEDS_REVIEW"},
    )
    store.save_snapshot(
        owner_id=OWNER, source_id="e" * 32, attempt_id=retained,
        filename="retained.pdf", content_sha256="f" * 64,
        payload={"fields": [], "triage_status": "NEEDS_REVIEW"},
    )
    store.append_action(
        owner_id=OWNER, reviewer_id=OWNER, attempt_id=selected,
        action="defer", reason_code="need_more_evidence",
    )
    assert store.count_attempt_history(owner_id=OWNER, attempt_ids=[selected]) == {
        "snapshots": 1, "review_events": 1,
    }

    counts = store.delete_attempt_history(owner_id=OWNER, attempt_ids=[selected])

    assert counts == {"snapshots": 1, "review_events": 1}
    assert store.get_snapshot(owner_id=OWNER, attempt_id=selected) is None
    assert store.get_snapshot(owner_id=OWNER, attempt_id=retained) is not None
    # Immutability triggers are restored for normal operations after explicit purge.
    connection = sqlite3.connect(store.path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE review_snapshots SET payload_json='{}' WHERE owner_id=? AND attempt_id=?",
                (OWNER, retained),
            )
    finally:
        connection.close()
