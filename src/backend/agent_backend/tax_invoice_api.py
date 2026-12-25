"""Authenticated, bounded local invoice byte-ingest endpoint.

The browser owns directory selection and reads FileSystemFileHandle objects.
Only one bounded file payload is accepted per request; folder paths and handles
never cross this API boundary.
"""
from __future__ import annotations

import base64
import binascii
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .auth_api import require_session
from .oidc import SessionPrincipal
from .tax_invoice_reader.reader import InvoiceReader

router = APIRouter()
MAX_INVOICE_BYTES = 15 * 1024 * 1024
SUPPORTED_MEDIA_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/tiff",
    "image/webp",
}


class InvoiceFileReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    filename: str = Field(min_length=1, max_length=255)
    media_type: str
    content_base64: str = Field(min_length=4, max_length=21 * 1024 * 1024)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        if value in {".", ".."} or "/" in value or "\\" in value or value.startswith("."):
            raise ValueError("filename must be a visible basename")
        return value

    @field_validator("media_type")
    @classmethod
    def validate_media_type(cls, value: str) -> str:
        if value not in SUPPORTED_MEDIA_TYPES:
            raise ValueError("unsupported media type")
        return value


class InvoiceFieldResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    field_name: str
    raw_value: str
    normalized_value: str | None
    confidence: float
    page_number: int


class InvoiceFileReadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    filename: str
    state: Literal["ready", "needs_review", "unsupported", "failed"]
    content_sha256: str | None
    document_kind: str | None
    extraction_path: str | None
    issues: list[str]
    fields: list[InvoiceFieldResponse]
    error_code: str | None


def _owner(principal: Annotated[SessionPrincipal, Depends(require_session)]) -> SessionPrincipal:
    if principal is None:
        raise HTTPException(status_code=503, detail="Invoice reader authentication is unavailable.")
    return principal


@router.post("/api/tax/invoices/read", response_model=InvoiceFileReadResponse)
def read_invoice(
    payload: InvoiceFileReadRequest,
    _principal: Annotated[SessionPrincipal, Depends(_owner)],
) -> InvoiceFileReadResponse:
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=422, detail="Invalid invoice content encoding.") from None
    if not content:
        raise HTTPException(status_code=422, detail="Invoice file is empty.")
    if len(content) > MAX_INVOICE_BYTES:
        raise HTTPException(status_code=413, detail="Invoice file exceeds the 15 MiB limit.")

    try:
        result = InvoiceReader().read(
            content,
            filename=payload.filename,
            media_type=payload.media_type,
        )
    except RuntimeError:
        return InvoiceFileReadResponse(
            filename=payload.filename,
            state="failed",
            content_sha256=None,
            document_kind=None,
            extraction_path=None,
            issues=[],
            fields=[],
            error_code="local_ocr_unavailable",
        )
    except ValueError:
        return InvoiceFileReadResponse(
            filename=payload.filename,
            state="failed",
            content_sha256=None,
            document_kind=None,
            extraction_path=None,
            issues=[],
            fields=[],
            error_code="invalid_or_unsupported_document",
        )
    except Exception:  # noqa: BLE001 - isolate malformed documents without leaking parser details.
        return InvoiceFileReadResponse(
            filename=payload.filename,
            state="failed",
            content_sha256=None,
            document_kind=None,
            extraction_path=None,
            issues=[],
            fields=[],
            error_code="document_read_failed",
        )
    return InvoiceFileReadResponse(
        filename=payload.filename,
        state=result.review_state.value,
        content_sha256=result.content_sha256,
        document_kind=result.document_kind.value,
        extraction_path=result.extraction_path.value,
        issues=list(result.issues),
        fields=[
            InvoiceFieldResponse(
                field_name=item.field_name,
                raw_value=item.raw_value,
                normalized_value=item.normalized_value,
                confidence=item.confidence,
                page_number=item.location.page_number,
            )
            for item in result.fields
        ],
        error_code=None,
    )
