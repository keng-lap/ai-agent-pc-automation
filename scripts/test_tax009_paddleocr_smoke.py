"""Target-machine smoke probe for the explicitly configured local PaddleOCR reader."""
from __future__ import annotations
import argparse
import json
import os
import sys
from pathlib import Path

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", required=True, type=Path)
    args = parser.parse_args()
    path = args.file.resolve(strict=True)
    media_types = {
        ".pdf": "application/pdf", ".png": "image/png",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".tif": "image/tiff", ".tiff": "image/tiff", ".webp": "image/webp",
    }
    media_type = media_types.get(path.suffix.lower())
    if media_type is None:
        print("Unsupported file type.", file=sys.stderr)
        return 2
    if not os.environ.get("TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR", "").strip() or not os.environ.get("TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR", "").strip():
        print("Both explicit local model paths are required.", file=sys.stderr)
        return 2
    from agent_backend.tax_invoice_reader.models import ExtractionPath, ReviewState
    from agent_backend.tax_invoice_reader.paddle_runtime import build_configured_local_invoice_reader
    try:
        reader = build_configured_local_invoice_reader()
        result = reader.read(
            path.read_bytes(), filename=path.name, media_type=media_type,
            source_file_id="tax009-offline-smoke",
        )
    except Exception as exc:  # noqa: BLE001 - do not emit document text or runtime internals.
        print(f"Offline OCR probe failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    if result.extraction_path not in {ExtractionPath.OCR, ExtractionPath.MIXED}:
        print("Probe did not exercise OCR; use a scanned/image-based synthetic invoice.")
        return 1
    if result.review_state != ReviewState.NEEDS_REVIEW:
        print("OCR result did not remain in NEEDS_REVIEW.")
        return 1
    print(json.dumps({
        "status": "PASS", "document_kind": result.document_kind.value,
        "extraction_path": result.extraction_path.value, "page_count": result.page_count,
        "field_count": len(result.fields), "review_state": result.review_state.value,
        "ocr_requires_human_review": "ocr_requires_human_review" in result.issues,
    }, ensure_ascii=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
