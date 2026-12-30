from __future__ import annotations

from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from agent_backend.tax_invoice_report import build_invoice_report_xlsx


def test_report_workbook_contains_registers_exceptions_and_traceable_source_data():
    workbook = build_invoice_report_xlsx([
        {
            "filename": "purchase-invoice.pdf",
            "state": "ready",
            "content_sha256": "a" * 64,
            "document_kind": "full_tax_invoice",
            "extraction_path": "pdf_text",
            "issues": [],
            "fields": [{
                "field_name": "total_amount",
                "raw_value": "1,070.00",
                "normalized_value": "1070.00",
                "confidence": 0.99,
                "page_number": 1,
            }],
        },
        {
            "filename": "uncertain.pdf",
            "state": "needs_review",
            "content_sha256": "b" * 64,
            "document_kind": "full_tax_invoice",
            "extraction_path": "tesseract",
            "issues": ["missing_tax_id"],
            "fields": [],
        },
    ])

    with ZipFile(BytesIO(workbook)) as archive:
        workbook_root = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        names = {
            node.attrib["name"]
            for node in workbook_root.findall(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheets/"
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet"
            )
        }
        assert names == {
            "Summary", "Purchase Register", "Sales Register",
            "Exceptions", "Unclassified", "Source Data",
        }
        purchase_xml = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
        sales_xml = archive.read("xl/worksheets/sheet3.xml").decode("utf-8")
        assert "Supplier tax ID" in purchase_xml
        assert "No classified purchase records" in purchase_xml
        assert "Customer tax ID" in sales_xml
        assert "No classified sales records" in sales_xml
        source_xml = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
        assert "purchase-invoice.pdf" in source_xml
        assert "a" * 64 in source_xml
        assert "PENDING_HUMAN_REVIEW" in source_xml
        assert "UNCLASSIFIED" in source_xml
        exception_xml = archive.read("xl/worksheets/sheet4.xml").decode("utf-8")
        assert "uncertain.pdf" in exception_xml
        summary_xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "PP30" in summary_xml
        assert "not approved" in summary_xml.lower() or "not a tax-filed" in summary_xml.lower()


def test_report_workbook_keeps_formula_like_ocr_values_as_literal_text():
    workbook = build_invoice_report_xlsx([{
        "filename": "invoice.pdf",
        "state": "ready",
        "issues": [],
        "fields": [{
            "field_name": "reference",
            "raw_value": '=HYPERLINK("https://example.invalid")',
            "normalized_value": '=HYPERLINK("https://example.invalid")',
            "confidence": 0.8,
            "page_number": 1,
        }],
    }])

    with ZipFile(BytesIO(workbook)) as archive:
        source = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
    assert 't="inlineStr"' in source
    assert "<f>" not in source
    assert "HYPERLINK" in source


def test_report_labels_sample_and_auto_checked_rows_without_treating_them_as_approved():
    workbook = build_invoice_report_xlsx([
        {
            "filename": "sample.pdf",
            "state": "sample_pending",
            "review_status": "SAMPLE_PENDING",
            "content_sha256": "c" * 64,
            "issues": [],
            "fields": [],
        },
        {
            "filename": "automatic.pdf",
            "state": "auto_checked",
            "review_status": "AUTO_CHECKED",
            "content_sha256": "d" * 64,
            "issues": [],
            "fields": [],
        },
    ])

    with ZipFile(BytesIO(workbook)) as archive:
        source = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
        exceptions = archive.read("xl/worksheets/sheet4.xml").decode("utf-8")
        summary = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")

    assert "SAMPLE_PENDING" in source
    assert "AUTO_CHECKED" in source
    assert "sample.pdf" not in exceptions
    assert "automatic.pdf" not in exceptions
    assert "Auto-checked (not human verified)" in summary
    assert "not human verification or tax approval" in summary
