"""Session-bound local invoice folder configuration and scanning API."""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .auth_api import require_session
from .oidc import SessionPrincipal
from .runtime_diagnostics import (
    correlation_id,
    emit_event,
    reset_tax_invoice_name_trace_context,
    set_tax_invoice_name_trace_context,
)
from .tax_invoice_folder_picker import NativeFolderPickerUnavailable, choose_invoice_folder
from .tax_invoice_folder_store import (
    SQLiteTaxInvoiceFolderStore,
    TaxInvoiceDateFormatSettings,
    TaxInvoiceFolderSettings,
    TaxInvoiceFolderStoreError,
)
from .tax_invoice_intake_ledger import (
    SQLiteTaxInvoiceIntakeLedger,
    TaxInvoiceIntakeLedgerConflict,
    TaxInvoiceIntakeLedgerUnavailable,
)
from .tax_invoice_reader.folder_source import (
    FolderEntryState,
    FolderScanner,
    FolderSourceConfig,
)
from .tax_invoice_reader.models import ReviewState
from .tax_invoice_reader.ocr import PdfiumRasterizer, TesseractOCRProvider
from .tax_invoice_reader.reader import InvoiceReader
from .tax_invoice_reader.runtime import find_tesseract_executable
from .tax_invoice_report import build_invoice_report_xlsx
from .tax_invoice_review_store import (
    SQLiteTaxInvoiceReviewStore,
    TaxInvoiceReviewConflict,
    TaxInvoiceReviewNotFound,
    TaxInvoiceReviewUnavailable,
)
from .tax_invoice_triage import (
    SAMPLING_ALGORITHM_VERSION,
    select_sampled_documents,
)

router = APIRouter()
_SELECTION_TTL_SECONDS = 300


def _matches_company_tax_id(fields, tax_id: str) -> bool:
    thai_digits = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
    expected = re.sub(r"\\D", "", tax_id.translate(thai_digits))
    if len(expected) != 13:
        return False
    for field in fields:
        if isinstance(field, dict):
            name = field.get("field_name")
            value = field.get("normalized_value") or field.get("raw_value") or ""
            confidence = field.get("confidence", 0)
        else:
            name = getattr(field, "field_name", None)
            value = getattr(field, "normalized_value", None) or getattr(field, "raw_value", "")
            confidence = getattr(field, "confidence", 0)
        if (
            name not in {"issuer_tax_id", "recipient_tax_id"}
            or not isinstance(confidence, (int, float))
            or confidence < 0.90
        ):
            continue
        actual = re.sub(r"\\D", "", str(value).translate(thai_digits))
        if actual == expected:
            return True
    return False


def _build_invoice_reader(*, date_order: str = "auto", calendar: str = "auto") -> InvoiceReader:
    executable = find_tesseract_executable()
    options = {"date_order": date_order, "calendar": calendar}
    if executable is None:
        return InvoiceReader(**options)
    return InvoiceReader(
        pdf_rasterizer=PdfiumRasterizer(),
        ocr_provider=TesseractOCRProvider(executable),
        **options,
    )


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FolderSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    configured: bool
    folder_name: str | None
    recursive: bool


class InvoiceDateFormatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    date_order: str = Field(pattern=r"^(?:auto|dmy|mdy|ymd)$")
    calendar: str = Field(pattern=r"^(?:auto|be|ce)$")


class InvoiceDateFormatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    date_order: str
    calendar: str


class CompanyIdentityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    company_name: str = Field(min_length=1, max_length=200)
    tax_id: str = Field(min_length=13, max_length=13, pattern=r"^\d{13}$")
    branch_code: str = Field(max_length=5, pattern=r"^(?:\d{5})?$")
    branch_name: str = Field(min_length=1, max_length=80)


class CompanyIdentityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    company_name: str
    tax_id: str
    branch_code: str
    branch_name: str


class FolderSelectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    selection_id: str
    folder_name: str


class SaveFolderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    selection_id: str | None = Field(default=None, min_length=32, max_length=128)
    recursive: bool = False


class InvoiceFolderScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    force_reread: bool = False


class InvoiceFieldResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    field_name: str
    raw_value: str
    normalized_value: str | None
    confidence: float
    page_number: int
    source_text: str = ""
    region: list[list[float]] | None = None


class InvoiceScanEntryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    filename: str
    state: str
    content_sha256: str | None = None
    document_kind: str | None = None
    extraction_path: str | None = None
    issues: list[str] = Field(default_factory=list)
    fields: list[InvoiceFieldResponse] = Field(default_factory=list)
    error_code: str | None = None
    source_file_id: str | None = None
    reader_version: str | None = None
    schema_version: str | None = None
    normalizer_version: str | None = None
    processed_at: str | None = None
    attempt_id: str | None = None
    review_status: str | None = None


class InvoiceFolderScanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    entries: list[InvoiceScanEntryResponse]
    files_seen: int
    limit_reached: bool
    counts: dict[str, int] = Field(default_factory=dict)


class ScanJobStartResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    job_id: str


class ScanJobStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    job_id: str
    status: str
    phase: str
    processed: int
    total: int | None
    percent: int | None
    entries: list[InvoiceScanEntryResponse] = Field(default_factory=list)
    files_seen: int = 0
    limit_reached: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    error_code: str | None = None


class InvoiceReportEntryReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attempt_id: str = Field(min_length=32, max_length=32)
    content_sha256: str = Field(min_length=64, max_length=64)


class InvoiceReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    entries: list[InvoiceReportEntryReference] = Field(max_length=5000)


class CleanupScopeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    scope_type: str
    scope_id: str
    expected_documents: int | None = Field(default=None, ge=0)
    expected_snapshots: int | None = Field(default=None, ge=0)
    expected_review_events: int | None = Field(default=None, ge=0)


class InvoiceReviewActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attempt_id: str = Field(min_length=32, max_length=32)
    action: str
    reason_code: str
    field_name: str | None = None
    corrected_value: str | None = None


def _principal(value: Annotated[SessionPrincipal, Depends(require_session)]) -> SessionPrincipal:
    if value is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return value


def _store(request: Request) -> SQLiteTaxInvoiceFolderStore:
    lock = getattr(request.app.state, "tax_invoice_folder_store_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state.tax_invoice_folder_store_lock = lock
    with lock:
        store = getattr(request.app.state, "tax_invoice_folder_store", None)
        if store is None:
            job_path = getattr(request.app.state, "job_store_path", None)
            if job_path is None:
                raise HTTPException(status_code=503, detail="Local folder settings are unavailable.")
            store_path = Path(job_path).with_name("tax-invoice-folders.sqlite3")
            try:
                store = SQLiteTaxInvoiceFolderStore(store_path)
            except TaxInvoiceFolderStoreError:
                raise HTTPException(status_code=503, detail="Local folder settings are unavailable.") from None
            request.app.state.tax_invoice_folder_store = store
        return store


def _ledger(request: Request) -> SQLiteTaxInvoiceIntakeLedger:
    lock = getattr(request.app.state, "tax_invoice_intake_ledger_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state.tax_invoice_intake_ledger_lock = lock
    with lock:
        ledger = getattr(request.app.state, "tax_invoice_intake_ledger", None)
        if ledger is None:
            job_path = getattr(request.app.state, "job_store_path", None)
            if job_path is None:
                raise HTTPException(status_code=503, detail="Local intake history is unavailable.")
            jobs_directory = Path(job_path).parent
            base_name = jobs_directory.name.removesuffix("-Jobs")
            tax_directory = jobs_directory.with_name(base_name + "-Tax")
            try:
                ledger = SQLiteTaxInvoiceIntakeLedger(
                    tax_directory / "intake.sqlite3",
                    secure_storage=getattr(
                        request.app.state, "tax_invoice_intake_secure_storage", None
                    ),
                )
            except TaxInvoiceIntakeLedgerUnavailable:
                raise HTTPException(
                    status_code=503,
                    detail="Local intake history is unavailable; scan stopped safely.",
                ) from None
            request.app.state.tax_invoice_intake_ledger = ledger
        return ledger


def _review_store(request: Request) -> SQLiteTaxInvoiceReviewStore:
    lock = getattr(request.app.state, "tax_invoice_review_store_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state.tax_invoice_review_store_lock = lock
    with lock:
        store = getattr(request.app.state, "tax_invoice_review_store", None)
        if store is None:
            job_path = getattr(request.app.state, "job_store_path", None)
            if job_path is None:
                raise HTTPException(status_code=503, detail="Local review history is unavailable.")
            jobs_directory = Path(job_path).parent
            base_name = jobs_directory.name.removesuffix("-Jobs")
            tax_directory = jobs_directory.with_name(base_name + "-Tax")
            try:
                store = SQLiteTaxInvoiceReviewStore(
                    tax_directory / "review.sqlite3",
                    secure_storage=getattr(
                        request.app.state, "tax_invoice_intake_secure_storage", None
                    ),
                )
            except TaxInvoiceReviewUnavailable:
                raise HTTPException(
                    status_code=503,
                    detail="Local review history is unavailable; operation stopped safely.",
                ) from None
            request.app.state.tax_invoice_review_store = store
        return store


def _pending(request: Request) -> tuple[dict[str, tuple[str, Path, float]], threading.Lock]:
    lock = getattr(request.app.state, "tax_invoice_folder_selection_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state.tax_invoice_folder_selection_lock = lock
    selections = getattr(request.app.state, "tax_invoice_folder_selections", None)
    if selections is None:
        selections = {}
        request.app.state.tax_invoice_folder_selections = selections
    return selections, lock



def _scan_job_registry(request: Request) -> tuple[dict[str, dict], threading.Lock]:
    lock = getattr(request.app.state, "tax_invoice_scan_jobs_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state.tax_invoice_scan_jobs_lock = lock
    jobs = getattr(request.app.state, "tax_invoice_scan_jobs", None)
    if jobs is None:
        jobs = {}
        request.app.state.tax_invoice_scan_jobs = jobs
    return jobs, lock


def _update_scan_job(request: Request, job_id: str, **changes: object) -> None:
    jobs, lock = _scan_job_registry(request)
    with lock:
        job = jobs.get(job_id)
        if job is not None:
            job.update(changes)
            if job.get("status") == "completed":
                job["percent"] = 100
            elif job.get("total"):
                job["percent"] = min(99, int(job["processed"] * 100 / job["total"]))
            elif job.get("phase") == "processing" and job.get("total") == 0:
                job["percent"] = 100


def _tracked_scan_entries(
    entries: tuple, progress_callback: Callable[[int, int], None] | None,
) -> Iterator:
    total = len(entries)
    for processed, entry in enumerate(entries, start=1):
        yield entry
        if progress_callback is not None:
            progress_callback(processed, total)


def _validate_selected_folder(folder: Path) -> Path:
    try:
        if folder.is_symlink() or folder.is_junction():
            raise ValueError
        resolved = folder.resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError
        if resolved != folder.absolute():
            raise ValueError
        return resolved
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(status_code=422, detail="Selected folder is unavailable or unsafe.") from None


@router.get("/api/tax/invoices/folder-settings", response_model=FolderSettingsResponse)
def get_folder_settings(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> FolderSettingsResponse:
    try:
        saved = _store(request).get(owner_id=principal.owner_sub)
    except TaxInvoiceFolderStoreError:
        raise HTTPException(status_code=503, detail="Local folder settings are unavailable.") from None
    return FolderSettingsResponse(
        configured=saved is not None,
        folder_name=saved.folder.name if saved else None,
        recursive=saved.recursive if saved else False,
    )


@router.post("/api/tax/invoices/folder-picker", response_model=FolderSelectionResponse)
def pick_folder(
    payload: EmptyRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> FolderSelectionResponse:
    try:
        selected = choose_invoice_folder()
    except NativeFolderPickerUnavailable:
        raise HTTPException(status_code=503, detail="Native folder picker is unavailable in this desktop session.") from None
    if selected is None:
        raise HTTPException(status_code=409, detail="Folder selection was cancelled.")
    folder = _validate_selected_folder(selected)
    selection_id = secrets.token_urlsafe(32)
    selections, lock = _pending(request)
    now = time.monotonic()
    with lock:
        expired = [key for key, (_, _, expiry) in selections.items() if expiry <= now]
        for key in expired:
            selections.pop(key, None)
        selections[selection_id] = (principal.session_id, folder, now + _SELECTION_TTL_SECONDS)
    return FolderSelectionResponse(selection_id=selection_id, folder_name=folder.name)


@router.put("/api/tax/invoices/folder-settings", response_model=FolderSettingsResponse)
def save_folder_settings(
    payload: SaveFolderRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> FolderSettingsResponse:
    if payload.selection_id is not None:
        selections, lock = _pending(request)
        with lock:
            selected = selections.pop(payload.selection_id, None)
        if selected is None:
            raise HTTPException(status_code=409, detail="Folder selection expired or already used.")
        session_id, folder, expires_at = selected
        if session_id != principal.session_id or expires_at <= time.monotonic():
            raise HTTPException(status_code=403, detail="Folder selection is not valid for this session.")
        folder = _validate_selected_folder(folder)
    else:
        try:
            current = _store(request).get(owner_id=principal.owner_sub)
        except TaxInvoiceFolderStoreError:
            raise HTTPException(status_code=503, detail="Local folder settings are unavailable.") from None
        if current is None:
            raise HTTPException(status_code=409, detail="Choose a folder before saving settings.")
        folder = _validate_selected_folder(current.folder)
    try:
        saved = _store(request).save(
            owner_id=principal.owner_sub,
            folder=folder,
            recursive=payload.recursive,
        )
    except (TaxInvoiceFolderStoreError, ValueError):
        raise HTTPException(status_code=503, detail="Local folder settings could not be saved.") from None
    return FolderSettingsResponse(configured=True, folder_name=saved.folder.name, recursive=saved.recursive)



@router.get("/api/tax/invoices/date-format", response_model=InvoiceDateFormatResponse)
def get_invoice_date_format(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> InvoiceDateFormatResponse:
    try:
        identity = _store(request).get_company_identity(owner_id=principal.owner_sub)
        if identity is None:
            raise HTTPException(status_code=409, detail="Confirm a company before configuring invoice dates.")
        saved = _store(request).get_date_format_settings(
            owner_id=principal.owner_sub, tax_id=identity.tax_id, branch_code=identity.branch_code
        )
    except TaxInvoiceFolderStoreError:
        raise HTTPException(status_code=503, detail="Local invoice date settings are unavailable.") from None
    return InvoiceDateFormatResponse(date_order=saved.date_order, calendar=saved.calendar)


@router.put("/api/tax/invoices/date-format", response_model=InvoiceDateFormatResponse)
def save_invoice_date_format(
    payload: InvoiceDateFormatRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> InvoiceDateFormatResponse:
    try:
        store = _store(request)
        identity = store.get_company_identity(owner_id=principal.owner_sub)
        if identity is None:
            raise HTTPException(status_code=409, detail="Confirm a company before configuring invoice dates.")
        saved = store.save_date_format_settings(
            owner_id=principal.owner_sub, tax_id=identity.tax_id,
            branch_code=identity.branch_code, date_order=payload.date_order,
            calendar=payload.calendar,
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Invoice date settings are invalid.") from None
    except TaxInvoiceFolderStoreError:
        raise HTTPException(status_code=503, detail="Local invoice date settings could not be saved.") from None
    return InvoiceDateFormatResponse(date_order=saved.date_order, calendar=saved.calendar)


@router.get("/api/tax/invoices/company-identity", response_model=CompanyIdentityResponse | None)
def get_company_identity(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> CompanyIdentityResponse | None:
    try:
        saved = _store(request).get_company_identity(owner_id=principal.owner_sub)
    except (TaxInvoiceFolderStoreError, ValueError):
        raise HTTPException(status_code=503, detail="Local company identity is unavailable.") from None
    if saved is None:
        return None
    return CompanyIdentityResponse(
        company_name=saved.company_name,
        tax_id=saved.tax_id,
        branch_code=saved.branch_code,
        branch_name=saved.branch_name,
    )


@router.put("/api/tax/invoices/company-identity", response_model=CompanyIdentityResponse)
def save_company_identity(
    payload: CompanyIdentityRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> CompanyIdentityResponse:
    try:
        saved = _store(request).save_company_identity(
            owner_id=principal.owner_sub,
            company_name=payload.company_name,
            tax_id=payload.tax_id,
            branch_code=payload.branch_code,
            branch_name=payload.branch_name,
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Company identity is invalid.") from None
    except TaxInvoiceFolderStoreError:
        raise HTTPException(status_code=503, detail="Local company identity could not be saved.") from None
    try:
        snapshots = _review_store(request).list_snapshots(owner_id=principal.owner_sub)
        matching_attempts = [
            item["attempt_id"] for item in snapshots
            if _matches_company_tax_id(item["payload"].get("fields", []), saved.tax_id)
        ]
        company_id = hashlib.sha256(saved.tax_id.encode()).hexdigest()[:32]
        _ledger(request).assign_company_to_unassigned(
            owner_id=principal.owner_sub, company_id=company_id,
            attempt_ids=matching_attempts,
        )
    except (TaxInvoiceIntakeLedgerUnavailable, TaxInvoiceReviewUnavailable, ValueError):
        raise HTTPException(status_code=503, detail="Company identity was saved, but matching imported records could not be assigned safely.") from None
    return CompanyIdentityResponse(
        company_name=saved.company_name,
        tax_id=saved.tax_id,
        branch_code=saved.branch_code,
        branch_name=saved.branch_name,
    )


def _execute_invoice_folder_scan(
    request: Request,
    principal: SessionPrincipal,
    payload: InvoiceFolderScanRequest | None = None,
    progress_callback: Callable[[str, int, int | None], None] | None = None,
) -> InvoiceFolderScanResponse:
    try:
        saved: TaxInvoiceFolderSettings | None = _store(request).get(owner_id=principal.owner_sub)
    except TaxInvoiceFolderStoreError:
        raise HTTPException(status_code=503, detail="Local folder settings are unavailable.") from None
    if saved is None:
        raise HTTPException(status_code=409, detail="Configure an invoice folder before scanning.")
    force_reread = payload.force_reread if payload is not None else False
    scan_correlation = correlation_id()

    try:
        scan = FolderScanner().scan(
            FolderSourceConfig(folder=saved.folder, recursive=saved.recursive),
            progress_callback=(
                (lambda discovered: progress_callback("discovering", discovered, None))
                if progress_callback is not None else None
            ),
        )
    except ValueError:
        raise HTTPException(status_code=409, detail="Configured folder is unavailable or unsafe. Select it again.") from None

    try:
        ledger = _ledger(request)
        normalized_folder = os.path.normcase(str(saved.folder.resolve(strict=True)))
        folder_key = hashlib.sha256(normalized_folder.encode()).hexdigest()
        saved_identity = _store(request).get_company_identity(owner_id=principal.owner_sub)
        date_settings = (
            _store(request).get_date_format_settings(
                owner_id=principal.owner_sub, tax_id=saved_identity.tax_id,
                branch_code=saved_identity.branch_code,
            ) if saved_identity is not None else TaxInvoiceDateFormatSettings()
        )
        reader = _build_invoice_reader(
            date_order=date_settings.date_order, calendar=date_settings.calendar
        )
        import_id: str | None = None
        company_id = (
            hashlib.sha256(saved_identity.tax_id.encode()).hexdigest()[:32]
            if saved_identity is not None else None
        )
        results: list[InvoiceScanEntryResponse] = []
        triage_candidates: list[dict] = []
        reader_states: dict[str, str] = {}
        pending_duplicate_events: list[dict[str, str]] = []
        if progress_callback is not None:
            progress_callback("processing", 0, len(scan.entries))
        for entry in _tracked_scan_entries(
            scan.entries,
            (lambda processed, total: progress_callback("processing", processed, total))
            if progress_callback is not None else None,
        ):
            observation = None
            if entry.content_sha256 is not None:
                file_size, mtime_ns, ctime_ns = entry.fingerprint or (0, 0, 0)
                observation = ledger.observe(
                    owner_id=principal.owner_sub,
                    folder_key=folder_key,
                    relative_path=entry.relative_path,
                    content_sha256=entry.content_sha256,
                    file_size=file_size,
                    mtime_ns=mtime_ns,
                    ctime_ns=ctime_ns,
                )

            if entry.state == FolderEntryState.DUPLICATE:
                if observation is not None:
                    ledger.set_checkpoint_state(
                        owner_id=principal.owner_sub,
                        folder_key=folder_key,
                        relative_path=entry.relative_path,
                        state="DUPLICATE",
                    )
                    pending_duplicate_events.append({
                        "source_id": observation["source_id"],
                        "candidate_path": entry.relative_path,
                    })
                results.append(InvoiceScanEntryResponse(
                    filename=entry.relative_path,
                    state=entry.state.value,
                    content_sha256=entry.content_sha256,
                    error_code=entry.error_code,
                ))
                continue

            if entry.state != FolderEntryState.QUEUED or entry.document is None:
                results.append(InvoiceScanEntryResponse(
                    filename=entry.relative_path,
                    state=entry.state.value,
                    content_sha256=entry.content_sha256,
                    error_code=entry.error_code,
                ))
                continue

            if observation is None:
                raise HTTPException(
                    status_code=503, detail="Source identity is unavailable; scan stopped safely."
                )

            if (
                observation["duplicate_content"]
                and observation["new_path"]
                and observation["latest_attempt_state"]
                in {"RUNNING", "SUCCEEDED", "NEEDS_REVIEW", "FAILED"}
                and not force_reread
            ):
                ledger.set_checkpoint_state(
                    owner_id=principal.owner_sub,
                    folder_key=folder_key,
                    relative_path=entry.relative_path,
                    state="DUPLICATE",
                )
                pending_duplicate_events.append({
                    "source_id": observation["source_id"],
                    "candidate_path": entry.relative_path,
                })
                results.append(InvoiceScanEntryResponse(
                    filename=entry.relative_path,
                    state="duplicate",
                    content_sha256=entry.content_sha256,
                    error_code="duplicate_content",
                ))
                continue

            should_process = ledger.should_process(
                owner_id=principal.owner_sub,
                folder_key=folder_key,
                relative_path=entry.relative_path,
                content_sha256=entry.content_sha256,
                force_reread=force_reread,
            )
            if not should_process:
                # Recover the narrow cross-database failure window where the
                # intake attempt committed but its immutable review snapshot did not.
                attempts = ledger.list_attempts(
                    owner_id=principal.owner_sub,
                    content_sha256=entry.content_sha256,
                )
                if attempts and attempts[-1]["state"] in {"NEEDS_REVIEW", "SUCCEEDED"}:
                    saved_review = _review_store(request).get_snapshot(
                        owner_id=principal.owner_sub,
                        attempt_id=attempts[-1]["attempt_id"],
                    )
                    if saved_review is None:
                        should_process = True
            if not should_process:
                attempts = ledger.list_attempts(
                    owner_id=principal.owner_sub,
                    content_sha256=entry.content_sha256,
                )
                saved_review = None
                if attempts and attempts[-1]["state"] in {"NEEDS_REVIEW", "SUCCEEDED"}:
                    saved_review = _review_store(request).get_snapshot(
                        owner_id=principal.owner_sub,
                        attempt_id=attempts[-1]["attempt_id"],
                    )
                if saved_review is not None:
                    saved = saved_review["payload"]
                    review_status = saved_review["status"]
                    state = {
                        "NEEDS_REVIEW": "needs_review",
                        "PENDING_REVIEW": "needs_review",
                        "SAMPLE_PENDING": "sample_pending",
                        "AUTO_CHECKED": "auto_checked",
                        "HUMAN_VERIFIED": "human_verified",
                        "DEFERRED": "deferred",
                        "REJECTED": "rejected",
                    }.get(review_status, "unknown")
                    results.append(InvoiceScanEntryResponse(
                        filename=saved_review["filename"],
                        state=state,
                        content_sha256=saved_review["content_sha256"],
                        document_kind=saved.get("document_kind"),
                        extraction_path=saved.get("extraction_path"),
                        issues=saved.get("issues", []),
                        fields=[
                            InvoiceFieldResponse(**field)
                            for field in saved.get("fields", [])
                        ],
                        source_file_id=saved_review["source_file_id"],
                        reader_version=saved.get("reader_version"),
                        schema_version=saved.get("schema_version"),
                        normalizer_version=saved.get("normalizer_version"),
                        processed_at=saved.get("processed_at"),
                        attempt_id=saved_review["attempt_id"],
                        review_status=review_status,
                    ))
                else:
                    results.append(InvoiceScanEntryResponse(
                        filename=entry.relative_path,
                        state="skipped",
                        content_sha256=entry.content_sha256,
                        error_code="already_processed",
                    ))
                continue

            try:
                if import_id is None:
                    import_id = ledger.create_import_batch(owner_id=principal.owner_sub)
                attempt_id = ledger.begin_attempt(
                    owner_id=principal.owner_sub,
                    source_id=observation["source_id"],
                    folder_key=folder_key,
                    relative_path=entry.relative_path,
                    force_reread=force_reread,
                    import_id=import_id,
                )
            except TaxInvoiceIntakeLedgerConflict:
                results.append(InvoiceScanEntryResponse(
                    filename=entry.relative_path,
                    state="skipped",
                    content_sha256=entry.content_sha256,
                    error_code="already_in_progress",
                ))
                continue

            def finish_attempt(
                state: str, code: str, *, _attempt_id: str = attempt_id
            ) -> bool:
                try:
                    ledger.finish_attempt(
                        _attempt_id,
                        owner_id=principal.owner_sub,
                        state=state,
                        result_code=code,
                    )
                    return True
                except TaxInvoiceIntakeLedgerConflict:
                    return False

            trace_context_token = set_tax_invoice_name_trace_context(
                scan_correlation, len(results) + 1
            )
            try:
                try:
                    result = reader.read(
                        entry.document.content,
                        filename=entry.document.filename,
                        media_type=entry.document.media_type,
                        source_file_id=observation["source_id"],
                    )
                except RuntimeError:
                    committed = finish_attempt("FAILED", "local_ocr_unavailable")
                    results.append(InvoiceScanEntryResponse(
                        filename=entry.relative_path,
                        state="failed" if committed else "unknown",
                        content_sha256=entry.content_sha256,
                        error_code="local_ocr_unavailable" if committed else "attempt_superseded",
                    ))
                    continue
                except Exception:  # noqa: BLE001 - isolate one malformed document without exposing parser details.
                    committed = finish_attempt("FAILED", "document_read_failed")
                    results.append(InvoiceScanEntryResponse(
                        filename=entry.relative_path,
                        state="failed" if committed else "unknown",
                        content_sha256=entry.content_sha256,
                        error_code="document_read_failed" if committed else "attempt_superseded",
                    ))
                    continue
            finally:
                reset_tax_invoice_name_trace_context(trace_context_token)

            if result.content_sha256 != entry.content_sha256:
                committed = finish_attempt("FAILED", "content_digest_mismatch")
                results.append(InvoiceScanEntryResponse(
                    filename=entry.relative_path,
                    state="failed" if committed else "unknown",
                    content_sha256=entry.content_sha256,
                    error_code="content_digest_mismatch" if committed else "attempt_superseded",
                ))
                continue

            reader_states[attempt_id] = result.review_state.value
            # The reader's deterministic validation is authoritative for triage.
            # READY means extraction checks passed; it never means human/tax approval.
            is_passing = result.review_state == ReviewState.READY
            committed = finish_attempt(
                "SUCCEEDED" if is_passing else "NEEDS_REVIEW",
                "auto_checks_passed" if is_passing else "review_required",
            )
            if not committed:
                results.append(InvoiceScanEntryResponse(
                    filename=entry.relative_path,
                    state="unknown",
                    content_sha256=entry.content_sha256,
                    error_code="attempt_superseded",
                ))
                continue
            response_entry = InvoiceScanEntryResponse(
                filename=entry.relative_path,
                state="auto_checked" if is_passing else "needs_review",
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
                        source_text=getattr(item, "source_text", ""),
                        region=(
                            [list(point) for point in item.location.polygon]
                            if getattr(item, "location", None) is not None
                            and getattr(item.location, "polygon", None) is not None
                            else None
                        ),
                    )
                    for item in result.fields
                ],
                source_file_id=observation["source_id"],
                reader_version=getattr(result, "reader_version", None),
                schema_version=getattr(result, "schema_version", None),
                normalizer_version=getattr(result, "normalizer_version", None),
                processed_at=getattr(result, "processed_at", None),
                attempt_id=attempt_id,
                review_status="AUTO_CHECKED" if is_passing else "NEEDS_REVIEW",
            )
            issue_date = next(
                (item for item in response_entry.fields
                 if item.field_name == "issue_date" and item.confidence >= 0.90
                 and item.normalized_value is not None),
                None,
            )
            period_id = None
            if issue_date is not None and re.fullmatch(
                r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", issue_date.normalized_value
            ):
                period_id = issue_date.normalized_value[:7]
            ledger.set_attempt_scope(
                owner_id=principal.owner_sub, attempt_id=attempt_id,
                period_id=period_id,
                company_id=(
                    company_id if saved_identity is not None
                    and _matches_company_tax_id(response_entry.fields, saved_identity.tax_id)
                    else None
                ),
            )
            triage_candidates.append({
                "response": response_entry,
                "source_id": observation["source_id"],
                "filename": entry.relative_path,
                "is_passing": is_passing,
            })
            results.append(response_entry)

        passing_digests = [
            item["response"].content_sha256
            for item in triage_candidates
            if item["is_passing"] and item["response"].content_sha256 is not None
        ]
        sampled_digests = select_sampled_documents(passing_digests)
        for candidate in triage_candidates:
            response_entry = candidate["response"]
            if candidate["is_passing"]:
                sampled = response_entry.content_sha256 in sampled_digests
                triage_status = "SAMPLE_PENDING" if sampled else "AUTO_CHECKED"
                response_entry.state = "sample_pending" if sampled else "auto_checked"
                response_entry.review_status = triage_status
            else:
                triage_status = "NEEDS_REVIEW"
                response_entry.state = "needs_review"
                response_entry.review_status = triage_status
            _review_store(request).save_snapshot(
                owner_id=principal.owner_sub,
                source_id=candidate["source_id"],
                attempt_id=response_entry.attempt_id,
                filename=candidate["filename"],
                content_sha256=response_entry.content_sha256,
                payload={
                    "document_kind": response_entry.document_kind,
                    "extraction_path": response_entry.extraction_path,
                    "issues": response_entry.issues,
                    "fields": [item.model_dump() for item in response_entry.fields],
                    "reader_version": response_entry.reader_version,
                    "schema_version": response_entry.schema_version,
                    "normalizer_version": response_entry.normalizer_version,
                    "processed_at": response_entry.processed_at,
                    "triage_status": triage_status,
                    "triage_reason_codes": response_entry.issues,
                    "sampling_algorithm_version": SAMPLING_ALGORITHM_VERSION,
                    "sample_rate_percent": 5,
                },
            )
        for duplicate in pending_duplicate_events:
            _review_store(request).record_duplicate_candidate(
                owner_id=principal.owner_sub,
                source_id=duplicate["source_id"],
                candidate_path=duplicate["candidate_path"],
            )
    except (TaxInvoiceIntakeLedgerUnavailable, TaxInvoiceReviewUnavailable):
        raise HTTPException(
            status_code=503,
            detail="Local intake or review history is unavailable; scan stopped safely.",
        ) from None

    counts: dict[str, int] = {}
    reason_counts: dict[str, int] = {}
    review_without_issue_count = 0
    review_without_reason_count = 0
    identity_counts = {
        "issuer_name": 0, "recipient_name": 0,
        "issuer_tax_id": 0, "recipient_tax_id": 0,
        "documents_with_any_name": 0, "documents_with_any_tax_id": 0,
        "documents_without_identity_fields": 0,
    }
    for index, item in enumerate(results, start=1):
        counts[item.state] = counts.get(item.state, 0) + 1
        populated_fields = {
            field.field_name
            for field in item.fields
            if (field.normalized_value or field.raw_value or "").strip()
        }
        identity_present = {
            name: name in populated_fields
            for name in ("issuer_name", "recipient_name", "issuer_tax_id", "recipient_tax_id")
        }
        for name, present in identity_present.items():
            if present:
                identity_counts[name] += 1
        has_name = identity_present["issuer_name"] or identity_present["recipient_name"]
        has_tax_id = identity_present["issuer_tax_id"] or identity_present["recipient_tax_id"]
        identity_counts["documents_with_any_name"] += int(has_name)
        identity_counts["documents_with_any_tax_id"] += int(has_tax_id)
        identity_counts["documents_without_identity_fields"] += int(not (has_name or has_tax_id))
        emit_event(
            event_code="TAX_INVOICE_COMPANY_DIAG",
            component="tax_invoice",
            stage="company_identity_discovery",
            correlation=scan_correlation,
            severity="WARNING" if not (has_name or has_tax_id) else "INFO",
            fields={
                "document_index": index,
                "issuer_name_present": identity_present["issuer_name"],
                "recipient_name_present": identity_present["recipient_name"],
                "issuer_tax_id_present": identity_present["issuer_tax_id"],
                "recipient_tax_id_present": identity_present["recipient_tax_id"],
                "company_name_present": has_name,
                "tax_id_present": has_tax_id,
                "field_count": len(item.fields),
                "field_name_codes": ";".join(sorted({
                    field.field_name for field in item.fields
                    if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", field.field_name)
                })[:30]),
            },
        )
        if item.state != "needs_review":
            continue
        if not item.issues:
            review_without_issue_count += 1
        field_names = {
            field.field_name
            for field in item.fields
            if field.normalized_value not in (None, "")
        }
        missing_core = sorted(
            {"document_number", "issue_date", "total_amount"} - field_names
        )
        low_confidence = sorted(
            field.field_name for field in item.fields if field.confidence < 0.85
        )
        reasons = list(item.issues)
        reasons.extend(f"missing_core_field:{name}" for name in missing_core)
        reasons.extend(f"low_confidence_field:{name}" for name in low_confidence)
        if item.extraction_path in {"ocr", "mixed"}:
            reasons.append("ocr_requires_human_review")
        if not reasons:
            reasons.append("review_state_without_reason")
            review_without_reason_count += 1
        safe_reasons = [
            reason for reason in reasons
            if re.fullmatch(r"[a-z][a-z0-9_,:]{0,159}", reason)
        ]
        for reason in safe_reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        emit_event(
            event_code="TAX_INVOICE_DOCUMENT_DIAG",
            component="tax_invoice",
            stage="document_review",
            correlation=scan_correlation,
            severity="WARNING" if safe_reasons else "INFO",
            fields={
                "document_index": index,
                "state": item.state,
                "review_status": item.review_status,
                "reader_review_state": reader_states.get(item.attempt_id),
                "document_kind": item.document_kind,
                "extraction_path": item.extraction_path,
                "issue_codes": ";".join(item.issues),
                "review_reason_codes": ";".join(safe_reasons),
                "field_count": len(item.fields),
                "low_confidence_field_count": len(low_confidence),
                "missing_core_field_count": len(missing_core),
                "ocr_used": item.extraction_path in {"ocr", "mixed"},
            },
        )
    emit_event(
        event_code="TAX_INVOICE_SCAN_DIAG",
        component="tax_invoice",
        stage="scan_completed",
        correlation=scan_correlation,
        severity="WARNING" if review_without_reason_count else "INFO",
        fields={
            "files_seen": scan.files_seen,
            "result_count": len(results),
            "review_count": counts.get("needs_review", 0),
            "review_without_issue_count": review_without_issue_count,
            "review_without_reason_count": review_without_reason_count,
            "state_counts": ";".join(
                f"{key}={counts[key]}" for key in sorted(counts)
            ),
            "reason_counts": ";".join(
                f"{key}={reason_counts[key]}"
                for key in sorted(reason_counts, key=lambda reason: (-reason_counts[reason], reason))[:20]
            ),
            "identity_field_counts": ";".join(
                f"{key}={identity_counts[key]}" for key in sorted(identity_counts)
            ),
            "documents_with_any_company_name": identity_counts["documents_with_any_name"],
            "documents_with_any_tax_id": identity_counts["documents_with_any_tax_id"],
            "documents_without_company_identity_fields": identity_counts["documents_without_identity_fields"],
            "limit_reached": scan.limit_reached,
        },
    )
    return InvoiceFolderScanResponse(
        entries=results,
        files_seen=scan.files_seen,
        limit_reached=scan.limit_reached,
        counts=counts,
    )


@router.post("/api/tax/invoices/folder-scan", response_model=InvoiceFolderScanResponse)
def scan_invoice_folder(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
    payload: InvoiceFolderScanRequest | None = None,
) -> InvoiceFolderScanResponse:
    jobs, lock = _scan_job_registry(request)
    scan_id = "direct-" + secrets.token_hex(16)
    with lock:
        clearing = getattr(request.app.state, "tax_invoice_clear_in_progress", set())
        if principal.owner_sub in clearing:
            raise HTTPException(status_code=409, detail="Invoice data cleanup is running.")
        if any(value.get("owner_id") == principal.owner_sub and value.get("status") == "running" for value in jobs.values()):
            raise HTTPException(status_code=409, detail="An invoice scan is already running.")
        jobs[scan_id] = {"owner_id": principal.owner_sub, "status": "running", "created": time.monotonic()}
    try:
        return _execute_invoice_folder_scan(request, principal, payload)
    finally:
        with lock:
            jobs.pop(scan_id, None)


@router.post("/api/tax/invoices/folder-scan-jobs", response_model=ScanJobStartResponse)
def start_invoice_folder_scan_job(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
    payload: InvoiceFolderScanRequest | None = None,
) -> ScanJobStartResponse:
    try:
        configured = _store(request).get(owner_id=principal.owner_sub)
    except TaxInvoiceFolderStoreError:
        raise HTTPException(status_code=503, detail="Local folder settings are unavailable.") from None
    if configured is None:
        raise HTTPException(status_code=409, detail="Configure an invoice folder before scanning.")
    job_id = secrets.token_urlsafe(24)
    jobs, lock = _scan_job_registry(request)
    now = time.monotonic()
    with lock:
        clearing = getattr(request.app.state, "tax_invoice_clear_in_progress", set())
        if principal.owner_sub in clearing:
            raise HTTPException(status_code=409, detail="Invoice data cleanup is running.")
        expired = [key for key, value in jobs.items() if now - value.get("created", now) > 7200]
        for key in expired:
            jobs.pop(key, None)
        if any(value.get("owner_id") == principal.owner_sub and value.get("status") == "running" for value in jobs.values()):
            raise HTTPException(status_code=409, detail="An invoice scan is already running.")
        jobs[job_id] = {
            "owner_id": principal.owner_sub, "status": "running", "phase": "discovering",
            "processed": 0, "total": None, "percent": None, "entries": [],
            "files_seen": 0, "limit_reached": False, "counts": {},
            "error_code": None, "created": now,
        }

    def report_progress(phase: str, processed: int, total: int | None) -> None:
        _update_scan_job(
            request, job_id, phase=phase, processed=processed, total=total,
            percent=(min(99, int(processed * 100 / total)) if total else None),
        )

    def run_scan() -> None:
        try:
            result = _execute_invoice_folder_scan(
                request, principal, payload, progress_callback=report_progress,
            )
            _update_scan_job(
                request, job_id, status="completed", phase="completed",
                processed=len(result.entries), total=len(result.entries), percent=100,
                entries=[entry.model_dump() for entry in result.entries],
                files_seen=result.files_seen, limit_reached=result.limit_reached,
                counts=result.counts, error_code=None,
            )
        except HTTPException:
            _update_scan_job(request, job_id, status="failed", phase="failed", error_code="scan_unavailable")
        except Exception:  # noqa: BLE001 - keep private filesystem/parser details out of job status.
            _update_scan_job(request, job_id, status="failed", phase="failed", error_code="scan_failed")

    threading.Thread(target=run_scan, name="tax-invoice-scan", daemon=True).start()
    return ScanJobStartResponse(job_id=job_id)


@router.get("/api/tax/invoices/folder-scan-jobs/{job_id}", response_model=ScanJobStatusResponse)
def get_invoice_folder_scan_job(
    job_id: str,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> ScanJobStatusResponse:
    jobs, lock = _scan_job_registry(request)
    with lock:
        job = jobs.get(job_id)
        if job is None or job.get("owner_id") != principal.owner_sub:
            raise HTTPException(status_code=404, detail="Scan job not found.")
        snapshot = {key: value for key, value in job.items() if key not in {"owner_id", "created"}}
    return ScanJobStatusResponse(job_id=job_id, **snapshot)



@router.get("/api/tax/invoices/cleanup/scopes")
def list_invoice_cleanup_scopes(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> dict:
    try:
        return _ledger(request).list_cleanup_scopes(owner_id=principal.owner_sub)
    except TaxInvoiceIntakeLedgerUnavailable:
        raise HTTPException(status_code=503, detail="Invoice cleanup scopes are unavailable.") from None


@router.post("/api/tax/invoices/cleanup/preview")
def preview_invoice_cleanup(
    payload: CleanupScopeRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> dict:
    try:
        attempt_ids = _ledger(request).resolve_cleanup_attempts(
            owner_id=principal.owner_sub, scope_type=payload.scope_type, scope_id=payload.scope_id,
        )
        review = _review_store(request).count_attempt_history(
            owner_id=principal.owner_sub, attempt_ids=attempt_ids,
        )
        return {
            "scope_type": payload.scope_type, "scope_id": payload.scope_id,
            "documents": len(attempt_ids), "review": review,
            "permanent": True, "original_files_retained": True,
        }
    except ValueError:
        raise HTTPException(status_code=422, detail="Cleanup scope is invalid.") from None
    except (TaxInvoiceIntakeLedgerUnavailable, TaxInvoiceReviewUnavailable):
        raise HTTPException(status_code=503, detail="Cleanup impact could not be calculated.") from None


@router.delete("/api/tax/invoices/imported-data")
def clear_imported_invoice_data(
    payload: CleanupScopeRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> dict:
    """Permanently delete only the selected import, month, or company records."""
    jobs, jobs_lock = _scan_job_registry(request)
    with jobs_lock:
        if any(value.get("owner_id") == principal.owner_sub and value.get("status") == "running" for value in jobs.values()):
            raise HTTPException(status_code=409, detail="An invoice scan is running; clear was not started.")
        clearing = getattr(request.app.state, "tax_invoice_clear_in_progress", set())
        if principal.owner_sub in clearing:
            raise HTTPException(status_code=409, detail="Invoice data cleanup is already running.")
        clearing.add(principal.owner_sub)
        request.app.state.tax_invoice_clear_in_progress = clearing
    try:
        ledger = _ledger(request)
        attempt_ids = ledger.resolve_cleanup_attempts(
            owner_id=principal.owner_sub, scope_type=payload.scope_type, scope_id=payload.scope_id,
        )
        # Review records are purged first. Retrying after a later-store failure is safe.
        review_store = _review_store(request)
        review_counts = review_store.count_attempt_history(
            owner_id=principal.owner_sub, attempt_ids=attempt_ids,
        )
        if (
            payload.expected_documents is not None
            and payload.expected_documents != len(attempt_ids)
        ) or (
            payload.expected_snapshots is not None
            and payload.expected_snapshots != review_counts["snapshots"]
        ) or (
            payload.expected_review_events is not None
            and payload.expected_review_events != review_counts["review_events"]
        ):
            raise HTTPException(status_code=409, detail="Cleanup preview is stale. Refresh the impact preview before deleting.")
        if payload.scope_type == "company":
            try:
                current = _store(request).get_company_identity(owner_id=principal.owner_sub)
                if current is not None:
                    current_id = hashlib.sha256(
                        current.tax_id.encode()
                    ).hexdigest()[:32]
                    if current_id == payload.scope_id:
                        _store(request).clear_company_identity(owner_id=principal.owner_sub)
            except TaxInvoiceFolderStoreError:
                raise HTTPException(status_code=503, detail="Company data deletion did not complete; retry the same cleanup scope.") from None
        review_counts = review_store.delete_attempt_history(
            owner_id=principal.owner_sub, attempt_ids=attempt_ids,
        )
        intake_counts = ledger.delete_scoped_attempts(
            owner_id=principal.owner_sub, attempt_ids=attempt_ids,
        )
        return {
            "cleared": True, "scope_type": payload.scope_type, "scope_id": payload.scope_id,
            "review": review_counts, "intake": intake_counts,
            "original_files": "retained", "folder_settings": "retained",
        }
    except ValueError:
        raise HTTPException(status_code=422, detail="Cleanup scope is invalid.") from None
    except (TaxInvoiceReviewUnavailable, TaxInvoiceIntakeLedgerUnavailable):
        raise HTTPException(status_code=503, detail="Permanent deletion did not complete. Retry the same cleanup scope before importing.") from None
    finally:
        with jobs_lock:
            clearing = getattr(request.app.state, "tax_invoice_clear_in_progress", set())
            clearing.discard(principal.owner_sub)


@router.get("/api/tax/invoices/reviews")
def list_invoice_reviews(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> list[dict]:
    try:
        return _review_store(request).list_snapshots(owner_id=principal.owner_sub)
    except (TaxInvoiceReviewUnavailable, ValueError):
        raise HTTPException(status_code=503, detail="Local review history is unavailable.") from None


@router.get("/api/tax/invoices/reviews/{attempt_id}/preview")
def preview_invoice_source(
    attempt_id: str,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
):
    """Preview the original local document after verifying owner, path and content digest."""
    try:
        snapshot = _review_store(request).get_snapshot(
            owner_id=principal.owner_sub,
            attempt_id=attempt_id,
        )
        folder_settings = _store(request).get(owner_id=principal.owner_sub)
    except (TaxInvoiceReviewUnavailable, TaxInvoiceFolderStoreError, ValueError):
        raise HTTPException(status_code=503, detail="Local invoice source is unavailable.") from None
    if snapshot is None or folder_settings is None:
        raise HTTPException(status_code=404, detail="Invoice source not found.")
    root = folder_settings.folder.resolve()
    try:
        source = (root / snapshot["filename"]).resolve(strict=True)
        if not source.is_relative_to(root) or not source.is_file():
            raise HTTPException(status_code=404, detail="Invoice source not found.")
        if source.stat().st_size > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Invoice preview exceeds the 25 MiB limit.")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Invoice source is no longer available.") from None
    except OSError:
        raise HTTPException(status_code=503, detail="Invoice source could not be read.") from None
    if digest != snapshot["content_sha256"]:
        raise HTTPException(status_code=409, detail="Invoice source changed after scanning. Scan the folder again.")
    media_type = mimetypes.guess_type(source.name)[0]
    if media_type not in {"application/pdf", "image/jpeg", "image/png", "image/webp", "image/tiff"}:
        raise HTTPException(status_code=415, detail="Preview is available only for PDF and image documents.")
    return FileResponse(
        source,
        media_type=media_type,
        filename=source.name,
        content_disposition_type="inline",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )


@router.post("/api/tax/invoices/reviews/action")
def apply_invoice_review_action(
    payload: InvoiceReviewActionRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> dict:
    try:
        return _review_store(request).append_action(
            owner_id=principal.owner_sub,
            reviewer_id=principal.owner_sub,
            attempt_id=payload.attempt_id,
            action=payload.action,
            reason_code=payload.reason_code,
            field_name=payload.field_name,
            corrected_value=payload.corrected_value,
        )
    except TaxInvoiceReviewNotFound:
        raise HTTPException(status_code=404, detail="Review item not found.") from None
    except TaxInvoiceReviewConflict:
        raise HTTPException(status_code=409, detail="Review action conflicts with the current status.") from None
    except ValueError:
        raise HTTPException(status_code=422, detail="Review action or reason is invalid.") from None
    except TaxInvoiceReviewUnavailable:
        raise HTTPException(status_code=503, detail="Local review history is unavailable.") from None


@router.post("/api/tax/invoices/report.xlsx")
def download_invoice_report(
    payload: InvoiceReportRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(_principal)],
) -> StreamingResponse:
    """Create a draft XLSX from owner-scoped persisted review snapshots."""
    try:
        store = _review_store(request)
        authoritative_entries: list[dict] = []
        state_names = {
            "PENDING_REVIEW": "needs_review",
            "NEEDS_REVIEW": "needs_review",
            "SAMPLE_PENDING": "sample_pending",
            "AUTO_CHECKED": "auto_checked",
            "HUMAN_VERIFIED": "human_verified",
            "DEFERRED": "deferred",
            "REJECTED": "rejected",
        }
        for candidate in payload.entries:
            attempt_id = candidate.attempt_id
            digest = candidate.content_sha256
            snapshot = store.get_snapshot(
                owner_id=principal.owner_sub,
                attempt_id=attempt_id,
            )
            if snapshot is None or snapshot["content_sha256"] != digest:
                continue
            saved = snapshot["payload"]
            review_status = snapshot["status"]
            authoritative_entries.append({
                "filename": snapshot["filename"],
                "content_sha256": snapshot["content_sha256"],
                "state": state_names.get(review_status, "unknown"),
                "review_status": review_status,
                "document_kind": saved.get("document_kind"),
                "extraction_path": saved.get("extraction_path"),
                "issues": saved.get("issues", []),
                "fields": saved.get("fields", []),
                "error_code": None,
            })
        if not authoritative_entries:
            raise HTTPException(
                status_code=409,
                detail="No saved invoice scan data is available to export. Scan the folder again.",
            )
        identity = _store(request).get_company_identity(owner_id=principal.owner_sub)
        content = build_invoice_report_xlsx(
            authoritative_entries,
            company_identity=(
                {"company_name": identity.company_name, "tax_id": identity.tax_id,
                 "branch_code": identity.branch_code, "branch_name": identity.branch_name}
                if identity is not None else None
            ),
        )
    except (TypeError, ValueError, KeyError):
        raise HTTPException(status_code=422, detail="Invoice report data is invalid.") from None
    except TaxInvoiceReviewUnavailable:
        raise HTTPException(status_code=503, detail="Local review history is unavailable.") from None
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="tax-invoice-report-draft.xlsx"'},
    )
