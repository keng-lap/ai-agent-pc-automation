[CmdletBinding()]
param(
    [string]$DetectionModelDir,
    [string]$RecognitionModelDir,
    [string]$InvoicePath,
    [switch]$ConfirmNetworkDisabled,
    [switch]$SkipUnitTests
)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$backendRoot = Join-Path $repoRoot "src\backend"
$smokeRunner = Join-Path $PSScriptRoot "test_tax009_paddleocr_smoke.py"
$results = [System.Collections.Generic.List[object]]::new()
function Add-Result([string]$Name, [string]$Status, [string]$Detail) {
    $results.Add([pscustomobject]@{ Check = $Name; Status = $Status; Detail = $Detail })
    $color = if ($Status -eq "PASS") { "Green" } elseif ($Status -eq "FAIL") { "Red" } else { "Yellow" }
    Write-Host ("[{0}] {1}: {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
}
function Stop-OnFailure([string]$Message) {
    Add-Result "Overall" "FAIL" $Message
    Write-Host "TAX-009 acceptance did not pass." -ForegroundColor Red
    $results | Format-Table -AutoSize
    exit 1
}
Write-Host "TAX-009 Local PaddleOCR acceptance" -ForegroundColor Cyan
Write-Host "Repository: $repoRoot"
if (-not (Test-Path (Join-Path $backendRoot "agent_backend\tax_invoice_reader\paddle_runtime.py"))) {
    Stop-OnFailure "Run this script from a checkout containing TAX-009 PaddleOCR runtime."
}
$detection = if (-not [string]::IsNullOrWhiteSpace($DetectionModelDir)) {
    $DetectionModelDir
} else {
    $env:TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR
}
$recognition = if (-not [string]::IsNullOrWhiteSpace($RecognitionModelDir)) {
    $RecognitionModelDir
} else {
    $env:TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR
}
if ([string]::IsNullOrWhiteSpace($detection)) {
    $detection = Read-Host "Enter the LOCAL detection model folder (contains inference.yml)"
}
if ([string]::IsNullOrWhiteSpace($recognition)) {
    $recognition = Read-Host "Enter the LOCAL recognition model folder (contains inference.yml)"
}
if ([string]::IsNullOrWhiteSpace($detection) -or [string]::IsNullOrWhiteSpace($recognition)) {
    Stop-OnFailure "Both local model directories are required. No model download is attempted."
}
$env:TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR = $detection
$env:TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR = $recognition
foreach ($model in @(
    @{ Name = "Detection model"; Path = $detection },
    @{ Name = "Recognition model"; Path = $recognition }
)) {
    if (-not (Test-Path -LiteralPath $model.Path -PathType Container)) {
        Stop-OnFailure "$($model.Name) directory does not exist."
    }
    foreach ($artifact in @("inference.yml", "inference.pdiparams")) {
        if (-not (Test-Path -LiteralPath (Join-Path $model.Path $artifact) -PathType Leaf)) {
            Stop-OnFailure "$($model.Name) is missing $artifact."
        }
    }
    Add-Result $model.Name "PASS" "Explicit local model artifacts found."
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Stop-OnFailure "Python executable was not found on PATH."
}
$versionOutput = & python -c "from importlib.metadata import version; print(version('paddleocr'))" 2>&1
if ($LASTEXITCODE -ne 0 -or ($versionOutput | Out-String).Trim() -ne "3.8.0") {
    Stop-OnFailure "PaddleOCR 3.8.0 is required. Detected: $($versionOutput | Out-String)"
}
Add-Result "PaddleOCR package" "PASS" "Version 3.8.0"
$paddleOutput = & python -c "import paddle; print(paddle.__version__); print(paddle.device.get_device())" 2>&1
if ($LASTEXITCODE -ne 0) { Stop-OnFailure "PaddlePaddle import/device probe failed." }
$paddleLines = @($paddleOutput | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
if ($paddleLines.Count -lt 2 -or $paddleLines[-1] -notmatch "^cpu") {
    Stop-OnFailure "PaddlePaddle must report CPU as its active device. Detected: $($paddleOutput | Out-String)"
}
Add-Result "PaddlePaddle runtime" "PASS" (($paddleOutput | Out-String).Trim() -replace "\r?\n", "; ")
if (-not $SkipUnitTests) {
    Push-Location $backendRoot
    try {
        & python -m pytest tests/backend/test_tax_invoice_paddle_runtime.py tests/backend/test_tax_invoice_reader.py -q
        if ($LASTEXITCODE -ne 0) { Stop-OnFailure "Focused PaddleOCR/InvoiceReader unit tests failed." }
        Add-Result "Focused unit tests" "PASS" "Paddle runtime and InvoiceReader tests passed."
    }
    finally { Pop-Location }
} else {
    Add-Result "Focused unit tests" "NOT RUN" "Skipped by -SkipUnitTests."
}
if ($InvoicePath) {
    if (-not $ConfirmNetworkDisabled) {
        Stop-OnFailure "Disable network access first and pass -ConfirmNetworkDisabled."
    }
    if (-not (Test-Path -LiteralPath $InvoicePath -PathType Leaf)) {
        Stop-OnFailure "Invoice test file was not found."
    }
    $extension = [IO.Path]::GetExtension($InvoicePath).ToLowerInvariant()
    if ($extension -notin @(".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")) {
        Stop-OnFailure "Unsupported test file type: $extension"
    }
    Push-Location $backendRoot
    try {
        & python $smokeRunner --file (Resolve-Path -LiteralPath $InvoicePath).Path
        if ($LASTEXITCODE -ne 0) { Stop-OnFailure "Offline OCR inference probe failed." }
    }
    finally { Pop-Location }
    Add-Result "Offline OCR inference" "PASS" "Local inference completed; OCR output remains NEEDS_REVIEW."
} else {
    Add-Result "Offline OCR inference" "NOT RUN" "Pass -InvoicePath with a synthetic scanned invoice after disabling network access."
}
Write-Host "Acceptance summary" -ForegroundColor Cyan
$results | Format-Table -AutoSize
if (($results | Where-Object Status -eq "FAIL").Count -gt 0) { exit 1 }
if (($results | Where-Object Status -eq "NOT RUN").Count -gt 0) {
    Write-Host "PARTIAL: real offline inference has not been verified." -ForegroundColor Yellow
    exit 2
}
Write-Host "PASS: all requested TAX-009 checks completed." -ForegroundColor Green
exit 0
