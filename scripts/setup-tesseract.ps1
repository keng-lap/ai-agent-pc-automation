<# 
.SYNOPSIS
  Provision the pinned local Tesseract OCR runtime for the single setup flow.
.DESCRIPTION
  Installs per-user under LOCALAPPDATA; verifies the pinned installer SHA256
  and confirms both Thai and English language data. Safe to run repeatedly.
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') { return }
if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    throw 'LOCALAPPDATA is unavailable; cannot provision per-user Tesseract.'
}

$version = '5.5.6'
$url = 'https://github.com/tesseract-ocr/tesseract/releases/download/5.5.6/tesseract-ocr-w64-setup-5.5.6.20261219.exe'
$expectedSha256 = '094084a2c183be3b2d834ae5e15a942ebb85695ea164b1364e50d650c931d7e8'
$installDir = Join-Path $env:LOCALAPPDATA 'Programs\Tesseract-OCR'
$exe = Join-Path $installDir 'tesseract.exe'

function Test-TesseractReady {
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    $versionText = @(& $exe --version 2>&1) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $versionText -notmatch '(?i)tesseract\\s+v?5\\.5\\.6(?:\\.|\\s|$)') { return $false }
    $langs = @(& $exe --list-langs 2>&1)
    if ($LASTEXITCODE -ne 0) { return $false }
    $text = $langs -join "`n"
    return ($text -match '(?m)^tha
}

if (Test-TesseractReady) {
    Write-Host "Tesseract $version already ready (Thai + English)." -ForegroundColor DarkGray
    return
}

$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('aiwf-tesseract-' + [guid]::NewGuid().ToString('N'))
$installer = Join-Path $tempRoot 'tesseract-setup.exe'
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
try {
    Write-Host "Downloading verified Tesseract $version installer..."
    Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
    $actualSha256 = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualSha256 -ne $expectedSha256) {
        throw 'Tesseract installer SHA256 verification failed; refusing to execute it.'
    }

    Write-Host 'Installing Tesseract for the current Windows user...'
    $arguments = @('/S', '/LANGUAGES=tha+eng', "/D=`"$installDir`"")
    $process = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Tesseract installer failed with exit code $($process.ExitCode)."
    }
    if (-not (Test-TesseractReady)) {
        throw 'Tesseract installation completed but Thai/English language data did not validate.'
    }
    Write-Host 'Tesseract ready: Thai + English.' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
}
 -and $text -match '(?m)^eng
}

if (Test-TesseractReady) {
    Write-Host "Tesseract $version already ready (Thai + English)." -ForegroundColor DarkGray
    return
}

$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('aiwf-tesseract-' + [guid]::NewGuid().ToString('N'))
$installer = Join-Path $tempRoot 'tesseract-setup.exe'
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
try {
    Write-Host "Downloading verified Tesseract $version installer..."
    Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
    $actualSha256 = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualSha256 -ne $expectedSha256) {
        throw 'Tesseract installer SHA256 verification failed; refusing to execute it.'
    }

    Write-Host 'Installing Tesseract for the current Windows user...'
    $arguments = @('/S', '/LANGUAGES=tha+eng', "/D=`"$installDir`"")
    $process = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Tesseract installer failed with exit code $($process.ExitCode)."
    }
    if (-not (Test-TesseractReady)) {
        throw 'Tesseract installation completed but Thai/English language data did not validate.'
    }
    Write-Host 'Tesseract ready: Thai + English.' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
}
)
}

if (Test-TesseractReady) {
    Write-Host "Tesseract $version already ready (Thai + English)." -ForegroundColor DarkGray
    return
}

$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('aiwf-tesseract-' + [guid]::NewGuid().ToString('N'))
$installer = Join-Path $tempRoot 'tesseract-setup.exe'
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
try {
    Write-Host "Downloading verified Tesseract $version installer..."
    Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
    $actualSha256 = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualSha256 -ne $expectedSha256) {
        throw 'Tesseract installer SHA256 verification failed; refusing to execute it.'
    }

    Write-Host 'Installing Tesseract for the current Windows user...'
    $arguments = @('/S', '/LANGUAGES=tha+eng', "/D=`"$installDir`"")
    $process = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Tesseract installer failed with exit code $($process.ExitCode)."
    }
    if (-not (Test-TesseractReady)) {
        throw 'Tesseract installation completed but Thai/English language data did not validate.'
    }
    Write-Host 'Tesseract ready: Thai + English.' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
}
