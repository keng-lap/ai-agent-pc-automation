"""Local OCR adapter contracts; no network client or automatic model download."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from io import BytesIO
from typing import Any, Protocol

from .models import OCRLine, SourceLocation


class OCRProvider(Protocol):
    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]: ...


class PaddleOCRProvider:
    """Wrap an already-initialized local PaddleOCR 3.x predictor.

    The caller must provide locally provisioned models and an image decoder.
    This adapter never downloads models or transmits document content.
    """

    def __init__(self, engine: Any, image_decoder: Callable[[bytes], Any]) -> None:
        if not callable(getattr(engine, "predict", None)):
            raise TypeError("PaddleOCR engine must expose predict()")
        self._engine = engine
        self._image_decoder = image_decoder

    @staticmethod
    def _result_mapping(prediction: Any) -> Mapping[str, Any]:
        if isinstance(prediction, Mapping):
            payload = prediction
        else:
            payload = getattr(prediction, "json", {})
            if callable(payload):
                payload = payload()
            if not isinstance(payload, Mapping):
                keys = ("rec_texts", "rec_scores", "rec_polys", "dt_polys")
                try:
                    payload = {key: prediction[key] for key in keys}
                except (KeyError, TypeError, AttributeError):
                    return {}
        nested = payload.get("res")
        return nested if isinstance(nested, Mapping) else payload

    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]:
        if not image_bytes:
            raise ValueError("image bytes are required")
        predictions = self._engine.predict(self._image_decoder(image_bytes))
        output: list[OCRLine] = []
        for prediction in predictions:
            payload = self._result_mapping(prediction)
            texts = payload.get("rec_texts", ())
            scores = payload.get("rec_scores", ())
            polygons = payload.get("rec_polys", payload.get("dt_polys", ()))
            for index, text in enumerate(texts):
                score = float(scores[index]) if index < len(scores) else 0.0
                polygon = None
                if index < len(polygons):
                    polygon = tuple((float(point[0]), float(point[1])) for point in polygons[index])
                output.append(
                    OCRLine(
                        str(text),
                        max(0.0, min(1.0, score)),
                        SourceLocation(page_number, polygon),
                    )
                )
        return tuple(output)


class TesseractOCRProvider:
    """Run an explicitly provisioned local Tesseract binary without network access.

    The caller is responsible for installing Tesseract and its tha+eng traineddata.
    The adapter uses a fixed argument list, a private temporary directory and a
    bounded timeout; it never invokes a shell or downloads language models.
    """

    def __init__(self, executable: str, *, timeout_seconds: float = 45.0) -> None:
        if not executable or not executable.strip():
            raise ValueError("Tesseract executable path is required")
        if timeout_seconds <= 0 or timeout_seconds > 300:
            raise ValueError("Tesseract timeout must be between 0 and 300 seconds")
        self._executable = executable
        self._timeout_seconds = timeout_seconds

    def recognize(self, image_bytes: bytes, *, page_number: int) -> tuple[OCRLine, ...]:
        import csv
        import io
        import statistics
        import subprocess
        import tempfile
        from pathlib import Path

        if not image_bytes:
            raise ValueError("image bytes are required")
        with tempfile.TemporaryDirectory(prefix="tax-invoice-ocr-") as temp_dir:
            image_path = Path(temp_dir) / "source.png"
            image_path.write_bytes(image_bytes)
            try:
                completed = subprocess.run(
                    [
                        self._executable,
                        str(image_path),
                        "stdout",
                        "-l",
                        "tha+eng",
                        "--psm",
                        "6",
                        "tsv",
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self._timeout_seconds,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("local Tesseract OCR timed out") from exc
            except OSError as exc:
                raise RuntimeError("local Tesseract executable could not be started") from exc
            if completed.returncode != 0:
                raise RuntimeError("local Tesseract OCR failed")

        grouped: dict[tuple[int, int, int, int], dict[str, Any]] = {}
        rows = csv.DictReader(io.StringIO(completed.stdout), delimiter="\\t")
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
                {
                    "words": [],
                    "scores": [],
                    "left": x,
                    "top": y,
                    "right": x + width,
                    "bottom": y + height,
                },
            )
            group["words"].append((x, word))
            group["scores"].append(max(0.0, min(1.0, confidence)))
            group["left"] = min(group["left"], x)
            group["top"] = min(group["top"], y)
            group["right"] = max(group["right"], x + width)
            group["bottom"] = max(group["bottom"], y + height)

        output: list[OCRLine] = []
        for key in sorted(grouped):
            group = grouped[key]
            left, top = group["left"], group["top"]
            right, bottom = group["right"], group["bottom"]
            output.append(
                OCRLine(
                    "".join(word for _, word in sorted(group["words"])),
                    statistics.mean(group["scores"]),
                    SourceLocation(
                        page_number,
                        (
                            (float(left), float(top)),
                            (float(right), float(top)),
                            (float(right), float(bottom)),
                            (float(left), float(bottom)),
                        ),
                    ),
                )
            )
        return tuple(output)


class PdfRasterizer(Protocol):
    def render_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[bytes, ...]: ...


class PdfiumRasterizer:
    """Optional local PDFium renderer. Install pypdfium2 explicitly."""

    def render_pages(self, pdf_bytes: bytes, *, max_pages: int) -> tuple[bytes, ...]:
        try:
            import pypdfium2 as pdfium
        except ImportError as exc:
            raise RuntimeError("scanned PDF support requires optional pypdfium2") from exc
        document = pdfium.PdfDocument(pdf_bytes)
        try:
            if len(document) > max_pages:
                raise ValueError("PDF page limit exceeded")
            pages = []
            for index in range(len(document)):
                image = document[index].render(scale=2.0).to_pil()
                output = BytesIO()
                image.save(output, format="PNG")
                pages.append(output.getvalue())
            return tuple(pages)
        finally:
            document.close()
