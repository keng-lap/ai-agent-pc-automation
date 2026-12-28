[CmdletBinding()]
param(
    [string]$DetectionModelDir,
    [string]$RecognitionModelDir,
    [string[]]$ModelSearchRoot = @(),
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
# Build search roots without allowing empty optional parameters/environment variables
# to introduce null entries into PowerShell pipelines.
$rootCandidates = [System.Collections.Generic.List[string]]::new()
foreach ($candidate in @($ModelSearchRoot)) {
    if (-not [string]::IsNullOrWhiteSpace($candidate)) { $rootCandidates.Add($candidate.Trim()) }
}
foreach ($candidate in @(
    (Join-Path $HOME ".paddlex"),
    (Join-Path $HOME ".paddleocr"),
    (Join-Path $env:LOCALAPPDATA "PaddleOCR"),
    (Join-Path $env:LOCALAPPDATA "PaddleX"),
    (Join-Path $env:LOCALAPPDATA "AIWorkforce\models"),
    (Join-Path $env:PROGRAMDATA "AIWorkforce\models"),
    (Join-Path $HOME "Downloads"),
    (Join-Path $HOME "Documents"),
    (Join-Path $HOME "Desktop"),
    (Join-Path $repoRoot "models"),
    "D:\AIWorkforce\models",
    "C:\AIWorkforce\models"
)) {
    if (-not [string]::IsNullOrWhiteSpace($candidate)) { $rootCandidates.Add($candidate) }
}
$roots = @($rootCandidates | Select-Object -Unique)

function Test-ModelDirectory([string]$Path) {
    return (Test-Path -LiteralPath $Path -PathType Container) -and
        (Test-Path -LiteralPath (Join-Path $Path "inference.yml") -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $Path "inference.pdiparams") -PathType Leaf)
}
function Find-ModelDirectories([string[]]$SearchRoots) {
    $found = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($root in @($SearchRoots)) {
        if ([string]::IsNullOrWhiteSpace($root)) { continue }
        if (-not (Test-Path -LiteralPath $root -PathType Container)) { continue }
        Write-Host "Searching: $root" -ForegroundColor DarkGray
        try {
            Get-ChildItem -LiteralPath $root -Filter "inference.yml" -File -Recurse -ErrorAction SilentlyContinue |
                ForEach-Object {
                    if ($null -ne $_ -and -not [string]::IsNullOrWhiteSpace($_.DirectoryName)) {
                        $dir = $_.DirectoryName
                        if (Test-ModelDirectory $dir) { [void]$found.Add($dir) }
                    }
                }
        } catch {
            Write-Host "Skipped inaccessible search location: $root" -ForegroundColor DarkYellow
        }
    }
    return @($found | Sort-Object)
}
function Resolve-ModelDirectory([string]$Kind, [string]$ConfiguredPath, [string[]]$Found) {
    if (-not [string]::IsNullOrWhiteSpace($ConfiguredPath)) {
        if (-not (Test-ModelDirectory $ConfiguredPath)) {
            Stop-OnFailure "$Kind model path is incomplete: $ConfiguredPath (requires inference.yml and inference.pdiparams)."
        }
        return (Resolve-Path -LiteralPath $ConfiguredPath).Path
    }
    # Normalize null/empty discovery results before calling Split-Path.
    $safeFound = @()
    foreach ($item in @($Found)) {
        if (-not [string]::IsNullOrWhiteSpace([string]$item)) { $safeFound += [string]$item }
    }
    $matching = @($safeFound | Where-Object {
        $candidate = (Split-Path -Leaf $_) + " " + $_
        if ($Kind -eq "Detection") { $candidate -match "(?i)(^|[_\\-\\.\\s])(det|detection)([_\\-\\.\\s]|$)" }
        else { $candidate -match "(?i)(^|[_\\-\\.\\s])(rec|recognition)([_\\-\\.\\s]|$)" }
    })
    if ($matching.Count -eq 1) {
        Write-Host "Auto-detected $Kind model: $($matching[0])" -ForegroundColor Green
        return $matching[0]
    }
    if ($matching.Count -gt 1) {
        Write-Host "$Kind model candidates:" -ForegroundColor Cyan
        for ($i = 0; $i -lt $matching.Count; $i++) { Write-Host ("  [{0}] {1}" -f ($i + 1), $matching[$i]) }
        $choice = Read-Host "Choose the $Kind model number (or press Enter to stop)"
        $number = 0
        if ([int]::TryParse($choice, [ref]$number) -and $number -ge 1 -and $number -le $matching.Count) {
            return $matching[$number - 1]
        }
        Stop-OnFailure "No model selected. Re-run after approved provisioning or pass the explicit model-directory parameter."
    }
    return $null
}

$detectionConfigured = if (-not [string]::IsNullOrWhiteSpace($DetectionModelDir)) { $DetectionModelDir } else { $env:TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR }
$recognitionConfigured = if (-not [string]::IsNullOrWhiteSpace($RecognitionModelDir)) { $RecognitionModelDir } else { $env:TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR }
$candidates = Find-ModelDirectories -SearchRoots $roots
$detection = Resolve-ModelDirectory -Kind "Detection" -ConfiguredPath $detectionConfigured -Found $candidates
$recognition = Resolve-ModelDirectory -Kind "Recognition" -ConfiguredPath $recognitionConfigured -Found $candidates

if ([string]::IsNullOrWhiteSpace($detection) -or [string]::IsNullOrWhiteSpace($recognition)) {
    Write-Host ""
    Write-Host "No complete local detection/recognition model pair was found." -ForegroundColor Red
    Write-Host "Folders searched:" -ForegroundColor Yellow
    $roots | ForEach-Object { Write-Host "  - $_" }
    Write-Host "Each model folder must contain inference.yml AND inference.pdiparams."
    Write-Host "Recommended location after approved model provisioning:"
    Write-Host "  $env:PROGRAMDATA\AIWorkforce\models\PP-OCRv5_th_det"
    Write-Host "  $env:PROGRAMDATA\AIWorkforce\models\PP-OCRv5_th_rec"
    Write-Host "No model downloads are performed by this script."
    Stop-OnFailure "The approved model files are not present in the searched locations; this is a provisioning gap, not an OCR inference failure."
}
$env:TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR = (Resolve-Path -LiteralPath $detection).Path
$env:TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR = (Resolve-Path -LiteralPath $recognition).Path
Add-Result "Detection model" "PASS" $env:TAX_INVOICE_PADDLE_DETECTION_MODEL_DIR
Add-Result "Recognition model" "PASS" $env:TAX_INVOICE_PADDLE_RECOGNITION_MODEL_DIR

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
