from __future__ import annotations

import hashlib
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal

import pytest

from agent_backend.tax_vat_reconciliation import (
    DocumentKind,
    InputVatDecision,
    RecordDisposition,
    RegisterKind,
    VatPackageValidationError,
    VatSourceRecord,
    VatWorkingScope,
    build_vat_working_package,
    round_money,
)

SCOPE = VatWorkingScope("0105551234567", "00000", "2026-12")
HASH_A = "a" * 64
HASH_B = "b" * 64


def record(
    record_id: str,
    *,
    register: RegisterKind = RegisterKind.SALES,
    disposition: RecordDisposition = RecordDisposition.ACCEPTED,
    base: str = "1000.00",
    vat: str = "70.00",
    taxpayer_id: str = "0105551234567",
    branch: str = "00000",
    period: str = "2026-12",
    issue_date: str = "2026-12-24",
    document_kind: DocumentKind = DocumentKind.INVOICE,
    eligibility: InputVatDecision = InputVatDecision.NOT_APPLICABLE,
    original_reference: str | None = None,
    reviewer: str | None = "reviewer-1",
    event: str | None = "review-event-1",
    source_page: int = 1,
    source_fields: tuple[str, ...] = ("taxable_base", "vat_amount"),
) -> VatSourceRecord:
    return VatSourceRecord(
        record_id=record_id,
        taxpayer_id=taxpayer_id,
        establishment_code=branch,
        tax_period=period,
        register=register,
        document_kind=document_kind,
        document_number=f"DOC-{record_id}",
        issue_date=issue_date,
        taxable_base=Decimal(base),
        vat_amount=Decimal(vat),
        source_sha256=hashlib.sha256(record_id.encode()).hexdigest(),
        source_file_id=f"source-{record_id}",
        source_page=source_page,
        source_fields=source_fields,
        disposition=disposition,
        reviewer_id=reviewer,
        reviewer_event_id=event,
        input_vat_decision=eligibility,
        original_document_reference=original_reference,
    )


def test_end_to_end_register_totals_include_only_reviewed_accepted_records() -> None:
    records = (
        record("sale-1", base="1000.00", vat="70.00"),
        record("sale-2", base="500.00", vat="35.00"),
        record("purchase-1", register=RegisterKind.PURCHASES,
               eligibility=InputVatDecision.ELIGIBLE, base="300.00", vat="21.00"),
        record("purchase-2", register=RegisterKind.PURCHASES,
               eligibility=InputVatDecision.UNRESOLVED, base="900.00", vat="63.00"),
        record("excluded-1", disposition=RecordDisposition.EXCLUDED),
        record("duplicate-1", disposition=RecordDisposition.DUPLICATE),
        record("failed-1", disposition=RecordDisposition.FAILED),
        record("pending-1", disposition=RecordDisposition.PENDING_REVIEW),
    )
    package = build_vat_working_package(
        records, scope=SCOPE, final_review_approved=True
    )

    assert [row.record_id for row in package.sales_rows] == ["sale-1", "sale-2"]
    assert [row.record_id for row in package.purchase_rows] == ["purchase-1"]
    assert package.sales_totals.document_count == 2
    assert package.sales_totals.taxable_base == Decimal("1500.00")
    assert package.sales_totals.vat_amount == Decimal("105.00")
    assert package.purchase_totals.document_count == 1
    assert package.purchase_totals.taxable_base == Decimal("300.00")
    assert package.purchase_totals.vat_amount == Decimal("21.00")
    assert "pending_review:pending-1" in package.export_blockers
    assert "duplicate_candidate:duplicate-1" in package.export_blockers
    assert "duplicate_candidate:duplicate-1" in package.export_blockers
    assert "input_vat_unresolved:purchase-2" in package.export_blockers
    assert not package.export_ready


def test_sales_and_purchase_registers_are_separate_and_traceable() -> None:
    package = build_vat_working_package(
        (
            record("sale-1"),
            record("purchase-1", register=RegisterKind.PURCHASES,
                   eligibility=InputVatDecision.ELIGIBLE),
        ),
        scope=SCOPE,
        final_review_approved=True,
    )

    for row in (*package.sales_rows, *package.purchase_rows):
        assert row.source_file_id.startswith("source-")
        assert row.source_page == 1
        assert row.source_fields
        assert len(row.source_sha256) == 64
        assert row.reviewer_id == "reviewer-1"
        assert row.reviewer_event_id == "review-event-1"


def test_duplicate_failed_and_pending_records_never_double_count() -> None:
    package = build_vat_working_package(
        (
            record("sale-1"),
            record("duplicate-1", disposition=RecordDisposition.DUPLICATE),
            record("failed-1", disposition=RecordDisposition.FAILED),
            record("pending-1", disposition=RecordDisposition.PENDING_REVIEW),
        ),
        scope=SCOPE,
        final_review_approved=True,
    )

    assert package.sales_totals.document_count == 1
    assert package.sales_totals.taxable_base == Decimal("1000.00")
    assert package.sales_totals.vat_amount == Decimal("70.00")


def test_two_accepted_records_with_same_source_hash_cannot_double_count() -> None:
    package = build_vat_working_package(
        (record("sale-1"), record("copy-1")),
        scope=SCOPE,
        final_review_approved=True,
    )

    assert package.sales_totals.document_count == 1
    assert len(package.sales_rows) == 1
    assert "duplicate_content_hash:sale-1" in package.export_blockers
    assert not package.export_ready


@pytest.mark.parametrize(
    ("taxpayer", "branch", "period"),
    [
        ("0105559999999", "00000", "2026-12"),
        ("0105551234567", "00001", "2026-12"),
        ("0105551234567", "00000", "2027-01"),
    ],
)
def test_cross_taxpayer_establishment_and_period_records_do_not_leak(
    taxpayer: str, branch: str, period: str
) -> None:
    package = build_vat_working_package(
        (record("sale-1"), record("foreign-1", taxpayer_id=taxpayer,
                                  branch=branch, period=period)),
        scope=SCOPE,
        final_review_approved=True,
    )

    assert [row.record_id for row in package.sales_rows] == ["sale-1"]
    assert package.out_of_scope_count == 1
    assert package.sales_totals.taxable_base == Decimal("1000.00")


def test_export_is_blocked_until_final_human_review_is_approved() -> None:
    package = build_vat_working_package(
        (record("sale-1"),), scope=SCOPE, final_review_approved=False
    )

    assert not package.export_ready
    assert package.export_blockers == ("final_human_review_not_approved",)


def test_accepted_rows_require_source_provenance_and_reviewer_event() -> None:
    no_provenance = record("sale-1", source_fields=())
    with pytest.raises(VatPackageValidationError, match="incomplete source provenance"):
        build_vat_working_package(
            (no_provenance,), scope=SCOPE, final_review_approved=True
        )

    no_reviewer = record("sale-1", reviewer=None, event=None)
    package = build_vat_working_package(
        (no_reviewer,), scope=SCOPE, final_review_approved=True
    )
    assert not package.export_ready
    assert "missing_reviewer_approval:sale-1" in package.export_blockers


def test_debit_and_credit_notes_require_original_invoice_link() -> None:
    unlinked_credit = record(
        "credit-1", document_kind=DocumentKind.CREDIT_NOTE,
        base="-100.00", vat="-7.00",
    )
    linked_debit = record(
        "debit-1", document_kind=DocumentKind.DEBIT_NOTE,
        base="100.00", vat="7.00", original_reference="INV-ORIGINAL-1",
    )
    package = build_vat_working_package(
        (unlinked_credit, linked_debit), scope=SCOPE, final_review_approved=True
    )

    assert [row.record_id for row in package.sales_rows] == ["debit-1"]
    assert "missing_original_document_reference:credit-1" in package.export_blockers


def test_regeneration_is_deterministic_and_changes_when_review_evidence_changes() -> None:
    source = record("sale-1")
    first = build_vat_working_package(
        (source,), scope=SCOPE, final_review_approved=True
    )
    replay = build_vat_working_package(
        (source,), scope=SCOPE, final_review_approved=True
    )
    revised = build_vat_working_package(
        (record("sale-1", event="review-event-2"),),
        scope=SCOPE,
        final_review_approved=True,
    )

    assert first.manifest_sha256 == replay.manifest_sha256
    assert first.manifest_sha256 != revised.manifest_sha256


def test_rounding_is_explicit_not_implicit() -> None:
    assert round_money(Decimal("1.005"), rounding=ROUND_HALF_UP) == Decimal("1.01")
    with pytest.raises(ValueError, match="unsupported rounding"):
        round_money(Decimal("1.005"), rounding="implicit")


def test_two_accepted_records_with_same_source_hash_cannot_double_count() -> None:
    original = record("sale-1")
    duplicate = replace(
        record("copy-1"),
        source_sha256=original.source_sha256,
    )
    package = build_vat_working_package(
        (original, duplicate), scope=SCOPE, final_review_approved=True
    )

    assert package.sales_totals.document_count == 1
    assert len(package.sales_rows) == 1
    assert "duplicate_content_hash:sale-1" in package.export_blockers
    assert not package.export_ready
