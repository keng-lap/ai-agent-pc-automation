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
    assert "sample.pdf" in exceptions
    assert "automatic.pdf" not in exceptions
    assert "Auto-checked (not human verified)" in summary
    assert "not human verification or tax approval" in summary



def test_report_classifies_purchase_and_sales_from_confirmed_company_tax_id():
    workbook = build_invoice_report_xlsx([
        {
            "filename": "purchase.pdf",
            "state": "ready",
            "content_sha256": "e" * 64,
            "document_kind": "full_tax_invoice",
            "issues": [],
            "fields": [
                {"field_name": "issuer_name", "raw_value": "Vendor Co."},
                {"field_name": "issuer_tax_id", "raw_value": "0105551234583"},
                {"field_name": "recipient_name", "raw_value": "My Company"},
                {"field_name": "recipient_tax_id", "raw_value": "0105551234567"},
                {"field_name": "document_number", "raw_value": "PUR-001"},
                {"field_name": "total_amount", "raw_value": "1070.00"},
            ],
        },
        {
            "filename": "sales.pdf",
            "state": "ready",
            "content_sha256": "f" * 64,
            "document_kind": "full_tax_invoice",
            "issues": [],
            "fields": [
                {"field_name": "issuer_name", "raw_value": "My Company"},
                {"field_name": "issuer_tax_id", "raw_value": "0105551234567"},
                {"field_name": "recipient_name", "raw_value": "Customer Co."},
                {"field_name": "recipient_tax_id", "raw_value": "0105551234583"},
                {"field_name": "document_number", "raw_value": "SAL-001"},
                {"field_name": "total_amount", "raw_value": "2140.00"},
            ],
        },
        {
            "filename": "unrelated.pdf",
            "state": "ready",
            "content_sha256": "1" * 64,
            "document_kind": "full_tax_invoice",
            "issues": [],
            "fields": [
                {"field_name": "issuer_tax_id", "raw_value": "0105551234583"},
                {"field_name": "recipient_tax_id", "raw_value": "0105551234591"},
            ],
        },
    ], company_identity={"company_name": "My Company", "tax_id": "0105551234567", "branch_code": "00000"})

    with ZipFile(BytesIO(workbook)) as archive:
        purchase = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
        sales = archive.read("xl/worksheets/sheet3.xml").decode("utf-8")
        source = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
        unclassified = archive.read("xl/worksheets/sheet5.xml").decode("utf-8")
        summary = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")

    assert "purchase.pdf" in purchase
    assert "sales.pdf" not in purchase
    assert "sales.pdf" in sales
    assert "purchase.pdf" not in sales
    assert "PURCHASE" in source
    assert "SALES" in source
    assert "UNRELATED" in source
    assert "Tax purchase/sales direction has not been verified" not in unclassified
    assert "1 documents classified by buyer taxpayer ID" in summary
    assert "1 documents classified by seller taxpayer ID" in summary


def test_report_keeps_direction_unclassified_when_one_party_tax_id_is_missing():
    workbook = build_invoice_report_xlsx([{
        "filename": "incomplete.pdf",
        "state": "ready",
        "issues": [],
        "fields": [{"field_name": "issuer_tax_id", "raw_value": "0105551234583"}],
    }], company_identity={"company_name": "My Company", "tax_id": "0105551234567"})

    with ZipFile(BytesIO(workbook)) as archive:
        source = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
        unclassified = archive.read("xl/worksheets/sheet5.xml").decode("utf-8")

    assert "UNCLASSIFIED" in source
    assert "ข้อมูลเลขผู้เสียภาษีผู้ขาย/ผู้ซื้อไม่ครบ" in unclassified


def test_confirmed_company_seller_tax_id_is_classified_as_sales():
    workbook = build_invoice_report_xlsx([{
        "filename": "INV-P2027-0002.pdf",
        "state": "needs_review",
        "content_sha256": "9" * 64,
        "document_kind": "full_tax_invoice",
        "issues": [],
        "fields": [
            {"field_name": "issuer_tax_id", "raw_value": "0105559999996", "normalized_value": "0105559999996"},
            {"field_name": "recipient_tax_id", "raw_value": "0105560000042", "normalized_value": "0105560000042"},
            {"field_name": "issuer_name", "raw_value": "บริษัท ตัวอย่างเทคโนโลยี จำกัด (สำนักงานใหญ่)"},
            {"field_name": "recipient_name", "raw_value": "บริษัท ดีเอ็นเตอร์ไพรส์ จำกัด"},
        ],
    }], company_identity={"company_name": "บริษัท ตัวอย่างเทคโนโลยี จำกัด", "tax_id": "0105559999996", "branch_code": "00000"})

    with ZipFile(BytesIO(workbook)) as archive:
        purchase = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
        sales = archive.read("xl/worksheets/sheet3.xml").decode("utf-8")
        source = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")

    assert "INV-P2027-0002.pdf" not in purchase
    assert "INV-P2027-0002.pdf" in sales
    assert "SALES" in source



def test_sales_register_exports_customer_identity_branch_and_taxable_base():
    workbook = build_invoice_report_xlsx([{
        "filename": "sales-complete.pdf",
        "state": "ready",
        "content_sha256": "2" * 64,
        "document_kind": "full_tax_invoice",
        "issues": [],
        "fields": [
            {"field_name": "issuer_tax_id", "raw_value": "0105551234567", "normalized_value": "0105551234567"},
            {"field_name": "recipient_tax_id", "raw_value": "0105551234583", "normalized_value": "0105551234583"},
            {"field_name": "recipient_name", "raw_value": "Customer Co.", "normalized_value": "Customer Co."},
            {"field_name": "recipient_branch", "raw_value": "สำนักงานใหญ่", "normalized_value": "00000"},
            {"field_name": "taxable_base", "raw_value": "1,000.00", "normalized_value": "1000.00"},
            {"field_name": "vat_amount", "raw_value": "70.00", "normalized_value": "70.00"},
            {"field_name": "total_amount", "raw_value": "1,070.00", "normalized_value": "1070.00"},
        ],
    }], company_identity={"company_name": "My Company", "tax_id": "0105551234567", "branch_code": "00000"})

    with ZipFile(BytesIO(workbook)) as archive:
        sales = archive.read("xl/worksheets/sheet3.xml").decode("utf-8")

    assert "0105551234583" in sales
    assert "Customer Co." in sales
    assert "00000" in sales
    assert "1000.00" in sales



def test_purchase_register_exports_supplier_identity_branch_and_taxable_base():
    workbook = build_invoice_report_xlsx([{
        "filename": "purchase-complete.pdf",
        "state": "ready",
        "content_sha256": "3" * 64,
        "document_kind": "full_tax_invoice",
        "issues": [],
        "fields": [
            {"field_name": "issuer_tax_id", "raw_value": "0105551234583", "normalized_value": "0105551234583"},
            {"field_name": "issuer_name", "raw_value": "Supplier Co.", "normalized_value": "Supplier Co."},
            {"field_name": "issuer_branch", "raw_value": "สำนักงานใหญ่", "normalized_value": "00000"},
            {"field_name": "recipient_tax_id", "raw_value": "0105551234567", "normalized_value": "0105551234567"},
            {"field_name": "document_number", "raw_value": "PUR-002", "normalized_value": "PUR-002"},
            {"field_name": "taxable_base", "raw_value": "2,000.00", "normalized_value": "2000.00"},
            {"field_name": "vat_amount", "raw_value": "140.00", "normalized_value": "140.00"},
            {"field_name": "total_amount", "raw_value": "2,140.00", "normalized_value": "2140.00"},
        ],
    }], company_identity={"company_name": "My Company", "tax_id": "0105551234567", "branch_code": "00000"})

    with ZipFile(BytesIO(workbook)) as archive:
        purchase = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")

    assert "purchase-complete.pdf" in purchase
    assert "0105551234583" in purchase
    assert "Supplier Co." in purchase
    assert "00000" in purchase
    assert "PUR-002" in purchase
    assert "2000.00" in purchase



def test_purchase_and_sales_registers_export_multiline_party_fields_and_taxable_base():
    workbook = build_invoice_report_xlsx([
        {
            "filename": "purchase-multiline.pdf",
            "state": "needs_review",
            "content_sha256": "2" * 64,
            "document_kind": "full_tax_invoice",
            "issues": [],
            "fields": [
                {"field_name": "issuer_tax_id", "raw_value": "0105551234583", "normalized_value": "0105551234583"},
                {"field_name": "issuer_name", "raw_value": "บริษัท ผู้ขาย จำกัด", "normalized_value": "บริษัท ผู้ขาย จำกัด"},
                {"field_name": "issuer_branch", "raw_value": "สำนักงานใหญ่", "normalized_value": "00000"},
                {"field_name": "recipient_tax_id", "raw_value": "0105551234567", "normalized_value": "0105551234567"},
                {"field_name": "taxable_base", "raw_value": "1,000.00", "normalized_value": "1000.00"},
                {"field_name": "vat_amount", "raw_value": "70.00", "normalized_value": "70.00"},
            ],
        },
        {
            "filename": "sales-multiline.pdf",
            "state": "needs_review",
            "content_sha256": "3" * 64,
            "document_kind": "full_tax_invoice",
            "issues": [],
            "fields": [
                {"field_name": "issuer_tax_id", "raw_value": "0105551234567", "normalized_value": "0105551234567"},
                {"field_name": "recipient_tax_id", "raw_value": "0105551234583", "normalized_value": "0105551234583"},
                {"field_name": "recipient_name", "raw_value": "บริษัท ลูกค้า จำกัด", "normalized_value": "บริษัท ลูกค้า จำกัด"},
                {"field_name": "recipient_branch", "raw_value": "สำนักงานใหญ่", "normalized_value": "00000"},
                {"field_name": "taxable_base", "raw_value": "2,000.00", "normalized_value": "2000.00"},
                {"field_name": "vat_amount", "raw_value": "140.00", "normalized_value": "140.00"},
            ],
        },
    ], company_identity={"company_name": "My Company", "tax_id": "0105551234567", "branch_code": "00000"})

    with ZipFile(BytesIO(workbook)) as archive:
        purchase = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
        sales = archive.read("xl/worksheets/sheet3.xml").decode("utf-8")

    assert "purchase-multiline.pdf" in purchase
    assert "0105551234583" in purchase
    assert "บริษัท ผู้ขาย จำกัด" in purchase
    assert "00000" in purchase
    assert "1000.00" in purchase
    assert "70.00" in purchase
    assert "sales-multiline.pdf" in sales
    assert "0105551234583" in sales
    assert "บริษัท ลูกค้า จำกัด" in sales
    assert "00000" in sales
    assert "2000.00" in sales
    assert "140.00" in sales
