from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest

from agent_backend.tax_invoice_reader.paddle_runtime import build_local_paddle_ocr_provider


def _model_dir(root: Path, name: str) -> Path:
    directory = root / name
    directory.mkdir()
    (directory / "inference.yml").write_text("Global:\n  model_name: synthetic\n", encoding="utf-8")
    (directory / "inference.pdiparams").write_bytes(b"synthetic-model-weights")
    return directory


def test_local_paddle_factory_uses_only_explicit_models_and_cpu(tmp_path: Path) -> None:
    detection = _model_dir(tmp_path, "thai-det")
    recognition = _model_dir(tmp_path, "thai-rec")
    captured = {}

    class Engine:
        def predict(self, image):
            return []

    def factory(**kwargs):
        captured.update(kwargs)
        return Engine()

    provider = build_local_paddle_ocr_provider(
        detection,
        recognition,
        paddle_ocr_factory=factory,
        image_decoder=lambda content: ("decoded", content),
    )

    assert provider is not None
    assert captured == {
        "text_detection_model_dir": str(detection.resolve()),
        "text_recognition_model_dir": str(recognition.resolve()),
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": False,
        "device": "cpu",
    }


@pytest.mark.parametrize("missing", ["detection", "recognition"])
def test_local_paddle_factory_fails_closed_when_either_model_is_missing(
    tmp_path: Path, missing: str
) -> None:
    detection = _model_dir(tmp_path, "thai-det")
    recognition = _model_dir(tmp_path, "thai-rec")
    if missing == "detection":
        detection = tmp_path / "missing-det"
    else:
        recognition = tmp_path / "missing-rec"
    called = False

    def factory(**kwargs):
        nonlocal called
        called = True
        return object()

    with pytest.raises(ValueError, match="model directory"):
        build_local_paddle_ocr_provider(
            detection, recognition, paddle_ocr_factory=factory
        )
    assert called is False


def test_local_paddle_factory_rejects_incomplete_model_artifacts(tmp_path: Path) -> None:
    detection = _model_dir(tmp_path, "thai-det")
    recognition = tmp_path / "thai-rec"
    recognition.mkdir()
    (recognition / "inference.yml").write_text("Global: {}", encoding="utf-8")

    with pytest.raises(ValueError, match="incomplete"):
        build_local_paddle_ocr_provider(
            detection, recognition, paddle_ocr_factory=lambda **kwargs: object()
        )


def test_local_paddle_factory_does_not_leak_constructor_error_or_paths(tmp_path: Path) -> None:
    detection = _model_dir(tmp_path, "private-det")
    recognition = _model_dir(tmp_path, "private-rec")

    def broken_factory(**kwargs):
        raise OSError(f"private path: {detection}")

    with pytest.raises(RuntimeError, match="could not be initialized") as error:
        build_local_paddle_ocr_provider(
            detection, recognition, paddle_ocr_factory=broken_factory
        )
    assert str(detection) not in str(error.value)


def test_local_paddle_provider_decodes_and_preserves_review_policy(
    tmp_path: Path,
) -> None:
    from agent_backend.tax_invoice_reader.models import ReviewState
    from agent_backend.tax_invoice_reader.reader import InvoiceReader

    detection = _model_dir(tmp_path, "thai-det")
    recognition = _model_dir(tmp_path, "thai-rec")

    class Result:
        json: ClassVar[dict] = {
            "res": {
                "rec_texts": ["ใบกำกับภาษี", "เลขที่ใบกำกับภาษี: INV-SYN-001"],
                "rec_scores": [0.99, 0.99],
                "rec_polys": [
                    [[1, 2], [20, 2], [20, 8], [1, 8]],
                    [[1, 10], [40, 10], [40, 18], [1, 18]],
                ],
            }
        }

    class Engine:
        def predict(self, image):
            assert image == b"decoded-synthetic-image"
            return [Result()]

    provider = build_local_paddle_ocr_provider(
        detection,
        recognition,
        paddle_ocr_factory=lambda **kwargs: Engine(),
        image_decoder=lambda content: b"decoded-synthetic-image",
    )
    result = InvoiceReader(ocr_provider=provider).read(
        b"synthetic-image-bytes",
        filename="synthetic-invoice.png",
        media_type="image/png",
    )

    assert result.review_state == ReviewState.NEEDS_REVIEW
    assert "ocr_requires_human_review" in result.issues
    assert result.document_kind.value == "full_tax_invoice"
    assert result.field("document_number").raw_value == "INV-SYN-001"
    assert result.field("document_number").confidence == pytest.approx(0.99)
    assert result.field("document_number").location.page_number == 1
    assert result.field("document_number").location.polygon == (
        (1.0, 10.0), (40.0, 10.0), (40.0, 18.0), (1.0, 18.0)
    )



def test_configured_reader_uses_native_text_when_no_model_paths_are_set() -> None:
    from agent_backend.tax_invoice_reader.paddle_runtime import (
        build_configured_local_invoice_reader,
    )
    from agent_backend.tax_invoice_reader.reader import InvoiceReader

    reader = build_configured_local_invoice_reader({})
    assert isinstance(reader, InvoiceReader)
    assert reader._ocr is None


def test_configured_reader_rejects_partial_model_configuration() -> None:
    from agent_backend.tax_invoice_reader.paddle_runtime import (
        build_configured_local_invoice_reader,
    )

    with pytest.raises(RuntimeError, match="configuration is incomplete"):
        build_configured_local_invoice_reader(
            {"TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR": "only-one-model"}
        )


def test_configured_reader_wires_local_provider_and_pdf_rasterizer(
    tmp_path: Path, monkeypatch
) -> None:
    from agent_backend.tax_invoice_reader import paddle_runtime
    from agent_backend.tax_invoice_reader.ocr import PdfiumRasterizer
    from agent_backend.tax_invoice_reader.paddle_runtime import (
        build_configured_local_invoice_reader,
    )

    detection = _model_dir(tmp_path, "thai-det")
    recognition = _model_dir(tmp_path, "thai-rec")
    sentinel_provider = object()
    monkeypatch.setattr(
        paddle_runtime,
        "build_local_paddle_ocr_provider",
        lambda det, rec: sentinel_provider,
    )
    reader = build_configured_local_invoice_reader(
        {
            "TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR": str(detection),
            "TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR": str(recognition),
        }
    )
    assert reader._ocr is sentinel_provider
    assert isinstance(reader._pdf_rasterizer, PdfiumRasterizer)
