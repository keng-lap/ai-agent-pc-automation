"""Deterministic VAT working-package projection with explicit human and scope gates.

This module does not determine legal input-VAT eligibility or calculate statutory PP30
lines. It aggregates only explicitly accepted, reviewed source records and exposes
unresolved records as export-blocking exceptions.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum


class RegisterKind(StrEnum):
    SALES = "sales"
    PURCHASES = "purchases"


class RecordDisposition(StrEnum):
    ACCEPTED = "accepted"
    EXCLUDED = "excluded"
    PENDING_REVIEW = "pending_review"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class InputVatDecision(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    ELIGIBLE = "eligible"
    NOT_ELIGIBLE = "not_eligible"
    UNRESOLVED = "unresolved"


class DocumentKind(StrEnum):
    INVOICE = "invoice"
    DEBIT_NOTE = "debit_note"
    CREDIT_NOTE = "credit_note"


@dataclass(frozen=True)
class VatWorkingScope:
    taxpayer_id: str
    establishment_code: str
    tax_period: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"\d{13}", self.taxpayer_id):
            raise ValueError("taxpayer_id must contain 13 digits")
        if not re.fullmatch(r"\d{5}", self.establishment_code):
            raise ValueError("establishment_code must contain 5 digits")
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", self.tax_period):
            raise ValueError("tax_period must use YYYY-MM")


@dataclass(frozen=True)
class VatSourceRecord:
    record_id: str
    taxpayer_id: str
    establishment_code: str
    tax_period: str
    register: RegisterKind
    document_kind: DocumentKind
    document_number: str
    issue_date: str
    taxable_base: Decimal
    vat_amount: Decimal
    source_sha256: str
    source_file_id: str
    source_page: int
    source_fields: tuple[str, ...]
    disposition: RecordDisposition
    reviewer_id: str | None = None
    reviewer_event_id: str | None = None
    input_vat_decision: InputVatDecision = InputVatDecision.NOT_APPLICABLE
    original_document_reference: str | None = None


@dataclass(frozen=True)
class VatRegisterRow:
    record_id: str
    register: RegisterKind
    document_kind: DocumentKind
    document_number: str
    issue_date: str
    taxable_base: Decimal
    vat_amount: Decimal
    source_sha256: str
    source_file_id: str
    source_page: int
    source_fields: tuple[str, ...]
    reviewer_id: str
    reviewer_event_id: str
    original_document_reference: str | None


@dataclass(frozen=True)
class RegisterTotals:
    document_count: int
    taxable_base: Decimal
    vat_amount: Decimal


@dataclass(frozen=True)
class VatWorkingPackage:
    scope: VatWorkingScope
    sales_rows: tuple[VatRegisterRow, ...]
    purchase_rows: tuple[VatRegisterRow, ...]
    sales_totals: RegisterTotals
    purchase_totals: RegisterTotals
    disposition_counts: tuple[tuple[str, int], ...]
    out_of_scope_count: int
    export_blockers: tuple[str, ...]
    manifest_sha256: str

    @property
    def export_ready(self) -> bool:
        return not self.export_blockers


class VatPackageValidationError(ValueError):
    """Raised when source evidence cannot safely enter a VAT working package."""


def round_money(value: Decimal, *, rounding: str) -> Decimal:
    """Round only when a caller supplies the approved policy explicitly."""
    if rounding not in {ROUND_HALF_UP}:
        raise ValueError("unsupported rounding policy")
    return value.quantize(Decimal("0.01"), rounding=rounding)


def build_vat_working_package(
    records: tuple[VatSourceRecord, ...],
    *,
    scope: VatWorkingScope,
    final_review_approved: bool,
) -> VatWorkingPackage:
    """Project reviewed records into separate registers without legal inference."""
    scoped: list[VatSourceRecord] = []
    out_of_scope = 0
    for record in records:
        if (
            record.taxpayer_id != scope.taxpayer_id
            or record.establishment_code != scope.establishment_code
            or record.tax_period != scope.tax_period
        ):
            out_of_scope += 1
            continue
        scoped.append(record)

    counts = Counter(record.disposition.value for record in scoped)
    blockers: set[str] = set()
    rows: list[VatRegisterRow] = []
    seen_source_hashes: set[str] = set()
    for record in sorted(scoped, key=lambda item: item.record_id):
        if record.disposition == RecordDisposition.PENDING_REVIEW:
            blockers.add(f"pending_review:{record.record_id}")
            continue
        if record.disposition == RecordDisposition.DUPLICATE:
            blockers.add(f"duplicate_candidate:{record.record_id}")
            continue
        if record.disposition != RecordDisposition.ACCEPTED:
            continue
        if record.source_sha256 in seen_source_hashes:
            blockers.add(f"duplicate_content_hash:{record.record_id}")
            continue
        if record.register == RegisterKind.PURCHASES:
            if record.input_vat_decision == InputVatDecision.UNRESOLVED:
                blockers.add(f"input_vat_unresolved:{record.record_id}")
                continue
            if record.input_vat_decision != InputVatDecision.ELIGIBLE:
                continue
        if not record.reviewer_id or not record.reviewer_event_id:
            blockers.add(f"missing_reviewer_approval:{record.record_id}")
            continue
        if (
            not record.source_file_id
            or record.source_page < 1
            or not record.source_fields
            or not re.fullmatch(r"[0-9a-f]{64}", record.source_sha256)
        ):
            raise VatPackageValidationError(
                f"accepted record {record.record_id} has incomplete source provenance"
            )
        if record.tax_period != record.issue_date[:7]:
            blockers.add(f"issue_date_period_mismatch:{record.record_id}")
            continue
        if (
            record.document_kind in {DocumentKind.DEBIT_NOTE, DocumentKind.CREDIT_NOTE}
            and not record.original_document_reference
        ):
            blockers.add(f"missing_original_document_reference:{record.record_id}")
            continue
        seen_source_hashes.add(record.source_sha256)
        rows.append(
            VatRegisterRow(
                record_id=record.record_id,
                register=record.register,
                document_kind=record.document_kind,
                document_number=record.document_number,
                issue_date=record.issue_date,
                taxable_base=record.taxable_base,
                vat_amount=record.vat_amount,
                source_sha256=record.source_sha256,
                source_file_id=record.source_file_id,
                source_page=record.source_page,
                source_fields=record.source_fields,
                reviewer_id=record.reviewer_id,
                reviewer_event_id=record.reviewer_event_id,
                original_document_reference=record.original_document_reference,
            )
        )

    if not final_review_approved:
        blockers.add("final_human_review_not_approved")

    sales = tuple(sorted(
        (row for row in rows if row.register == RegisterKind.SALES),
        key=lambda row: (row.issue_date, row.document_number, row.record_id),
    ))
    purchases = tuple(sorted(
        (row for row in rows if row.register == RegisterKind.PURCHASES),
        key=lambda row: (row.issue_date, row.document_number, row.record_id),
    ))

    def totals(items: tuple[VatRegisterRow, ...]) -> RegisterTotals:
        return RegisterTotals(
            document_count=len(items),
            taxable_base=sum((row.taxable_base for row in items), Decimal(0)),
            vat_amount=sum((row.vat_amount for row in items), Decimal(0)),
        )

    manifest = {
        "scope": {
            "taxpayer_id": scope.taxpayer_id,
            "establishment_code": scope.establishment_code,
            "tax_period": scope.tax_period,
        },
        "sales": [
            [row.record_id, row.source_sha256, row.reviewer_event_id] for row in sales
        ],
        "purchases": [
            [row.record_id, row.source_sha256, row.reviewer_event_id] for row in purchases
        ],
        "disposition_counts": sorted(counts.items()),
        "out_of_scope_count": out_of_scope,
        "export_blockers": sorted(blockers),
    }
    manifest_sha256 = hashlib.sha256(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return VatWorkingPackage(
        scope=scope,
        sales_rows=sales,
        purchase_rows=purchases,
        sales_totals=totals(sales),
        purchase_totals=totals(purchases),
        disposition_counts=tuple(sorted(counts.items())),
        out_of_scope_count=out_of_scope,
        export_blockers=tuple(sorted(blockers)),
        manifest_sha256=manifest_sha256,
    )
