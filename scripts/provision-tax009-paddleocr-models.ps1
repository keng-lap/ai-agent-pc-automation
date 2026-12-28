[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA "AIWorkforce\models"),
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$models = @(
    [pscustomobject]@{
        Name = "PP-OCRv5_mobile_det_infer"
        Url = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-OCRv5_mobile_det_infer.tar"
        Role = "Detection"
    },
    [pscustomobject]@{
        Name = "th_PP-OCRv5_mobile_rec_infer"
        Url = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/th_PP-OCRv5_mobile_rec_infer.tar"
        Role = "Thai recognition"
    }
)

function Assert-ModelFolder([string]$Path) {
    foreach ($required in @("inference.yml", "inference.pdiparams")) {
        if (-not (Test-Path -LiteralPath (Join-Path $Path $required) -PathType Leaf)) {
            throw "Model archive is incomplete: missing $required"
        }
    }
}

$tar = Get-Command tar.exe -ErrorAction SilentlyContinue
if (-not $tar) { throw "Windows tar.exe was not found. Install/enable the Windows tar utility and retry." }
if (-not (Test-Path -LiteralPath $InstallRoot -PathType Container)) {
    New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
}
$InstallRoot = (Resolve-Path -LiteralPath $InstallRoot).Path
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("tax009-models-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempRoot | Out-Null

try {
    foreach ($model in $models) {
        $destination = Join-Path $InstallRoot $model.Name
        if ((Test-Path -LiteralPath $destination) -and -not $Force) {
            try {
                Assert-ModelFolder $destination
                Write-Host "Already installed: $($model.Role) -> $destination" -ForegroundColor Green
                continue
            } catch {
                throw "An incomplete model folder already exists at '$destination'. Use -Force to replace it after review."
            }
        }

        $archive = Join-Path $tempRoot ($model.Name + ".tar")
        $stage = Join-Path $tempRoot ($model.Name + "-extract")
        New-Item -ItemType Directory -Path $stage | Out-Null
        Write-Host "Downloading official PaddlePaddle $($model.Role) model..." -ForegroundColor Cyan
        Write-Host "Source: $($model.Url)"
        Invoke-WebRequest -Uri $model.Url -OutFile $archive -UseBasicParsing

        $entries = @(& $tar.Source -tf $archive 2>&1)
        if ($LASTEXITCODE -ne 0 -or $entries.Count -eq 0) {
            throw "Downloaded archive is not a readable tar file: $($model.Name)"
        }
        foreach ($entry in $entries) {
            $normalized = ([string]$entry).Replace("\", "/")
            if ($normalized.StartsWith("/") -or $normalized -match "^[A-Za-z]:" -or $normalized -match "(^|/)\.\.(?:/|$)") {
                throw "Unsafe path found in model archive; extraction was stopped."
            }
        }

        & $tar.Source -xf $archive -C $stage
        if ($LASTEXITCODE -ne 0) { throw "Could not extract model archive: $($model.Name)" }
        $configFiles = @(Get-ChildItem -LiteralPath $stage -Filter "inference.yml" -File -Recurse)
        $validFolders = @()
        foreach ($config in $configFiles) {
            try {
                Assert-ModelFolder $config.DirectoryName
                $validFolders += $config.DirectoryName
            } catch { }
        }
        $validFolders = @($validFolders | Select-Object -Unique)
        if ($validFolders.Count -ne 1) {
            throw "Expected exactly one complete inference model folder in archive '$($model.Name)'; found $($validFolders.Count)."
        }

        if (Test-Path -LiteralPath $destination) {
            if (-not $Force) { throw "Destination already exists: $destination" }
            Remove-Item -LiteralPath $destination -Recurse -Force
        }
        Move-Item -LiteralPath $validFolders[0] -Destination $destination
        Assert-ModelFolder $destination
        $hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
        Write-Host "Installed $($model.Role): $destination" -ForegroundColor Green
        Write-Host "Archive SHA256 (computed locally; upstream checksum not published in the model page): $hash"
    }
}
finally {
    if (Test-Path -LiteralPath $tempRoot) { Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue }
}

$det = Join-Path $InstallRoot "PP-OCRv5_mobile_det_infer"
$rec = Join-Path $InstallRoot "th_PP-OCRv5_mobile_rec_infer"
Assert-ModelFolder $det
Assert-ModelFolder $rec
Write-Host ""
Write-Host "TAX-009 model provisioning complete." -ForegroundColor Green
Write-Host "Detection : $det"
Write-Host "Recognition: $rec"
Write-Host "Set these backend environment variables to the paths above, then run scripts/test-tax009-paddleocr-runtime.ps1."
