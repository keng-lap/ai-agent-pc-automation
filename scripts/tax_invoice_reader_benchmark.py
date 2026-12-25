"""Synthetic-only OCR benchmark for Thai VAT invoices.

Creates all fixture images locally, evaluates PaddleOCR and Tesseract, and writes
aggregate metrics only. No real documents or OCR text are uploaded as artifacts.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import io
import json
import shutil
import statistics
import subprocess
import tempfile
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from agent_backend.tax_invoice_reader.models import OCRLine, SourceLocation
from agent_backend.tax_invoice_reader.ocr import PaddleOCRProvider
from agent_backend.tax_invoice_reader.reader import InvoiceReader, READER_VERSION


TAX_ID = "0105551234567"
DOC_TITLES = {
    "full_tax_invoice": "ใบกำกับภาษี",
    "simplified_tax_invoice": "ใบกำกับภาษีอย่างย่อ",
    "debit_note": "ใบเพิ่มหนี้",
    "credit_note": "ใบลดหนี้",
}
EXPECTED_FIELDS = (
    "document_number",
    "issue_date",
    "issuer_tax_id",
    "issuer_name",
    "issuer_branch",
    "recipient_tax_id",
    "recipient_name",
    "taxable_base",
    "vat_amount",
    "total_amount",
)


@dataclass(frozen=True)
class Fixture:
    name: str
    image_bytes: bytes
    expected: dict[str, str]
    expected_kind: str
    expected_text: str


class CachedOCRProvider:
    """Avoid a second model pass when computing aggregate text metrics."""

    def __init__(self, provider) -> None:
        self.provider = provider
        self.cache = {}

    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]:
        key = (hashlib.sha256(image_bytes).hexdigest(), page_number)
        if key not in self.cache:
            self.cache[key] = self.provider.recognize(image_bytes, page_number=page_number)
        return self.cache[key]


class TesseractProvider:
    """Fixed-argument local Tesseract CLI adapter for this benchmark only."""

    def __init__(self, executable: str) -> None:
        self.executable = executable

    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]:
        with tempfile.TemporaryDirectory(prefix="tax-ocr-") as temp_dir:
            image_path = Path(temp_dir) / "synthetic.png"
            image_path.write_bytes(image_bytes)
            completed = subprocess.run(
                [
                    self.executable,
                    str(image_path),
                    "stdout",
                    "-l",
                    "tha+eng",
                    "--psm",
                    "6",
                    "tsv",
                ],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
        rows = csv.DictReader(io.StringIO(completed.stdout), delimiter="\t")
        grouped = {}
        for row in rows:
            word = (row.get("text") or "").strip()
            try:
                confidence = float(row.get("conf", "-1")) / 100
                x, y = int(row["left"]), int(row["top"])
                width, height = int(row["width"]), int(row["height"])
                key = (
                    int(row["page_num"]),
                    int(row["block_num"]),
                    int(row["par_num"]),
                    int(row["line_num"]),
                )
            except (TypeError, ValueError, KeyError):
                continue
            if not word or confidence < 0:
                continue
            group = grouped.setdefault(
                key,
                {"words": [], "scores": [], "left": x, "top": y,
                 "right": x + width, "bottom": y + height},
            )
            group["words"].append((x, word))
            group["scores"].append(confidence)
            group["left"] = min(group["left"], x)
            group["top"] = min(group["top"], y)
            group["right"] = max(group["right"], x + width)
            group["bottom"] = max(group["bottom"], y + height)
        lines = []
        for key in sorted(grouped):
            group = grouped[key]
            x, y = group["left"], group["top"]
            right, bottom = group["right"], group["bottom"]
            text = "".join(word for _, word in sorted(group["words"]))
            lines.append(
                OCRLine(
                    text,
                    statistics.mean(group["scores"]),
                    SourceLocation(
                        page_number,
                        (
                            (float(x), float(y)),
                            (float(right), float(y)),
                            (float(right), float(bottom)),
                            (float(x), float(bottom)),
                        ),
                    ),
                )
            )
        return tuple(lines)


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.RAQM)
    except (OSError, ValueError):
        return ImageFont.truetype(path, size)


def _draw_mixed_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    thai_font: ImageFont.FreeTypeFont,
    latin_font: ImageFont.FreeTypeFont,
) -> None:
    """Draw Thai and ASCII runs with fonts that actually contain those glyphs."""
    import re

    x, y = xy
    runs = re.findall(r"[\u0E00-\u0E7F ]+|[^\u0E00-\u0E7F ]+", text)
    for run in runs:
        is_thai = any("\u0E00" <= char <= "\u0E7F" for char in run)
        font = thai_font if is_thai else latin_font
        try:
            if is_thai:
                draw.text((x, y), run, fill="black", font=font, language="th")
                width = draw.textlength(run, font=font, language="th")
            else:
                draw.text((x, y), run, fill="black", font=font)
                width = draw.textlength(run, font=font)
        except ValueError:
            draw.text((x, y), run, fill="black", font=font)
            width = draw.textlength(run, font=font)
        x += int(width)


def make_fixtures(
    font_path: str,
    latin_font_path: str,
    count_per_kind: int = 10,
) -> tuple[Fixture, ...]:
    fixtures = []
    for kind, title in DOC_TITLES.items():
        for index in range(count_per_kind):
            sequence = len(fixtures) + 1
            base = Decimal(1000 + sequence * 37)
            vat = (base * Decimal("0.07")).quantize(Decimal("0.01"))
            total = base + vat
            day = (sequence % 27) + 1
            month = (sequence % 12) + 1
            document_number = f"INV-2569-{sequence:04d}"
            lines = [
                title,
                f"เลขที่ใบกำกับภาษี: {document_number}",
                f"วันที่: {day:02d}/{month:02d}/2569",
                "ชื่อผู้ประกอบการ: บริษัท ตัวอย่าง ทดสอบ จำกัด",
                f"เลขประจำตัวผู้เสียภาษี: {TAX_ID}",
                "สำนักงานใหญ่",
                "ชื่อผู้ซื้อ: บริษัท ลูกค้าทดสอบ จำกัด",
                f"เลขประจำตัวผู้เสียภาษีผู้ซื้อ: {TAX_ID}",
                f"มูลค่าสินค้าและบริการ: {base:,.2f}",
                "อัตราภาษี: 7%",
                f"ภาษีมูลค่าเพิ่ม: {vat:,.2f}",
                f"จำนวนเงินรวมทั้งสิ้น: {total:,.2f}",
                "สกุลเงิน: THB",
            ]
            if kind in {"debit_note", "credit_note"}:
                lines.append("อ้างอิงใบกำกับภาษีเดิม: INV-2569-0001")
            expected = {
                "document_number": document_number,
                "issue_date": f"2026-{month:02d}-{day:02d}",
                "issuer_tax_id": TAX_ID,
                "issuer_name": "บริษัทตัวอย่างทดสอบจำกัด",
                "issuer_branch": "00000",
                "recipient_tax_id": TAX_ID,
                "recipient_name": "บริษัทลูกค้าทดสอบจำกัด",
                "taxable_base": f"{base:.2f}",
                "vat_amount": f"{vat:.2f}",
                "total_amount": f"{total:.2f}",
            }
            image = Image.new("RGB", (1600, 1900), "white")
            draw = ImageDraw.Draw(image)
            title_size = 48
            body_size = 38 if sequence % 2 else 34
            y = 80
            for line_index, line in enumerate(lines):
                size = title_size if line_index == 0 else body_size
                _draw_mixed_text(
                    draw,
                    (90, y),
                    line,
                    _font(font_path, size),
                    _font(latin_font_path, size),
                )
                y += 120 if line_index == 0 else 105
            if sequence % 5 == 0:
                image = image.resize((1200, 1425), Image.Resampling.LANCZOS)
            if sequence % 7 == 0:
                image = image.filter(ImageFilter.GaussianBlur(radius=0.35))
            angle = (0.8, -0.8, 0.0, 1.2, -1.2)[sequence % 5]
            if angle:
                image = image.rotate(
                    angle,
                    resample=Image.Resampling.BICUBIC,
                    expand=False,
                    fillcolor="white",
                )
            buffer = io.BytesIO()
            image.save(buffer, format="PNG", optimize=True)
            fixtures.append(
                Fixture(
                    name=f"{kind}-{index + 1:02d}.png",
                    image_bytes=buffer.getvalue(),
                    expected=expected,
                    expected_kind=kind,
                    expected_text="\n".join(lines),
                )
            )
    return tuple(fixtures)


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i]
        for j, right_char in enumerate(right, 1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[j] + 1,
                    previous[j - 1] + (left_char != right_char),
                )
            )
        previous = current
    return previous[-1]


def _evaluate_engine(name: str, provider, fixtures: tuple[Fixture, ...]) -> dict:
    reader = InvoiceReader(ocr_provider=provider)
    field_matches = {field: 0 for field in EXPECTED_FIELDS}
    field_total = {field: 0 for field in EXPECTED_FIELDS}
    kind_matches = 0
    complete_matches = 0
    review_count = 0
    character_errors = 0
    character_total = 0
    elapsed = []
    failed = 0
    failed_fixture_ids = []
    by_kind = {
        kind: {
            "fixture_count": sum(item.expected_kind == kind for item in fixtures),
            "document_kind_correct": 0,
            "complete_record_correct": 0,
            "field_exact_match": {
                field: {"correct": 0, "total": sum(item.expected_kind == kind for item in fixtures)}
                for field in EXPECTED_FIELDS
            },
        }
        for kind in DOC_TITLES
    }

    for fixture in fixtures:
        started = time.perf_counter()
        try:
            result = reader.read(
                fixture.image_bytes,
                filename=fixture.name,
                media_type="image/png",
            )
            elapsed.append((time.perf_counter() - started) * 1000)
            kind_ok = result.document_kind.value == fixture.expected_kind
            kind_matches += int(kind_ok)
            kind_metrics = by_kind[fixture.expected_kind]
            kind_metrics["document_kind_correct"] += int(kind_ok)
            review_count += int(result.review_state.value != "ready")
            all_fields_match = kind_ok
            for field_name in EXPECTED_FIELDS:
                actual = result.field(field_name)
                if field_name in fixture.expected:
                    field_total[field_name] += 1
                    matched = bool(actual and actual.normalized_value == fixture.expected[field_name])
                    field_matches[field_name] += int(matched)
                    kind_metrics["field_exact_match"][field_name]["correct"] += int(matched)
                    all_fields_match = all_fields_match and matched
            complete_matches += int(all_fields_match)
            kind_metrics["complete_record_correct"] += int(all_fields_match)
            observed_lines = provider.recognize(fixture.image_bytes, page_number=1)
            observed_text = "\n".join(line.text for line in observed_lines)
            gold = "".join(fixture.expected_text.split())
            observed = "".join(observed_text.split())
            character_errors += _edit_distance(gold, observed)
            character_total += len(gold)
        except Exception as exc:  # noqa: BLE001 - record fixture failure and continue the benchmark.
            failed += 1
            elapsed.append((time.perf_counter() - started) * 1000)
            failed_fixture_ids.append(
                {"fixture_id": fixture.name, "error_type": type(exc).__name__}
            )
            for field_name in EXPECTED_FIELDS:
                if field_name in fixture.expected:
                    field_total[field_name] += 1

    return {
        "engine": name,
        "fixture_count": len(fixtures),
        "document_kind_accuracy": kind_matches / len(fixtures),
        "complete_record_accuracy": complete_matches / len(fixtures),
        "field_exact_match": {
            field: {
                "correct": field_matches[field],
                "total": field_total[field],
                "accuracy": field_matches[field] / field_total[field]
                if field_total[field]
                else 0.0,
            }
            for field in EXPECTED_FIELDS
        },
        "document_kind_breakdown": {
            kind: {
                "fixture_count": metrics["fixture_count"],
                "document_kind_accuracy": (
                    metrics["document_kind_correct"] / metrics["fixture_count"]
                    if metrics["fixture_count"] else 0.0
                ),
                "complete_record_accuracy": (
                    metrics["complete_record_correct"] / metrics["fixture_count"]
                    if metrics["fixture_count"] else 0.0
                ),
                "field_exact_match": {
                    field: {
                        **counts,
                        "accuracy": counts["correct"] / counts["total"]
                        if counts["total"] else 0.0,
                    }
                    for field, counts in metrics["field_exact_match"].items()
                },
            }
            for kind, metrics in by_kind.items()
        },
        "failed_fixture_ids": failed_fixture_ids,
        "character_error_rate": character_errors / character_total if character_total else 1.0,
        "human_review_rate": review_count / len(fixtures),
        "mean_latency_ms": statistics.mean(elapsed) if elapsed else 0.0,
        "p95_latency_ms": (
            sorted(elapsed)[min(len(elapsed) - 1, int(len(elapsed) * 0.95))]
            if elapsed
            else 0.0
        ),
        "failed_fixtures": failed,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--font",
        default="/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf",
    )
    parser.add_argument(
        "--latin-font",
        default="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    args = parser.parse_args()
    if not Path(args.font).is_file():
        raise SystemExit(f"Thai font not found: {args.font}")
    if not Path(args.latin_font).is_file():
        raise SystemExit(f"Latin font not found: {args.latin_font}")
    tesseract = shutil.which("tesseract")
    if not tesseract:
        raise SystemExit("Tesseract executable not found")

    fixtures = make_fixtures(args.font, args.latin_font)
    tesseract_version = subprocess.run(
        [tesseract, "--version"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    ).stdout.splitlines()[0]
    tesseract_result = _evaluate_engine(
        tesseract_version,
        CachedOCRProvider(TesseractProvider(tesseract)),
        fixtures,
    )

    from paddleocr import PaddleOCR

    paddle_engine = PaddleOCR(
        lang="th",
        ocr_version="PP-OCRv5",
        device="cpu",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        cpu_threads=2,
    )

    def decode_image(raw: bytes):
        with Image.open(io.BytesIO(raw)) as image:
            return np.asarray(image.convert("RGB"))

    paddle_provider = PaddleOCRProvider(paddle_engine, decode_image)
    paddle_result = _evaluate_engine(
        f"PaddleOCR {importlib.metadata.version('paddleocr')} PP-OCRv5-th",
        CachedOCRProvider(paddle_provider),
        fixtures,
    )
    report = {
        "benchmark": "synthetic-thai-vat-invoice-ocr",
        "reader_version": READER_VERSION,
        "nfc_normalized_thai_labels": True,
        "nfc_normalized_document_kind_aliases": True,
        "thai_sara_am_ocr_normalization": True,
        "thai_unicode_composition": "U+0E4D+U+0E32 -> U+0E33",
        "document_number_label_uses_full_suffix": True,
        "ocr_requires_human_review": True,
        "fixture_count": len(fixtures),
        "fixtures_per_document_kind": len(fixtures) // len(DOC_TITLES),
        "data_policy": "synthetic-only; no real taxpayer documents",
        "fixture_fonts": {
            "thai": Path(args.font).name,
            "latin": Path(args.latin_font).name,
        },
        "paddle_model": "PP-OCRv5-th",
        "tesseract_languages": "tha+eng",
        "results": [tesseract_result, paddle_result],
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
