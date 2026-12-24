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
