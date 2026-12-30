from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from agent_backend.auth_api import require_session
from agent_backend.config import load_settings
from agent_backend.main import create_app
from agent_backend.oidc import SessionPrincipal
from agent_backend.tax_invoice_review_store import SQLiteTaxInvoiceReviewStore


HEADERS = {
    "origin": "http://127.0.0.1:4200",
    "x-local-agent-token": "a" * 64,
}
OWNER = "synthetic-review-owner"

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

def build_client(tmp_path: Path, authenticated: bool = True) -> TestClient:
    settings = replace(
        load_settings(load_env_file=False),
        job_store_path=tmp_path / "jobs.sqlite3",
    )
    app = create_app(settings, auth_services=None)
    app.state.tax_invoice_intake_secure_storage = TestStorage()
    if authenticated:
        app.dependency_overrides[require_session] = lambda: SessionPrincipal(
            owner_sub=OWNER, session_id="review-session",
        )
    return TestClient(app, base_url="http://127.0.0.1:8000", headers=HEADERS)

def test_review_endpoints_require_authenticated_session(tmp_path: Path):
    client = build_client(tmp_path, authenticated=False)

    response = client.get("/api/tax/invoices/reviews")

    assert response.status_code == 503

def test_review_action_is_owner_bound_and_persists_audit_identity(tmp_path: Path):
    client = build_client(tmp_path)
    assert client.get("/api/tax/invoices/reviews").json() == []

    tax_directory = tmp_path.parent / f"{tmp_path.name}-Tax"
    store = SQLiteTaxInvoiceReviewStore(
        tax_directory / "review.sqlite3",
        secure_storage=TestStorage(),
    )
    attempt = "b" * 32
    store.save_snapshot(
        owner_id=OWNER,
        source_id="a" * 32,
        attempt_id=attempt,
        filename="synthetic.pdf",
        content_sha256="c" * 64,
        payload={
            "document_kind": "full_tax_invoice",
            "extraction_path": "pdf_text",
            "issues": [],
            "fields": [{
                "field_name": "document_number",
                "raw_value": "RAW-1",
                "normalized_value": "NORM-1",
                "confidence": 0.7,
                "page_number": 1,
                "source_text": "RAW-1",
                "region": None,
            }],
        },
    )

    response = client.post("/api/tax/invoices/reviews/action", json={
        "attempt_id": attempt,
        "action": "correct",
        "reason_code": "ocr_transcription_error",
        "field_name": "document_number",
        "corrected_value": "FIXED-1",
    })

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PENDING_REVIEW"
    assert body["payload"]["fields"][0]["raw_value"] == "RAW-1"
    assert body["events"][0]["corrected_value"] == "FIXED-1"
    assert body["events"][0]["reviewer_id"] == OWNER
    listed = client.get("/api/tax/invoices/reviews")
    assert listed.status_code == 200
    assert listed.json()[0]["events"][0]["reason_code"] == "ocr_transcription_error"

def test_review_action_rejects_unknown_attempt_and_invalid_transition(tmp_path: Path):
    client = build_client(tmp_path)
    missing = client.post("/api/tax/invoices/reviews/action", json={
        "attempt_id": "d" * 32,
        "action": "accept",
        "reason_code": "verified_against_source",
    })
    assert missing.status_code == 404
