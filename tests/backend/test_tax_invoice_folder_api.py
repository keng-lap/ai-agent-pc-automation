from __future__ import annotations

import hashlib
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from agent_backend.auth_api import require_session
from agent_backend.config import load_settings
from agent_backend.main import create_app
from agent_backend.oidc import SessionPrincipal
from agent_backend.tax_invoice_folder_api import _matches_company_tax_id
from agent_backend.tax_invoice_reader.models import (
    DocumentKind,
    ExtractionPath,
    ReviewState,
)

HEADERS = {
    "origin": "http://127.0.0.1:4200",
    "x-local-agent-token": "a" * 64,
}
OWNER = "synthetic-tax-owner"

class _LedgerTestStorage:
    @contextmanager
    def protect_database(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)

        class Lease:
            def verify(self):
                if not path.is_file():
                    raise AssertionError("test intake database is missing")

        lease = Lease()
        try:
            yield lease
        finally:
            lease.verify()


def build_client(*, tmp_path: Path, authenticated: bool = True) -> TestClient:
    settings = replace(load_settings(load_env_file=False), job_store_path=tmp_path / "jobs.sqlite3")
    app = create_app(settings, auth_services=None)
    app.state.tax_invoice_intake_secure_storage = _LedgerTestStorage()
    if authenticated:
        app.dependency_overrides[require_session] = lambda: SessionPrincipal(
            owner_sub=OWNER,
            session_id="tax-session",
        )
    return TestClient(app, base_url="http://127.0.0.1:8000", headers=HEADERS)


def test_folder_settings_are_empty_until_native_folder_is_selected(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)

    response = client.get("/api/tax/invoices/folder-settings")

    assert response.status_code == 200
    assert response.json() == {
        "configured": False,
        "folder_name": None,
        "recursive": False,
    }


def test_native_selection_is_session_bound_and_persisted_locally(tmp_path: Path, monkeypatch):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)
    client = build_client(tmp_path=tmp_path)

    picked = client.post("/api/tax/invoices/folder-picker", json={})
    assert picked.status_code == 200
    selection = picked.json()
    assert selection["folder_name"] == "Invoices"
    assert str(tmp_path) not in picked.text

    saved = client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    )
    assert saved.status_code == 200
    assert saved.json() == {
        "configured": True,
        "folder_name": "Invoices",
        "recursive": False,
    }

    loaded = client.get("/api/tax/invoices/folder-settings")
    assert loaded.status_code == 200
    assert loaded.json()["configured"] is True
    assert str(selected) not in loaded.text


def test_folder_selection_is_one_time_use(tmp_path: Path, monkeypatch):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()

    first = client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    )
    second = client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    )

    assert first.status_code == 200
    assert second.status_code == 409


def test_recursive_preference_can_be_updated_without_resending_a_path(tmp_path: Path, monkeypatch):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200

    updated = client.put(
        "/api/tax/invoices/folder-settings",
        json={"recursive": True},
    )

    assert updated.status_code == 200
    assert updated.json()["recursive"] is True


def test_scan_uses_backend_folder_scanner_and_reader(tmp_path: Path, monkeypatch, caplog):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    (selected / "invoice.pdf").write_bytes(b"%PDF synthetic invoice")
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)

    class FakeReader:
        def __init__(self, **kwargs):
            self.reader_options = kwargs

        def read(self, content, *, filename, media_type, source_file_id=None):
            return SimpleNamespace(
                review_state=ReviewState.NEEDS_REVIEW,
                content_sha256=hashlib.sha256(content).hexdigest(),
                document_kind=DocumentKind.FULL_TAX_INVOICE,
                extraction_path=ExtractionPath.PDF_TEXT,
                issues=("missing_issue_date",),
                fields=(
                    SimpleNamespace(
                        field_name="document_number",
                        raw_value="INV-SYN-001",
                        normalized_value="INV-SYN-001",
                        confidence=0.96,
                        source_text="เลขที่ใบกำกับภาษี: INV-SYN-001",
                        location=SimpleNamespace(
                            page_number=1,
                            polygon=((10.0, 20.0), (100.0, 20.0), (100.0, 40.0), (10.0, 40.0)),
                        ),
                    ),
                ),
                source_file_id=source_file_id,
                reader_version="reader-test/1",
                schema_version="schema-test/1",
                normalizer_version="normalizer-test/1",
                processed_at="2026-12-26T12:00:00+00:00",
            )

    monkeypatch.setattr(tax_invoice_folder_api, "_build_invoice_reader", FakeReader)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    saved = client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    )
    assert saved.status_code == 200

    from agent_backend import runtime_diagnostics

    caplog.set_level(__import__("logging").INFO, logger="agent_backend.runtime_diagnostics")
    runtime_diagnostics.set_enabled(True)
    try:
        response = client.post("/api/tax/invoices/folder-scan", json={})
    finally:
        runtime_diagnostics.set_enabled(False)

    assert response.status_code == 200
    diagnostic_payloads = [
        __import__("json").loads(record.message)
        for record in caplog.records
        if record.name == "agent_backend.runtime_diagnostics"
    ]
    document_events = [
        event for event in diagnostic_payloads
        if event["event_code"] == "TAX_INVOICE_DOCUMENT_DIAG"
    ]
    company_events = [
        event for event in diagnostic_payloads
        if event["event_code"] == "TAX_INVOICE_COMPANY_DIAG"
    ]
    scan_events = [
        event for event in diagnostic_payloads
        if event["event_code"] == "TAX_INVOICE_SCAN_DIAG"
    ]
    assert len(document_events) == 1
    assert document_events[0]["fields"]["reader_review_state"] == "needs_review"
    assert document_events[0]["fields"]["issue_codes"] == "missing_issue_date"
    assert document_events[0]["fields"]["review_reason_codes"] == (
        "missing_issue_date;missing_core_field:issue_date;missing_core_field:total_amount"
    )
    assert len(company_events) == 1
    assert company_events[0]["fields"]["issuer_name_present"] is False
    assert company_events[0]["fields"]["recipient_name_present"] is False
    assert company_events[0]["fields"]["issuer_tax_id_present"] is False
    assert company_events[0]["fields"]["company_name_present"] is False
    assert company_events[0]["fields"]["field_name_codes"] == "document_number"
    assert len(scan_events) == 1
    assert scan_events[0]["fields"]["review_count"] == 1
    assert scan_events[0]["fields"]["documents_with_any_company_name"] == 0
    assert scan_events[0]["fields"]["documents_without_company_identity_fields"] == 1
    assert "identity_field_counts" in scan_events[0]["fields"]
    assert str(selected) not in caplog.text
    assert "INV-SYN-001" not in caplog.text
    body = response.json()
    assert body["files_seen"] == 1
    assert body["entries"][0]["filename"] == "invoice.pdf"
    assert body["entries"][0]["state"] == "needs_review"
    assert body["entries"][0]["issues"] == ["missing_issue_date"]
    entry = body["entries"][0]
    assert entry["source_file_id"] is not None
    assert len(entry["source_file_id"]) >= 16
    assert entry["reader_version"] == "reader-test/1"
    assert entry["schema_version"] == "schema-test/1"
    assert entry["normalizer_version"] == "normalizer-test/1"
    assert entry["processed_at"] == "2026-12-26T12:00:00+00:00"
    assert entry["fields"][0] == {
        "field_name": "document_number",
        "raw_value": "INV-SYN-001",
        "normalized_value": "INV-SYN-001",
        "confidence": 0.96,
        "page_number": 1,
        "source_text": "เลขที่ใบกำกับภาษี: INV-SYN-001",
        "region": [[10.0, 20.0], [100.0, 20.0], [100.0, 40.0], [10.0, 40.0]],
    }
    assert str(selected) not in response.text


def test_scan_requires_a_configured_folder(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)

    response = client.post("/api/tax/invoices/folder-scan", json={})

    assert response.status_code == 409


def test_folder_api_requires_authenticated_session(tmp_path: Path):
    client = build_client(tmp_path=tmp_path, authenticated=False)

    response = client.get("/api/tax/invoices/folder-settings")

    assert response.status_code == 503


def test_folder_settings_survive_store_recreation_and_are_owner_scoped(tmp_path: Path):
    from agent_backend.tax_invoice_folder_store import SQLiteTaxInvoiceFolderStore

    database = tmp_path / "tax-folders.sqlite3"
    selected = tmp_path / "Invoices"
    selected.mkdir()
    first = SQLiteTaxInvoiceFolderStore(database)
    first.save(owner_id="owner-one", folder=selected, recursive=True)

    reopened = SQLiteTaxInvoiceFolderStore(database)

    assert reopened.get(owner_id="owner-one").folder == selected
    assert reopened.get(owner_id="owner-one").recursive is True
    assert reopened.get(owner_id="owner-two") is None


def test_folder_picker_does_not_accept_a_browser_supplied_path(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)

    response = client.post(
        "/api/tax/invoices/folder-picker",
        json={"folder": "C:\\\\sensitive"},
    )

    assert response.status_code == 422


def test_manual_scan_persists_attempt_and_explicit_reread_adds_history(tmp_path: Path, monkeypatch):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    invoice_bytes = b"%PDF synthetic invoice"
    (selected / "invoice.pdf").write_bytes(invoice_bytes)
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)

    class FakeReader:
        def __init__(self, **kwargs):
            self.reader_options = kwargs

        def read(self, content, *, filename, media_type, source_file_id=None):
            return SimpleNamespace(
                review_state=ReviewState.NEEDS_REVIEW,
                content_sha256=hashlib.sha256(content).hexdigest(),
                document_kind=DocumentKind.FULL_TAX_INVOICE,
                extraction_path=ExtractionPath.PDF_TEXT,
                issues=("missing_issue_date",),
                fields=(SimpleNamespace(
                    field_name="total_amount",
                    raw_value="1,070.00",
                    normalized_value="1070.00",
                    confidence=0.99,
                    location=SimpleNamespace(page_number=1, polygon=None),
                ),),
            )

    monkeypatch.setattr(tax_invoice_folder_api, "InvoiceReader", FakeReader)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200

    first = client.post("/api/tax/invoices/folder-scan", json={})
    repeated = client.post("/api/tax/invoices/folder-scan", json={})

    assert first.status_code == repeated.status_code == 200
    assert first.json()["entries"][0]["state"] == "needs_review"
    assert repeated.json()["entries"][0]["state"] == "needs_review"
    assert repeated.json()["entries"][0]["attempt_id"] == first.json()["entries"][0]["attempt_id"]
    assert repeated.json()["entries"][0]["fields"][0]["normalized_value"] == "1070.00"

    from io import BytesIO
    from zipfile import ZipFile

    report = client.post(
        "/api/tax/invoices/report.xlsx",
        json={"entries": [{
            "attempt_id": repeated.json()["entries"][0]["attempt_id"],
            "content_sha256": repeated.json()["entries"][0]["content_sha256"],
        }]},
    )
    assert report.status_code == 200
    with ZipFile(BytesIO(report.content)) as archive:
        source_data = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
    assert "invoice.pdf" in source_data
    assert "1070.00" in source_data

    digest = hashlib.sha256(invoice_bytes).hexdigest()
    ledger = client.app.state.tax_invoice_intake_ledger
    attempts = ledger.list_attempts(owner_id=OWNER, content_sha256=digest)
    assert [item["state"] for item in attempts] == ["NEEDS_REVIEW"]
    assert [item["attempt_number"] for item in attempts] == [1]

    reread = client.post(
        "/api/tax/invoices/folder-scan", json={"force_reread": True}
    )
    assert reread.status_code == 200
    assert reread.json()["entries"][0]["state"] == "needs_review"
    attempts = ledger.list_attempts(owner_id=OWNER, content_sha256=digest)
    assert [item["state"] for item in attempts] == ["NEEDS_REVIEW", "NEEDS_REVIEW"]
    assert [item["attempt_number"] for item in attempts] == [1, 2]


def test_manual_scan_fails_closed_when_intake_ledger_storage_is_unavailable(tmp_path: Path, monkeypatch):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    (selected / "invoice.pdf").write_bytes(b"%PDF synthetic invoice")
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)

    class UnavailableStorage:
        @contextmanager
        def protect_database(self, path):
            raise OSError("storage unavailable")
            yield  # pragma: no cover

    client = build_client(tmp_path=tmp_path)
    client.app.state.tax_invoice_intake_secure_storage = UnavailableStorage()
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200

    response = client.post("/api/tax/invoices/folder-scan", json={})

    assert response.status_code == 503
    assert "stopped safely" in response.json()["detail"]


def test_manual_scan_records_duplicate_candidates_without_double_extraction(tmp_path: Path, monkeypatch):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    invoice_bytes = b"%PDF same synthetic invoice"
    (selected / "a.pdf").write_bytes(invoice_bytes)
    (selected / "b.pdf").write_bytes(invoice_bytes)
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)

    class FakeReader:
        def __init__(self, **kwargs):
            self.reader_options = kwargs

        def read(self, content, *, filename, media_type, source_file_id=None):
            return SimpleNamespace(
                review_state=ReviewState.NEEDS_REVIEW,
                content_sha256=hashlib.sha256(content).hexdigest(),
                document_kind=DocumentKind.FULL_TAX_INVOICE,
                extraction_path=ExtractionPath.PDF_TEXT,
                issues=("missing_issue_date",),
                fields=(),
            )

    monkeypatch.setattr(tax_invoice_folder_api, "InvoiceReader", FakeReader)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200

    response = client.post("/api/tax/invoices/folder-scan", json={})

    assert response.status_code == 200
    assert [item["state"] for item in response.json()["entries"]] == [
        "needs_review",
        "duplicate",
    ]
    assert response.json()["counts"] == {"needs_review": 1, "duplicate": 1}
    reviews = client.get("/api/tax/invoices/reviews").json()
    assert len(reviews) == 1
    duplicate_event = reviews[0]["events"][0]
    assert duplicate_event["action"] == "duplicate_candidate"
    assert duplicate_event["corrected_value"] == "b.pdf"
    attempts = client.app.state.tax_invoice_intake_ledger.list_attempts(
        owner_id=OWNER, content_sha256=hashlib.sha256(invoice_bytes).hexdigest()
    )
    assert len(attempts) == 1


def test_invoice_report_download_is_authenticated_and_returns_xlsx(tmp_path: Path):
    from io import BytesIO
    from zipfile import ZipFile

    from agent_backend.tax_invoice_review_store import SQLiteTaxInvoiceReviewStore

    client = build_client(tmp_path=tmp_path)
    store = SQLiteTaxInvoiceReviewStore(
        tmp_path.parent / f"{tmp_path.name}-Tax" / "review.sqlite3",
        secure_storage=_LedgerTestStorage(),
    )
    attempt_id = "a" * 32
    digest = "b" * 64
    store.save_snapshot(
        owner_id=OWNER,
        source_id="c" * 32,
        attempt_id=attempt_id,
        filename="invoice.pdf",
        content_sha256=digest,
        payload={
            "document_kind": "full_tax_invoice",
            "extraction_path": "pdf_text",
            "issues": [],
            "fields": [{
                "field_name": "total_amount",
                "raw_value": "1070.00",
                "normalized_value": "1070.00",
                "confidence": 0.99,
                "page_number": 1,
                "source_text": "ยอดรวม 1070.00",
            }],
            "triage_status": "NEEDS_REVIEW",
        },
    )
    response = client.post(
        "/api/tax/invoices/report.xlsx",
        json={"entries": [{
            "attempt_id": attempt_id,
            "content_sha256": digest,
        }]},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "tax-invoice-report-draft.xlsx" in response.headers["content-disposition"]
    with ZipFile(BytesIO(response.content)) as archive:
        assert "xl/workbook.xml" in archive.namelist()


def test_review_source_preview_returns_original_pdf_only_for_unchanged_owned_file(
    tmp_path: Path, monkeypatch
):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    original = b"%PDF-1.4 synthetic invoice preview"
    (selected / "preview.pdf").write_bytes(original)
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)

    class FakeReader:
        def __init__(self, **kwargs):
            self.reader_options = kwargs

        def read(self, content, *, filename, media_type, source_file_id=None):
            return SimpleNamespace(
                review_state=ReviewState.NEEDS_REVIEW,
                content_sha256=hashlib.sha256(content).hexdigest(),
                document_kind=DocumentKind.FULL_TAX_INVOICE,
                extraction_path=ExtractionPath.PDF_TEXT,
                issues=("missing_issue_date",),
                fields=(),
                reader_version="reader-test/1",
                schema_version="schema-test/1",
                normalizer_version="normalizer-test/1",
                processed_at="2026-12-30T00:00:00+00:00",
            )

    monkeypatch.setattr(tax_invoice_folder_api, "_build_invoice_reader", FakeReader)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200
    scan = client.post("/api/tax/invoices/folder-scan", json={})
    assert scan.status_code == 200
    attempt_id = scan.json()["entries"][0]["attempt_id"]

    preview = client.get(f"/api/tax/invoices/reviews/{attempt_id}/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("application/pdf")
    assert preview.headers["content-disposition"].startswith("inline")
    assert preview.content == original

    (selected / "preview.pdf").write_bytes(b"%PDF-1.4 changed")
    changed = client.get(f"/api/tax/invoices/reviews/{attempt_id}/preview")
    assert changed.status_code == 409


def test_invoice_report_rejects_empty_or_unmatched_entries(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)

    response = client.post("/api/tax/invoices/report.xlsx", json={"entries": []})

    assert response.status_code == 409
    assert "No saved invoice scan data" in response.json()["detail"]


def test_invoice_report_download_requires_authenticated_session(tmp_path: Path):
    client = build_client(tmp_path=tmp_path, authenticated=False)

    response = client.post("/api/tax/invoices/report.xlsx", json={"entries": []})

    assert response.status_code == 503


def test_ready_document_is_spot_sampled_and_persists_without_human_approval(
    tmp_path: Path, monkeypatch
):
    from agent_backend import tax_invoice_folder_api

    selected = tmp_path / "Invoices"
    selected.mkdir()
    (selected / "passing.pdf").write_bytes(b"%PDF synthetic passing invoice")
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)

    class FakeReader:
        def __init__(self, **kwargs):
            self.reader_options = kwargs

        def read(self, content, *, filename, media_type, source_file_id=None):
            return SimpleNamespace(
                review_state=ReviewState.READY,
                content_sha256=hashlib.sha256(content).hexdigest(),
                document_kind=DocumentKind.FULL_TAX_INVOICE,
                extraction_path=ExtractionPath.PDF_TEXT,
                issues=(),
                fields=(),
                reader_version="reader-test/1",
                schema_version="schema-test/1",
                normalizer_version="normalizer-test/1",
                processed_at="2026-12-30T00:00:00+00:00",
            )

    monkeypatch.setattr(tax_invoice_folder_api, "_build_invoice_reader", FakeReader)
    client = build_client(tmp_path=tmp_path)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200

    first = client.post("/api/tax/invoices/folder-scan", json={})
    assert first.status_code == 200
    entry = first.json()["entries"][0]
    assert entry["state"] == "sample_pending"
    assert entry["review_status"] == "SAMPLE_PENDING"
    assert first.json()["counts"]["sample_pending"] == 1

    reviews = client.get("/api/tax/invoices/reviews")
    assert reviews.status_code == 200
    assert reviews.json()[0]["status"] == "SAMPLE_PENDING"
    assert reviews.json()[0]["payload"]["sample_rate_percent"] == 5
    assert reviews.json()[0]["payload"]["sampling_algorithm_version"] == (
        "sha256-threshold-minimum-one/1"
    )

    repeated = client.post("/api/tax/invoices/folder-scan", json={})
    assert repeated.status_code == 200
    repeated_entry = repeated.json()["entries"][0]
    assert repeated_entry["state"] == "sample_pending"
    assert repeated_entry["attempt_id"] == entry["attempt_id"]
    assert repeated_entry["fields"] == entry["fields"]
    assert client.get("/api/tax/invoices/reviews").json()[0]["status"] == "SAMPLE_PENDING"


def test_draft_report_uses_owner_scoped_persisted_triage_status_not_client_status(
    tmp_path: Path,
):
    from io import BytesIO
    from zipfile import ZipFile

    from agent_backend.tax_invoice_review_store import SQLiteTaxInvoiceReviewStore

    client = build_client(tmp_path=tmp_path)
    store = SQLiteTaxInvoiceReviewStore(
        tmp_path.parent / f"{tmp_path.name}-Tax" / "review.sqlite3",
        secure_storage=_LedgerTestStorage(),
    )
    attempt_id = "b" * 32
    digest = "c" * 64
    store.save_snapshot(
        owner_id=OWNER,
        source_id="a" * 32,
        attempt_id=attempt_id,
        filename="automatic.pdf",
        content_sha256=digest,
        payload={
            "document_kind": "full_tax_invoice",
            "extraction_path": "pdf_text",
            "issues": [],
            "fields": [],
            "triage_status": "AUTO_CHECKED",
            "sampling_algorithm_version": "sha256-threshold-minimum-one/1",
            "sample_rate_percent": 5,
        },
    )

    response = client.post(
        "/api/tax/invoices/report.xlsx",
        json={"entries": [{
            "attempt_id": attempt_id,
            "content_sha256": digest,
        }]},
    )

    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        source = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
    assert "automatic.pdf" in source
    assert "AUTO_CHECKED" in source
    assert "forged-name.pdf" not in source
    assert "HUMAN_VERIFIED" not in source



def test_background_scan_job_reports_real_processing_progress_and_is_owner_scoped(tmp_path: Path, monkeypatch):
    import time

    from agent_backend import tax_invoice_folder_api

    client = build_client(tmp_path=tmp_path)
    selected = tmp_path / "Invoices"
    selected.mkdir()
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200

    def fake_scan(request, principal, payload=None, progress_callback=None):
        assert principal.owner_sub == OWNER
        progress_callback("discovering", 3, None)
        progress_callback("processing", 0, 2)
        time.sleep(0.02)
        progress_callback("processing", 1, 2)
        time.sleep(0.02)
        progress_callback("processing", 2, 2)
        return tax_invoice_folder_api.InvoiceFolderScanResponse(
            entries=[
                tax_invoice_folder_api.InvoiceScanEntryResponse(filename="one.pdf", state="skipped"),
                tax_invoice_folder_api.InvoiceScanEntryResponse(filename="two.pdf", state="skipped"),
            ], files_seen=2, limit_reached=False, counts={"skipped": 2},
        )

    monkeypatch.setattr(tax_invoice_folder_api, "_execute_invoice_folder_scan", fake_scan)
    started = client.post("/api/tax/invoices/folder-scan-jobs", json={})
    assert started.status_code == 200
    job_id = started.json()["job_id"]
    assert len(job_id) >= 32

    deadline = time.monotonic() + 3
    status = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/tax/invoices/folder-scan-jobs/{job_id}")
        assert response.status_code == 200
        status = response.json()
        if status["status"] == "completed":
            break
        time.sleep(0.01)

    assert status is not None
    assert status["status"] == "completed"
    assert status["phase"] == "completed"
    assert status["percent"] == 100
    assert status["processed"] == status["total"] == 2
    assert status["counts"] == {"skipped": 2}

    client.app.dependency_overrides[require_session] = lambda: SessionPrincipal(
        owner_sub="different-owner", session_id="other-session",
    )
    hidden = client.get(f"/api/tax/invoices/folder-scan-jobs/{job_id}")
    assert hidden.status_code == 404


def test_background_scan_rejects_a_second_concurrent_job_for_same_owner(tmp_path: Path, monkeypatch):
    import threading

    from agent_backend import tax_invoice_folder_api

    client = build_client(tmp_path=tmp_path)
    selected = tmp_path / "Invoices"
    selected.mkdir()
    monkeypatch.setattr(tax_invoice_folder_api, "choose_invoice_folder", lambda: selected)
    selection = client.post("/api/tax/invoices/folder-picker", json={}).json()
    assert client.put(
        "/api/tax/invoices/folder-settings",
        json={"selection_id": selection["selection_id"], "recursive": False},
    ).status_code == 200
    started_event = threading.Event()
    release_event = threading.Event()

    def slow_scan(request, principal, payload=None, progress_callback=None):
        started_event.set()
        release_event.wait(timeout=2)
        return tax_invoice_folder_api.InvoiceFolderScanResponse(
            entries=[], files_seen=0, limit_reached=False, counts={},
        )

    monkeypatch.setattr(tax_invoice_folder_api, "_execute_invoice_folder_scan", slow_scan)
    first = client.post("/api/tax/invoices/folder-scan-jobs", json={})
    assert first.status_code == 200
    assert started_event.wait(timeout=1)
    second = client.post("/api/tax/invoices/folder-scan-jobs", json={})
    release_event.set()
    assert second.status_code == 409



def test_company_identity_is_persisted_and_owner_scoped(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)
    payload = {
        "company_name": "บริษัท เอไอ เอเจนท์ ออโตเมชั่น จำกัด",
        "tax_id": "0105567000005",
        "branch_code": "00000",
        "branch_name": "สำนักงานใหญ่",
    }

    assert client.get("/api/tax/invoices/company-identity").status_code == 200
    saved = client.put("/api/tax/invoices/company-identity", json=payload)
    assert saved.status_code == 200
    assert saved.json() == payload
    assert client.get("/api/tax/invoices/company-identity").json() == payload

    other_owner = client.app.dependency_overrides[require_session]
    client.app.dependency_overrides[require_session] = lambda: SessionPrincipal(
        owner_sub="another-owner", session_id="another-session",
    )
    assert client.get("/api/tax/invoices/company-identity").json() is None
    client.app.dependency_overrides[require_session] = other_owner


def test_company_identity_rejects_invalid_taxpayer_id(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)
    response = client.put("/api/tax/invoices/company-identity", json={
        "company_name": "Example Co., Ltd.",
        "tax_id": "12345",
        "branch_code": "00000",
        "branch_name": "สำนักงานใหญ่",
    })
    assert response.status_code == 422



def test_company_identity_rejects_invalid_taxpayer_check_digit(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)
    response = client.put("/api/tax/invoices/company-identity", json={
        "company_name": "Example Co., Ltd.",
        "tax_id": "0105561012345",
        "branch_code": "00000",
        "branch_name": "สำนักงานใหญ่",
    })
    assert response.status_code == 422


def test_company_identity_can_preserve_unknown_branch_without_assuming_head_office(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)
    response = client.put("/api/tax/invoices/company-identity", json={
        "company_name": "Example Co., Ltd.",
        "tax_id": "0105551234567",
        "branch_code": "",
        "branch_name": "ไม่ระบุสาขา",
    })
    assert response.status_code == 200
    assert response.json()["branch_code"] == ""
    assert response.json()["branch_name"] == "ไม่ระบุสาขา"


def test_company_scope_requires_exact_issuer_or_recipient_tax_id_match():
    fields = [
        {"field_name": "issuer_tax_id", "raw_value": "010-000-000-0002", "normalized_value": "0100000000002", "confidence": 0.99},
        {"field_name": "recipient_tax_id", "raw_value": "๐๑๐๐๐๐๐๐๐๐๐๐๑", "normalized_value": "๐๑๐๐๐๐๐๐๐๐๐๐๑", "confidence": 0.99},
    ]

    assert _matches_company_tax_id(fields, "0100000000001") is True
    assert _matches_company_tax_id(fields, "0100000000002") is True
    assert _matches_company_tax_id(fields, "0100000000003") is False
    low_confidence = [{"field_name": "issuer_tax_id", "normalized_value": "0100000000001", "confidence": 0.89}]
    assert _matches_company_tax_id(low_confidence, "0100000000001") is False
    assert _matches_company_tax_id([], "0100000000001") is False


def test_invoice_date_format_is_persisted_per_company_and_branch(tmp_path: Path):
    client = build_client(tmp_path=tmp_path)
    identity = {
        "company_name": "Example Co., Ltd.",
        "tax_id": "0105551234567",
        "branch_code": "00000",
        "branch_name": "สำนักงานใหญ่",
    }
    assert client.put("/api/tax/invoices/company-identity", json=identity).status_code == 200
    assert client.get("/api/tax/invoices/date-format").json() == {
        "date_order": "auto", "calendar": "auto",
    }
    saved = client.put("/api/tax/invoices/date-format", json={
        "date_order": "dmy", "calendar": "be",
    })
    assert saved.status_code == 200
    assert saved.json() == {"date_order": "dmy", "calendar": "be"}
    assert client.get("/api/tax/invoices/date-format").json() == {
        "date_order": "dmy", "calendar": "be",
    }
    invalid = client.put("/api/tax/invoices/date-format", json={
        "date_order": "guess", "calendar": "be",
    })
    assert invalid.status_code == 422

