"""Explicitly provisioned PaddleOCR 3.8 local runtime; never resolve remote models."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from io import BytesIO
from pathlib import Path
from typing import Any

from .ocr import PaddleOCRProvider

PADDLEOCR_VERSION = "3.8.0"


def _validated_model_directory(value: str | Path, *, label: str) -> Path:
    if not str(value).strip():
        raise ValueError(f"{label} model directory is required")
    try:
        directory = Path(value).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise ValueError(f"{label} model directory is unavailable") from None
    if not directory.is_dir():
        raise ValueError(f"{label} model directory is unavailable")
    if not (directory / "inference.yml").is_file():
        raise ValueError(f"{label} model directory is incomplete")
    if not (directory / "inference.pdiparams").is_file():
        raise ValueError(f"{label} model directory is incomplete")
    return directory


def _decode_image_rgb(image_bytes: bytes) -> Any:
    """Decode an image to an owned RGB ndarray using the optional Pillow runtime."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("local PaddleOCR image decoding requires Pillow and NumPy") from exc

    with Image.open(BytesIO(image_bytes)) as image:
        image.load()
        return np.asarray(image.convert("RGB")).copy()


def build_local_paddle_ocr_provider(
    detection_model_dir: str | Path,
    recognition_model_dir: str | Path,
    *,
    paddle_ocr_factory: Callable[..., Any] | None = None,
    image_decoder: Callable[[bytes], Any] = _decode_image_rgb,
) -> PaddleOCRProvider:
    """Create a CPU PaddleOCR 3.8 provider using two already-installed model folders.

    Both model directories must contain PaddleX inference.yml and inference.pdiparams.
    Passing both explicit model paths prevents PaddleOCR's default model resolution.
    Optional document preprocessing/orientation modules are disabled so no additional
    model directories can be resolved implicitly. This function performs no downloads.
    """
    detection_dir = _validated_model_directory(detection_model_dir, label="detection")
    recognition_dir = _validated_model_directory(recognition_model_dir, label="recognition")

    factory = paddle_ocr_factory
    if factory is None:
        try:
            from importlib.metadata import PackageNotFoundError, version

            installed_version = version("paddleocr")
            if installed_version != PADDLEOCR_VERSION:
                raise RuntimeError("local PaddleOCR runtime requires version 3.8.0")
            from paddleocr import PaddleOCR
        except PackageNotFoundError:
            raise RuntimeError("local PaddleOCR 3.8.0 runtime is not installed") from None
        except ImportError:
            raise RuntimeError("local PaddleOCR 3.8.0 runtime is not installed") from None
        factory = PaddleOCR

    try:
        engine = factory(
            text_detection_model_dir=str(detection_dir),
            text_recognition_model_dir=str(recognition_dir),
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            device="cpu",
        )
    except Exception:  # noqa: BLE001 - hide paths/runtime internals from callers.
        raise RuntimeError("local PaddleOCR runtime could not be initialized") from None

    return PaddleOCRProvider(engine, image_decoder)



def build_configured_local_invoice_reader(
    environ: Mapping[str, str] | None = None,
) -> Any:
    """Build the reader from explicit local model-directory environment settings.

    With neither setting present, retain native-text-only behavior. A partial
    configuration is rejected rather than silently selecting a different engine.
    """
    from .ocr import PdfiumRasterizer
    from .reader import InvoiceReader

    settings = os.environ if environ is None else environ
    detection_dir = settings.get("TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR", "").strip()
    recognition_dir = settings.get("TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR", "").strip()
    if not detection_dir and not recognition_dir:
        return InvoiceReader()
    if not detection_dir or not recognition_dir:
        raise RuntimeError("local PaddleOCR model configuration is incomplete")
    provider = build_local_paddle_ocr_provider(detection_dir, recognition_dir)
    return InvoiceReader(ocr_provider=provider, pdf_rasterizer=PdfiumRasterizer())
