# TAX-009 — Local PaddleOCR Runtime Provisioning

- Status: Implementation increment; synthetic tests only
- Parent: [TAX-009 #358](https://github.com/keng-lap/ai-agent-pc-automation/issues/358)
- Runtime: PaddleOCR 3.8.0 / PaddlePaddle CPU / PP-OCRv5 Thai
- Data boundary: local-only; no cloud OCR, external API, runtime model download, or real taxpayer data

## Runtime contract

The existing `PaddleOCRProvider` adapts an initialized predictor to the shared `OCRProvider` interface. `build_local_paddle_ocr_provider` is the only supported factory for this local runtime increment.

The factory requires two pre-provisioned model directories:
- PP-OCRv5 Thai text detection model
- PP-OCRv5 Thai text recognition model

Each directory must contain `inference.yml` and `inference.pdiparams`. Missing, incomplete, or inaccessible model directories fail before the PaddleOCR constructor is called. The factory passes both explicit local paths and disables document orientation classification, document unwarping, and text-line orientation so optional modules cannot resolve implicit default models. Inference is pinned to CPU.

The folder-scan API initializes this reader once per local backend process. Set both `TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR` and `TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR` in the backend process environment to enable it. If neither is set, the reader remains native-text-only; if only one is set, initialization fails closed. The factory does not download models. It lazily imports PaddleOCR only when called. Image decoding uses Pillow and NumPy from the explicitly provisioned OCR runtime.

## Provisioning boundary

Provision PaddleOCR/PaddlePaddle and the approved Thai model artifacts as a separate, controlled installation step on the target machine. Do not put PaddleOCR/PaddlePaddle into the default backend dependency set: these are large optional native dependencies and must not be installed as a side effect of ordinary app setup.

The benchmark used PaddleOCR 3.8.0 and PaddlePaddle 3.2.0 CPU. A compatible installation command for a supported CPU environment is:

```powershell
python -m pip install paddlepaddle==3.2.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cpu/
python -m pip install paddleocr==3.8.0 Pillow
```

This is an operator-run provisioning command, not an application startup command. Verify the wheel compatibility for the target Python/OS/CPU before installation. Model artifacts must be acquired and placed locally through an approved provisioning process; do not add model-download code, startup downloads, automatic cache discovery, or network fallback to the application.

Example configuration (paths are illustrative and remain local to the backend process):

```python
provider = build_local_paddle_ocr_provider(
    r"C:\ProgramData\AIWorkforce\models\\PP-OCRv5_th_det",
    r"C:\ProgramData\AIWorkforce\models\\PP-OCRv5_th_rec",
)
reader = InvoiceReader(
    pdf_rasterizer=PdfiumRasterizer(),
    ocr_provider=provider,
)
```

Use the same provider for image intake and scanned/low-text PDF pages. Native embedded PDF text remains the first path.

## Verification and limitations

Synthetic unit tests cover:
- both explicit model paths are passed to the constructor;
- CPU is selected and optional model modules are disabled;
- either missing model directory and incomplete model artifacts fail closed before initialization;
- constructor errors do not expose private model paths;
- OCR output retains confidence, page and polygon provenance;
- OCR-derived invoices remain `NEEDS_REVIEW` even with high confidence.

Not yet verified:
- actual Windows 11 CPU installation and offline inference;
- exact model artifact redistribution/license notices;
- cold-start time, package/model footprint, peak RAM and multi-page throughput;
- no-egress operation on the target machine;
- broader vendor layouts and practitioner acceptance.

Do not infer production accuracy from the existing 40 synthetic fixtures. Do not use real taxpayer documents before the final joint UAT. Do not automatically approve OCR-derived fields or tax treatment.


## Target-machine acceptance script

From the repository root on Windows 11, run the script without entering any model paths. It automatically searches the common local PaddleX/PaddleOCR cache folders, the app model folder under ProgramData, the repository `models` folder, and the conventional `C:\\AIWorkforce\\models` / `D:\\AIWorkforce\\models` locations. It identifies folders containing both `inference.yml` and `inference.pdiparams`, then classifies detection and recognition folders from their names. If there are multiple candidates, it shows the full paths and asks you to select a numbered item. If no model pair exists, it prints every searched location and the exact expected folder layout. The script never installs packages or downloads models.

Run focused unit tests and preflight checks:

```powershell
.\scripts\test-tax009-paddleocr-runtime.ps1
```

For a real local inference probe, first disable network access at the operating-system level and use a synthetic scanned invoice (PDF or supported image). The switch is an operator attestation; the script does not change network settings or claim to independently enforce network isolation:

```powershell
.\scripts\test-tax009-paddleocr-runtime.ps1 -InvoicePath "D:\Tax-Test\synthetic-scan.pdf" -ConfirmNetworkDisabled
```

The script auto-discovers and checks both model artifact folders, PaddleOCR 3.8.0, PaddlePaddle CPU device, focused tests, and (when an invoice path is supplied) actual inference through the configured InvoiceReader. To add another search location, pass `-ModelSearchRoot "E:\\ApprovedModels"`. Explicit `-DetectionModelDir` and `-RecognitionModelDir` parameters or the corresponding environment variables override discovery. The smoke probe prints aggregate metadata only; it does not print OCR text, taxpayer fields, or source paths. Exit code 0 means all requested checks passed; exit code 2 means preflight/unit checks passed but offline inference was not run; exit code 1 means a check failed.
