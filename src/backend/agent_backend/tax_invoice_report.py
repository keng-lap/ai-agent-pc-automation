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


def build_invoice_report_xlsx(entries: list[dict]) -> bytes:
    """Return an XLSX workbook; extracted values remain text and are never formulas."""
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
        common = [
            str(entry.get("filename") or ""), str(entry.get("content_sha256") or ""),
            state, str(entry.get("document_kind") or ""),
            str(entry.get("extraction_path") or ""), review,
            ";".join(entry.get("issues") or []),
        ]
        if not fields:
            source.append(common + ["", "", "", "", "", "UNCLASSIFIED"])
            unclassified.append([
                common[0], common[1], "", "", "", review,
                "No extracted fields or document direction is not established",
            ])
        for field in fields:
            source.append(common + [
                str(field.get("field_name") or ""), str(field.get("raw_value") or ""),
                str(field.get("normalized_value") or ""), str(field.get("confidence", "")),
                str(field.get("page_number", "")), "UNCLASSIFIED",
            ])
            unclassified.append([
                common[0], common[1], str(field.get("field_name") or ""),
                str(field.get("raw_value") or ""), str(field.get("normalized_value") or ""),
                review, "Tax purchase/sales direction has not been verified",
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

    summary = [
        ["Tax invoice scan report", "DRAFT — NOT A TAX-FILED OR APPROVED RETURN"],
        ["Documents scanned", str(len(entries))],
        ["Exceptions requiring review", str(states.get("needs_review", 0))],
        ["Sample pending human review", str(states.get("sample_pending", 0))],
        ["Auto-checked (not human verified)", str(states.get("auto_checked", 0))],
        ["Human verified", str(states.get("human_verified", 0))],
        ["Failed / unsupported", str(states.get("failed", 0) + states.get("unsupported", 0))],
        ["Other states", str(sum(v for k, v in states.items() if k not in {"ready", "needs_review", "sample_pending", "auto_checked", "human_verified", "failed", "unsupported"}))],
        ["Purchase register", "Not classified — taxpayer identity / direction not verified"],
        ["Sales register", "Not classified — taxpayer identity / direction not verified"],
        ["PP30", "Draft totals not calculated from unreviewed OCR values"],
        ["Control", "AUTO_CHECKED is not human verification or tax approval. Only explicit human verification may be treated as reviewed."],
    ]
    purchase_register = [
        ["Sequence", "Source file", "SHA-256", "Supplier tax ID", "Supplier name",
         "Supplier branch", "Invoice number", "Issue date", "Receipt date",
         "Taxable base", "Input VAT", "Total", "Review status", "Source page"],
        ["", "", "", "", "", "", "", "", "", "", "", "", "No classified purchase records", ""],
    ]
    sales_register = [
        ["Sequence", "Source file", "SHA-256", "Customer tax ID", "Customer name",
         "Customer branch", "Invoice number", "Issue date", "Taxable base",
         "Output VAT", "Total", "Review status", "Source page"],
        ["", "", "", "", "", "", "", "", "", "", "", "No classified sales records", ""],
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
