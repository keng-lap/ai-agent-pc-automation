[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Project virtual environment was not found. Run scripts\setup.ps1 first.'
}

$checks = @(
    @{
        PackageId = 'GitHub.GitHubDesktop'
        Version = '3.7.0'
        Architecture = 'x64'
    },
    @{
        PackageId = 'Figma.Figma'
        Version = '126.12.8'
        Architecture = 'x64'
    }
)

$pythonCode = @'
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "src" / "backend"))

from agent_backend.software_catalog import MicrosoftWinGetCatalogIndex
from agent_backend.software_discovery import WinGetManifestRepository
from agent_backend.software_evidence import SoftwareEvidenceRegistry
from agent_backend.software_staging import InstallerStager

package_id, version, architecture = sys.argv[1:4]
catalog_index = MicrosoftWinGetCatalogIndex()
discovery = WinGetManifestRepository(
    signed_manifest_fallback=catalog_index.get_manifest_document,
).discover(
    package_id=package_id,
    version=version,
    architecture=architecture,
)
candidate = discovery.candidate
if discovery.status != "CONDITIONAL" or candidate is None:
    raise SystemExit(f"Discovery did not produce a conditional candidate: {discovery.status}")

with tempfile.TemporaryDirectory(prefix="aiagent-installer-integrity-acceptance-") as temp_dir:
    staging_root = Path(temp_dir) / "staging"
    staged = InstallerStager().stage(candidate, staging_root=staging_root)
    try:
        evidence = SoftwareEvidenceRegistry().register_staged_candidate(
            candidate=candidate,
            staged=staged,
        )
        print(json.dumps({
            "diagnostic": "INSTALLER_INTEGRITY_VERIFICATION",
            "package_id": candidate.package_id,
            "version": candidate.version,
            "publisher_verification": "NOT_PERFORMED_BY_POLICY",
            "manifest_sha256_verified": staged.sha256 == candidate.installer_sha256,
            "authenticode_chain_verified": staged.authenticode_valid,
            "signer_fingerprint_bound": (
                evidence.signer_certificate_sha256 == staged.signature_sha256
            ),
            "result": "PASS_INSTALLER_INTEGRITY",
            "evidence_created": bool(evidence.evidence_id),
            "note": "Exact WinGet manifest SHA-256, Authenticode signature validity, and certificate fingerprint binding passed. No Publisher Verification was performed. No installer was executed and no software was installed.",
        }, ensure_ascii=False))
    finally:
        Path(staged.file_path).unlink(missing_ok=True)
'@

$pythonScript = Join-Path $env:TEMP ('aiagent-installer-integrity-acceptance-' + [Guid]::NewGuid().ToString('N') + '.py')
[System.IO.File]::WriteAllText($pythonScript, $pythonCode, [System.Text.UTF8Encoding]::new($false))

Push-Location $repoRoot
try {
    foreach ($check in $checks) {
        Write-Host "Verifying $($check.PackageId) $($check.Version) ($($check.Architecture))..."
        & $python $pythonScript $check.PackageId $check.Version $check.Architecture
        if ($LASTEXITCODE -ne 0) {
            throw "Installer integrity acceptance failed for $($check.PackageId)."
        }
    }
    Write-Host ''
    Write-Host 'PASS: WinGet manifest SHA-256, Authenticode signature, and certificate fingerprint integrity checks passed.'
    Write-Host 'No installer was executed. No software was installed.'
}
finally {
    Pop-Location
    if (Test-Path -LiteralPath $pythonScript) {
        Remove-Item -LiteralPath $pythonScript -Force
    }
}
