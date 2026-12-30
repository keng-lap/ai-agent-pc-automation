<#
.SYNOPSIS
  One-time setup of the local development environment (Phase 1).
.DESCRIPTION
  Checks the toolchain, creates .env from .env.example, creates the Python
  virtual environment (.venv), backend/frontend dependencies, and (on Windows)
  local Tesseract with Thai + English OCR data. Safe to run again.
#>
. (Join-Path $PSScriptRoot '_common.ps1')

function Stop-ProjectAngularDevServer {
    if (-not $script:IsWin) { return }

    # Only stop this repository's Angular CLI process. In particular, do not
    # stop arbitrary Node processes (for example editor or Codex runtimes).
    $angularCliPath = (Join-Path $script:RepoRoot 'src\frontend\node_modules\@angular\cli\bin\ng.js').ToLowerInvariant()
    try {
        $processes = @(Get-CimInstance Win32_Process -Filter "Name = 'node.exe'" -ErrorAction Stop)
    } catch {
        Write-Warning "Could not inspect running Node processes; npm install will still be retried safely. $($_.Exception.Message)"
        return
    }

    foreach ($processInfo in $processes) {
        $commandLine = ([string]$processInfo.CommandLine).Replace('/', '\').ToLowerInvariant()
        if ($commandLine.Contains($angularCliPath)) {
            try {
                Write-Host "Stopping this repository's Angular dev server (PID $($processInfo.ProcessId)) before dependency installation..." -ForegroundColor Yellow
                Stop-Process -Id ([int]$processInfo.ProcessId) -Force -ErrorAction Stop
            } catch {
                Write-Warning "Could not stop this repository's Angular dev server (PID $($processInfo.ProcessId)). npm will retry; if the file remains locked, close this app and rerun setup."
            }
        }
    }
    Start-Sleep -Seconds 2
}

function Install-FrontendDependencies {
    Stop-ProjectAngularDevServer

    # npm ci deletes the entire node_modules tree before reinstalling. On
    # Windows, an editor, antivirus, or another process can hold a generated
    # .cmd/.ps1 shim open and make that destructive cleanup fail with EPERM.
    # npm install is lockfile-driven and reconciles the existing tree in place,
    # avoiding the unnecessary full-tree deletion on repeatable local setup.
    # Keep retries for transient Windows file-system contention.
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        Write-Host "Running lockfile-based npm install (attempt $attempt of 3)..."
        & npm install --no-audit --no-fund
        $npmExitCode = $LASTEXITCODE
        if ($npmExitCode -eq 0) { return }

        if ($script:IsWin -and $npmExitCode -eq -4048 -and $attempt -lt 3) {
            $delaySeconds = 3 * $attempt
            Write-Warning "Windows temporarily blocked an npm file operation (EPERM). Retrying in $delaySeconds seconds..."
            Start-Sleep -Seconds $delaySeconds
            continue
        }

        if ($script:IsWin -and $npmExitCode -eq -4048) {
            throw "Frontend setup could not reconcile dependencies because Windows kept a file locked after 3 attempts. npm install uses the existing lockfile and does not perform npm ci's full node_modules deletion. Check the npm debug log above for the exact locked path. npm exit code: $npmExitCode"
        }
        throw "Command failed (exit $npmExitCode): npm install --no-audit --no-fund"
    }
}

Assert-Toolchain
Set-Location $script:RepoRoot

if (-not (Test-Path '.env')) {
    Copy-Item '.env.example' '.env'
    Write-Host 'Created .env from .env.example' -ForegroundColor Green
}

# Create a per-installation secret for the local Agent API. Keep it in .env only.
$envLines = @(Get-Content -LiteralPath '.env')
$tokenLine = $envLines | Where-Object { $_ -match '^LOCAL_AGENT_TOKEN=' } | Select-Object -First 1
$tokenValue = if ($tokenLine) { $tokenLine.Substring('LOCAL_AGENT_TOKEN='.Length) } else { '' }
if ($tokenValue -notmatch '^[0-9a-f]{64}$') {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $token = [BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
    if ($tokenLine) {
        $envLines = @($envLines | ForEach-Object {
            if ($_ -match '^LOCAL_AGENT_TOKEN=') { "LOCAL_AGENT_TOKEN=$token" } else { $_ }
        })
        [System.IO.File]::WriteAllLines(
            (Join-Path $script:RepoRoot '.env'),
            [string[]]$envLines,
            (New-Object System.Text.UTF8Encoding -ArgumentList $false)
        )
    } else {
        Add-Content -LiteralPath '.env' -Value "LOCAL_AGENT_TOKEN=$token"
    }
    Write-Host 'Generated local Agent authorization token in .env' -ForegroundColor Green
}

$venvPython = Get-VenvPython
if (-not (Test-Path $venvPython)) {
    Write-Host 'Creating Python virtual environment (.venv)...'
    Invoke-Checked 'python' @('-m', 'venv', '.venv')
}

Write-Host 'Installing backend dependencies...'
Invoke-Checked $venvPython @('-m', 'pip', 'install', '-e', 'src/backend[dev]')

Write-Host 'Installing frontend dependencies...'
Push-Location 'src/frontend'
try { Install-FrontendDependencies } finally { Pop-Location }

if ($script:IsWin) {
    Write-Host 'Preparing local Thai + English OCR runtime...'
    & (Join-Path $PSScriptRoot 'setup-tesseract.ps1')
}

Write-Host ''
Write-Host 'Setup complete, including local Thai + English OCR on Windows. Next: scripts\dev.ps1 (run) or scripts\test.ps1 (test).' -ForegroundColor Green
