import base64
import hashlib
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agent_backend.auth_api import require_session
from agent_backend.config import load_settings
from agent_backend.main import create_app
from agent_backend.oidc import SessionPrincipal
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


def build_client(*, authenticated=True):
    settings = load_settings(load_env_file=False)
    app = create_app(settings, auth_services=None)
    if authenticated:
        app.dependency_overrides[require_session] = lambda: SessionPrincipal(
            owner_sub=OWNER,
            session_id="tax-session",
        )
    return TestClient(app, base_url="http://127.0.0.1:8000", headers=HEADERS)


def payload(content=b"%PDF-1.7 synthetic", *, filename="invoice.pdf", media_type="application/pdf"):
    return {
        "filename": filename,
        "media_type": media_type,
        "content_base64": base64.b64encode(content).decode("ascii"),
    }


def test_invoice_read_api_returns_safe_local_extraction_projection(monkeypatch):
    from agent_backend import tax_invoice_api

    class FakeReader:
        def read(self, content, *, filename, media_type):
            return SimpleNamespace(
                review_state=ReviewState.NEEDS_REVIEW,
                content_sha256=hashlib.sha256(content).hexdigest(),
                document_kind=DocumentKind.FULL_TAX_INVOICE,
                extraction_path=ExtractionPath.PDF_TEXT,
                issues=("missing_issue_date",),
                fields=(),
            )

    monkeypatch.setattr(tax_invoice_api, "InvoiceReader", FakeReader)
    client = build_client()

    response = client.post("/api/tax/invoices/read", json=payload())

    assert response.status_code == 200
    result = response.json()
    assert result["filename"] == "invoice.pdf"
    assert result["state"] == "needs_review"
    assert result["document_kind"] == "full_tax_invoice"
    assert result["extraction_path"] == "pdf_text"
    assert result["issues"] == ["missing_issue_date"]
    assert result["content_sha256"] == hashlib.sha256(b"%PDF-1.7 synthetic").hexdigest()
    assert "content_base64" not in result


@pytest.mark.parametrize(
    ("filename", "media_type"),
    [
        ("../invoice.pdf", "application/pdf"),
        ("folder\\invoice.pdf", "application/pdf"),
        (".hidden.pdf", "application/pdf"),
        ("invoice.exe", "application/octet-stream"),
    ],
)
def test_invoice_read_api_rejects_unsafe_names_and_media_types(filename, media_type):
    client = build_client()

    response = client.post(
        "/api/tax/invoices/read",
        json=payload(filename=filename, media_type=media_type),
    )

    assert response.status_code == 422


def test_invoice_read_api_rejects_invalid_base64():
    client = build_client()
    body = payload()
    body["content_base64"] = "not valid base64!"

    response = client.post("/api/tax/invoices/read", json=body)

    assert response.status_code == 422


def test_invoice_read_api_enforces_15_mib_decoded_file_limit():
    client = build_client()
    body = payload(b"x" * (15 * 1024 * 1024 + 1))

    response = client.post("/api/tax/invoices/read", json=body)

    assert response.status_code == 413


def test_invoice_read_api_requires_authenticated_session():
    client = build_client(authenticated=False)

    response = client.post("/api/tax/invoices/read", json=payload())

    assert response.status_code == 503


def test_invoice_read_api_requires_local_agent_token():
    client = TestClient(
        build_client().app,
        base_url="http://127.0.0.1:8000",
        headers={"origin": "http://127.0.0.1:4200"},
    )

    response = client.post("/api/tax/invoices/read", json=payload())

    assert response.status_code == 401
