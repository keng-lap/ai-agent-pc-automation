"""Structural acceptance tests for the synthetic Notification No. 89 VAT register fixtures.

These tests validate fixture integrity and documented row-granularity examples only.
They do not calculate tax liability or establish legal eligibility.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "tax_vat_register_golden_v1.json"


@pytest.fixture(scope="module")
def fixture() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _source_map(fixture: dict[str, Any]) -> dict[str, dict[str, Any]]:
    sources = fixture["source_documents"]
    return {source["id"]: source for source in sources}


def test_source_document_and_register_ids_are_unique(fixture: dict[str, Any]) -> None:
    source_ids = [source["id"] for source in fixture["source_documents"]]
    row_ids = [row["id"] for row in fixture["register_projections"]]
    assert len(source_ids) == len(set(source_ids))
    assert len(row_ids) == len(set(row_ids))


def test_register_projection_sources_exist(fixture: dict[str, Any]) -> None:
    sources = _source_map(fixture)
    for row in fixture["register_projections"]:
        source_ids = (
            [row["source_document_id"]]
            if "source_document_id" in row
            else row["source_document_ids"]
        )
        assert source_ids
        assert set(source_ids) <= sources.keys()


def test_money_is_encoded_as_decimal_strings(fixture: dict[str, Any]) -> None:
    money_key = re.compile(r"(?:amount|base|vat|total|magnitude)$", re.IGNORECASE)
    for record in [
        *fixture["source_documents"],
        *fixture["register_projections"],
    ]:
        for key, value in record.items():
            if money_key.search(key) and value is not None and not isinstance(value, bool):
                assert isinstance(value, str), (record.get("id"), key, value)
                Decimal(value)


def test_100_full_form_sales_invoices_can_use_linked_daily_summary(
    fixture: dict[str, Any],
) -> None:
    group = next(
        item
        for item in fixture["daily_summary_groups"]
        if item["id"] == "SALES-DAILY-100-001"
    )
    sources = _source_map(fixture)
    source_ids = group["source_document_ids"]
    assert group["invoice_count"] == 100
    assert len(source_ids) == 100
    assert all(
        sources[source_id]["seller_establishment_id"] == group["establishment_id"]
        for source_id in source_ids
    )
    base = sum(
        (Decimal(sources[source_id]["taxable_base"]) for source_id in source_ids),
        Decimal(0),
    )
    vat = sum((Decimal(sources[source_id]["vat_amount"]) for source_id in source_ids), Decimal(0))
    assert base == Decimal(group["daily_summary_evidence"]["taxable_base_total"])
    assert vat == Decimal(group["daily_summary_evidence"]["vat_total"])
    assert group["preserve_all_invoice_evidence"] is True
    assert len(group["daily_summary_evidence"]["invoice_numbers"]) == 100
    assert len(group["daily_summary_evidence"]["buyer_names"]) == 100
    assert set(group["daily_summary_evidence"]["invoice_numbers"]) == {
        sources[source_id]["document_number"] for source_id in source_ids
    }
    assert set(group["daily_summary_evidence"]["buyer_names"]) == {
        sources[source_id]["recipient_name"] for source_id in source_ids
    }


def test_99_invoices_and_100_without_summary_remain_individual(
    fixture: dict[str, Any],
) -> None:
    groups = {item["id"]: item for item in fixture["daily_summary_groups"]}
    assert groups["SALES-DAILY-99-001"]["invoice_count"] == 99
    assert groups["SALES-DAILY-99-001"]["expected_projection"] == "99_individual_rows"
    no_summary = groups["SALES-DAILY-100-NO-SUMMARY"]
    assert no_summary["invoice_count"] == 100
    assert no_summary["daily_summary_evidence"] is None
    assert no_summary["expected_projection"] == "100_individual_rows"


def test_daily_summary_threshold_is_not_pooled_across_establishments(
    fixture: dict[str, Any],
) -> None:
    group = next(
        item
        for item in fixture["daily_summary_groups"]
        if item["id"] == "SALES-DAILY-CROSS-BRANCH-001"
    )
    assert len(group["establishment_groups"]) == 2
    for establishment_group in group["establishment_groups"]:
        assert establishment_group["invoice_count"] == 50
        assert len(establishment_group["source_document_ids"]) == 50
        assert establishment_group["invoice_count"] < 100
    assert (
        group["expected_projection"]
        == "two_branch_partitions_no_daily_summary_exception_by_pooling"
    )


def test_purchase_register_order_uses_receipt_sequence_not_invoice_date(
    fixture: dict[str, Any],
) -> None:
    rows = [
        row
        for row in fixture["register_projections"]
        if row["register_type"] == "purchase_vat"
    ]
    assert [row["receipt_sequence"] for row in rows] == [1, 2, 3, 4, 5]
    first_invoice, second_invoice = rows[0], rows[1]
    assert first_invoice["invoice_date"] == "2026-12-03"
    assert second_invoice["invoice_date"] == "2026-11-29"
    assert first_invoice["entry_trigger_date"] < second_invoice["entry_trigger_date"]


@pytest.mark.parametrize(
    ("register_type", "source_ids"),
    [
        ("sales_vat", {"SALE-DN-001", "SALE-CN-001"}),
        ("purchase_vat", {"PUR-DN-001", "PUR-CN-001"}),
    ],
)
def test_debit_and_credit_notes_are_separate_rows_with_original_links(
    fixture: dict[str, Any],
    register_type: str,
    source_ids: set[str],
) -> None:
    rows = [
        row
        for row in fixture["register_projections"]
        if row["register_type"] == register_type
        and row.get("source_document_id") in source_ids
    ]
    assert {row["source_document_id"] for row in rows} == source_ids
    for row in rows:
        assert row["row_granularity"] == "one_per_note"
        assert row["original_document_id"]
        assert row["tax_effect_direction"] == "PENDING_APPROVED_RULE"


def test_mixed_use_purchase_is_not_included_before_human_review(
    fixture: dict[str, Any],
) -> None:
    row = next(
        item
        for item in fixture["register_projections"]
        if item["id"] == "PURCHASE-MIXED-001"
    )
    assert row["total_base"] == "1000.00"
    assert row["total_vat"] == "70.00"
    assert row["deductible_base"] is None
    assert row["deductible_vat"] is None
    assert row["eligibility_state"] == "REVIEW_REQUIRED"
    assert row["expected_include_in_approved_input_vat"] is False


def test_corrections_are_append_only_and_auditable(fixture: dict[str, Any]) -> None:
    event = next(
        item
        for item in fixture["review_events"]
        if item["event_type"] == "correction"
    )
    assert event["before"] != event["after"]
    assert event["actor_id"]
    assert event["occurred_at"]
    assert event["reason_code"]
    assert event["source_reference"]
    assert event["expected_behavior"] == "append_event_preserve_original_and_previous_export"


def test_working_day_deadline_is_not_fabricated(fixture: dict[str, Any]) -> None:
    assert any(
        item["id"] == "CTRL-014"
        and item["expected"] == "DEADLINE_NOT_COMPUTED"
        for item in fixture["expected_controls"]
    )
    for row in fixture["register_projections"]:
        if row.get("deadline_rule") == "within_3_working_days":
            assert row.get("entry_trigger")
            assert row.get("entry_trigger_date")



def test_simplified_invoice_uses_its_own_daily_aggregation_rule(
    fixture: dict[str, Any],
) -> None:
    row = next(
        item
        for item in fixture["register_projections"]
        if item["id"] == "SALES-SIMPLE-DAILY-001"
    )
    source = _source_map(fixture)[row["source_document_ids"][0]]
    assert source["document_type"] == "simplified_tax_invoice"
    assert row["row_granularity"] == "daily_aggregate_simplified_invoice_rule"
    assert row["taxable_base"] == "300.00"
    assert row["vat_amount"] == "21.00"


def test_same_taxpayer_multiple_establishments_keep_separate_register_rows(
    fixture: dict[str, Any],
) -> None:
    rows = [
        row
        for row in fixture["register_projections"]
        if row["register_type"] == "sales_vat"
        and row.get("source_document_id") in {"SALE-FULL-001", "SALE-BRANCH2-001"}
    ]
    assert {row["establishment_id"] for row in rows} == {
        "SYN-BRANCH-00000",
        "SYN-BRANCH-00002",
    }
    assert len(rows) == 2


def test_daily_summary_group_source_documents_exist(fixture: dict[str, Any]) -> None:
    sources = _source_map(fixture)
    for group in fixture["daily_summary_groups"]:
        if "source_document_ids" in group:
            assert set(group["source_document_ids"]) <= sources.keys()
        for establishment_group in group.get("establishment_groups", []):
            ids = establishment_group["source_document_ids"]
            assert set(ids) <= sources.keys()
            assert all(
                sources[source_id]["seller_establishment_id"]
                == establishment_group["establishment_id"]
                for source_id in ids
            )


def test_exact_duplicate_sources_are_retained_but_not_double_counted(
    fixture: dict[str, Any],
) -> None:
    group = fixture["duplicate_candidate_groups"][0]
    sources = _source_map(fixture)
    first, second = (
        sources[source_id] for source_id in group["source_document_ids"]
    )
    assert first["content_sha256"] == second["content_sha256"]
    assert first["document_number"] == second["document_number"]
    assert group["expected_state"] == "DUPLICATE_REVIEW"
    assert group["retain_all_source_evidence"] is True
    projected_ids = {
        row.get("source_document_id")
        for row in fixture["register_projections"]
    }
    assert not projected_ids.intersection(group["source_document_ids"])


def test_invalid_and_incomplete_documents_are_review_required(
    fixture: dict[str, Any],
) -> None:
    sources = _source_map(fixture)
    for case in fixture["invalid_incomplete_cases"]:
        source = sources[case["source_document_id"]]
        assert case["expected_state"] == "REVIEW_REQUIRED"
        assert case["expected_issue_codes"]
        assert source["id"] not in {
            row.get("source_document_id")
            for row in fixture["register_projections"]
        }


def test_missing_purchase_receipt_date_is_not_replaced_by_upload_time(
    fixture: dict[str, Any],
) -> None:
    source = _source_map(fixture)["PUR-MISSING-RECEIPT-001"]
    assert source["received_date"] is None
    assert source["upload_received_at"]
    assert source["receipt_sequence"] is None
    assert any(
        case["source_document_id"] == source["id"]
        and case["must_not_infer_from"] == "upload_received_at"
        for case in fixture["invalid_incomplete_cases"]
    )


def test_note_without_original_reference_is_not_projected(
    fixture: dict[str, Any],
) -> None:
    source = _source_map(fixture)["PUR-NOTE-MISSING-ORIGINAL-001"]
    assert source["original_document_id"] is None
    assert source["id"] not in {
        row.get("source_document_id")
        for row in fixture["register_projections"]
    }
