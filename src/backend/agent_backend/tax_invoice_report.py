"""Build a dependency-free XLSX draft workbook from local invoice scan results."""
from __future__ import annotations

from collections import Counter
from io import BytesIO
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_CONTENT = "http://schemas.openxmlformats.org/package/2006/content-types"


def _xml(tag: str, attrs: dict[str, str] | None = None, text: str | None = None):
    node = Element(tag, attrs or {})
    if text is not None:
        node.text = text
    return node


def _column_name(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _sheet_xml(rows: list[list[str]]) -> bytes:
    root = _xml(f"{{{_NS_MAIN}}}worksheet")
    data = SubElement(root, f"{{{_NS_MAIN}}}sheetData")
    for row_index, values in enumerate(rows, start=1):
        row = SubElement(data, f"{{{_NS_MAIN}}}row", {"r": str(row_index)})
        for column_index, value in enumerate(values, start=1):
            cell = SubElement(row, f"{{{_NS_MAIN}}}c", {
                "r": f"{_column_name(column_index)}{row_index}",
                "t": "inlineStr",
            })
            inline = SubElement(cell, f"{{{_NS_MAIN}}}is")
            SubElement(inline, f"{{{_NS_MAIN}}}t", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"}).text = str(value)
    return tostring(root, encoding="utf-8", xml_declaration=True)


def _digits(value: object) -> str:
    thai = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
    return "".join(char for char in str(value or "").translate(thai) if char.isdigit())


def _field_values(fields: list[dict]) -> dict[str, str]:
    return {
        str(field.get("field_name") or ""): str(
            field.get("normalized_value") or field.get("raw_value") or ""
        ).strip()
        for field in fields
        if isinstance(field, dict)
    }


def _classify_direction(entry: dict, company_tax_id: str | None) -> tuple[str, str]:
    if not company_tax_id or len(_digits(company_tax_id)) != 13:
        return "UNCLASSIFIED", "ยืนยันกิจการก่อน ระบบจึงจะแยกภาษีซื้อ/ขายได้"
    values = _field_values(entry.get("fields") or [])
    seller = _digits(values.get("issuer_tax_id"))
    buyer = _digits(values.get("recipient_tax_id"))
    expected = _digits(company_tax_id)
    seller_match = bool(seller) and seller == expected
    buyer_match = bool(buyer) and buyer == expected
    if seller_match and buyer_match:
        return "UNCLASSIFIED", "เลขผู้เสียภาษีของกิจการปรากฏทั้งผู้ขายและผู้ซื้อ ต้องตรวจสอบเอกสาร"
    if buyer_match:
        return "PURCHASE", "เลขผู้เสียภาษีของกิจการตรงกับผู้ซื้อ (Recipient)"
    if seller_match:
        return "SALES", "เลขผู้เสียภาษีของกิจการตรงกับผู้ขาย (Issuer)"
    if seller and buyer:
        return "UNRELATED", "เลขผู้เสียภาษีผู้ขายและผู้ซื้อไม่ตรงกับกิจการที่ยืนยัน"
    return "UNCLASSIFIED", "ข้อมูลเลขผู้เสียภาษีผู้ขาย/ผู้ซื้อไม่ครบ จึงยังระบุทิศทางไม่ได้"


def build_invoice_report_xlsx(
    entries: list[dict], *, company_identity: dict | None = None
) -> bytes:
    """Return a draft XLSX classified against the owner's confirmed taxpayer ID."""
    source = [[
        "Source file", "SHA-256", "Document state", "Document kind",
        "Extraction path", "Review status", "Issue codes", "Field",
        "Raw value", "Normalized value", "Confidence", "Page", "Tax direction",
    ]]
    exceptions = [[
        "Source file", "SHA-256", "State", "Document kind", "Issue codes",
        "Error code", "Field", "Raw value", "Normalized value", "Confidence", "Page",
    ]]
    unclassified = [[
        "Source file", "SHA-256", "Field", "Raw value", "Normalized value",
        "Review status", "Reason",
    ]]
    states = Counter()
    purchase_register = [
        ["Sequence", "Source file", "SHA-256", "Supplier tax ID", "Supplier name",
         "Supplier branch", "Invoice number", "Issue date", "Receipt date",
         "Taxable base", "Input VAT", "Total", "Review status", "Source page"],
    ]
    sales_register = [
        ["Sequence", "Source file", "SHA-256", "Customer tax ID", "Customer name",
         "Customer branch", "Invoice number", "Issue date", "Taxable base",
         "Output VAT", "Total", "Review status", "Source page"],
    ]
    company_tax_id = str(company_identity.get("tax_id") or "") if company_identity else None
    for entry in entries:
        state = str(entry.get("state") or "unknown")
        states[state] += 1
        fields = entry.get("fields") or []
        review = str(entry.get("review_status") or (
            "AUTO_CHECKED" if state == "auto_checked"
            else "SAMPLE_PENDING" if state == "sample_pending"
            else "NEEDS_REVIEW" if state == "needs_review"
            else "PENDING_HUMAN_REVIEW" if state == "ready"
            else "UNVERIFIED"
        ))
        direction, direction_reason = _classify_direction(entry, company_tax_id)
        values = _field_values(fields)
        common = [
            str(entry.get("filename") or ""), str(entry.get("content_sha256") or ""),
            state, str(entry.get("document_kind") or ""),
            str(entry.get("extraction_path") or ""), review,
            ";".join(entry.get("issues") or []),
        ]
        if direction == "PURCHASE":
            purchase_register.append([
                str(len(purchase_register) - 1), common[0], common[1],
                values.get("issuer_tax_id", ""), values.get("issuer_name", ""),
                values.get("issuer_branch", ""), values.get("document_number", ""),
                values.get("issue_date", ""), values.get("receipt_date", ""),
                values.get("taxable_base", values.get("taxable_base", values.get("taxable_amount", values.get("subtotal", "")))),
                values.get("vat_amount", ""), values.get("total_amount", ""),
                review, "",
            ])
        elif direction == "SALES":
            sales_register.append([
                str(len(sales_register) - 1), common[0], common[1],
                values.get("recipient_tax_id", ""), values.get("recipient_name", ""),
                values.get("recipient_branch", ""), values.get("document_number", ""),
                values.get("issue_date", ""),
                values.get("taxable_base", values.get("taxable_base", values.get("taxable_amount", values.get("subtotal", "")))),
                values.get("vat_amount", ""), values.get("total_amount", ""),
                review, "",
            ])
        if not fields:
            source.append(common + ["", "", "", "", "", direction])
        for field in fields:
            source.append(common + [
                str(field.get("field_name") or ""), str(field.get("raw_value") or ""),
                str(field.get("normalized_value") or ""), str(field.get("confidence", "")),
                str(field.get("page_number", "")), direction,
            ])
        if direction in {"UNCLASSIFIED", "UNRELATED"}:
            for field in fields or [None]:
                unclassified.append([
                    common[0], common[1], str((field or {}).get("field_name") or ""),
                    str((field or {}).get("raw_value") or ""),
                    str((field or {}).get("normalized_value") or ""),
                    review, direction_reason,
                ])
        if state in {"needs_review", "sample_pending", "deferred", "rejected", "failed", "unsupported", "duplicate", "unknown"} or entry.get("issues"):
            for field in fields or [None]:
                exceptions.append(common[:4] + [
                    ";".join(entry.get("issues") or []), str(entry.get("error_code") or ""),
                    str((field or {}).get("field_name") or ""),
                    str((field or {}).get("raw_value") or ""),
                    str((field or {}).get("normalized_value") or ""),
                    str((field or {}).get("confidence", "")),
                    str((field or {}).get("page_number", "")),
                ])

    if len(purchase_register) == 1:
        purchase_register.append(["", "", "", "", "", "", "", "", "", "", "", "", "No classified purchase records", ""])
    if len(sales_register) == 1:
        sales_register.append(["", "", "", "", "", "", "", "", "", "", "", "No classified sales records", ""])

    summary = [
        ["Tax invoice scan report", "DRAFT — NOT A TAX-FILED OR APPROVED RETURN"],
        ["Documents scanned", str(len(entries))],
        ["Exceptions requiring review", str(states.get("needs_review", 0))],
        ["Sample pending human review", str(states.get("sample_pending", 0))],
        ["Auto-checked (not human verified)", str(states.get("auto_checked", 0))],
        ["Human verified", str(states.get("human_verified", 0))],
        ["Failed / unsupported", str(states.get("failed", 0) + states.get("unsupported", 0))],
        ["Other states", str(sum(v for k, v in states.items() if k not in {"ready", "needs_review", "sample_pending", "auto_checked", "human_verified", "failed", "unsupported"}))],
        ["Confirmed business tax ID", _digits(company_tax_id) if company_tax_id else "Not confirmed"],
        ["Purchase register", str(len(purchase_register) - 1) + " documents classified by buyer taxpayer ID"],
        ["Sales register", str(len(sales_register) - 1) + " documents classified by seller taxpayer ID"],
        ["PP30", "Draft totals not calculated from unreviewed OCR values"],
        ["Control", "AUTO_CHECKED is not human verification or tax approval. Only explicit human verification may be treated as reviewed."],
    ]
    sheets = [
        ("Summary", summary),
        ("Purchase Register", purchase_register),
        ("Sales Register", sales_register),
        ("Exceptions", exceptions),
        ("Unclassified", unclassified),
        ("Source Data", source),
    ]

    workbook = _xml(f"{{{_NS_MAIN}}}workbook")
    sheets_node = SubElement(workbook, f"{{{_NS_MAIN}}}sheets")
    for index, (name, _) in enumerate(sheets, start=1):
        SubElement(sheets_node, f"{{{_NS_MAIN}}}sheet", {
            "name": name, "sheetId": str(index), f"{{{_NS_REL}}}id": f"rId{index}",
        })
    rels = _xml(f"{{{_NS_PKG_REL}}}Relationships")
    for index in range(1, len(sheets) + 1):
        SubElement(rels, f"{{{_NS_PKG_REL}}}Relationship", {
            "Id": f"rId{index}",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
            "Target": f"worksheets/sheet{index}.xml",
        })
    content_types = _xml(f"{{{_NS_CONTENT}}}Types")
    SubElement(content_types, f"{{{_NS_CONTENT}}}Default", {
        "Extension": "rels", "ContentType": "application/vnd.openxmlformats-package.relationships+xml",
    })
    SubElement(content_types, f"{{{_NS_CONTENT}}}Default", {
        "Extension": "xml", "ContentType": "application/xml",
    })
    SubElement(content_types, f"{{{_NS_CONTENT}}}Override", {
        "PartName": "/xl/workbook.xml",
        "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    })
    for index in range(1, len(sheets) + 1):
        SubElement(content_types, f"{{{_NS_CONTENT}}}Override", {
            "PartName": f"/xl/worksheets/sheet{index}.xml",
            "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
        })
    root_rels = _xml(f"{{{_NS_PKG_REL}}}Relationships")
    SubElement(root_rels, f"{{{_NS_PKG_REL}}}Relationship", {
        "Id": "rId1",
        "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        "Target": "xl/workbook.xml",
    })
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", tostring(content_types, encoding="utf-8", xml_declaration=True))
        archive.writestr("_rels/.rels", tostring(root_rels, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/workbook.xml", tostring(workbook, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/_rels/workbook.xml.rels", tostring(rels, encoding="utf-8", xml_declaration=True))
        for index, (_, rows) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _sheet_xml(rows))
    return output.getvalue()
