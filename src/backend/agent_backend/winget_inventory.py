"""Read-only WinGet installed-package inventory for secure uninstall discovery.

WinGet export is used as a structured inventory source. It does not execute
package uninstallers. Scope and publisher are intentionally left unknown because
the export format does not establish them reliably.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


class WinGetInventoryError(RuntimeError):
    """The installed-package inventory could not be established safely."""


@dataclass(frozen=True, slots=True)
class InstalledPackage:
    candidate_id: str
    package_id: str
    version: str | None
    source: str | None
    display_name: str
    scope: str | None = None
    publisher: str | None = None
    uninstall_capable: bool = True
    evidence_status: str = "CONDITIONAL"


def _winget_executable(environ=None) -> Path:
    env = os.environ if environ is None else environ
    local_app_data = env.get("LOCALAPPDATA")
    if not isinstance(local_app_data, str) or not local_app_data.strip():
        raise WinGetInventoryError("WinGet is unavailable for the current user")
    root = Path(local_app_data)
    if not root.is_absolute() or root.is_symlink():
        raise WinGetInventoryError("WinGet path is not trusted")
    executable = root / "Microsoft" / "WindowsApps" / "winget.exe"
    try:
        if not executable.is_file() or executable.is_dir():
            raise WinGetInventoryError("WinGet is unavailable for the current user")
    except OSError:
        raise WinGetInventoryError("WinGet path could not be checked") from None
    return executable


def parse_winget_export(payload: str, *, limit: int = 100) -> tuple[InstalledPackage, ...]:
    """Parse only the documented package identity fields; reject ambiguous data."""
    if not isinstance(payload, str) or len(payload.encode("utf-8")) > 512 * 1024:
        raise WinGetInventoryError("WinGet inventory exceeded the response limit")
    try:
        document = json.loads(payload)
    except (ValueError, TypeError):
        raise WinGetInventoryError("WinGet inventory is not valid JSON") from None
    if not isinstance(document, dict) or not isinstance(document.get("Sources"), list):
        raise WinGetInventoryError("WinGet inventory schema is unsupported")

    found: dict[tuple[str, str | None, str | None], InstalledPackage] = {}
    for source_entry in document["Sources"]:
        if not isinstance(source_entry, dict):
            raise WinGetInventoryError("WinGet inventory contains an invalid source")
        source = source_entry.get("SourceDetails")
        packages = source_entry.get("Packages")
        source_name = source.get("Name") if isinstance(source, dict) else None
        if source_name is not None and (
            not isinstance(source_name, str) or len(source_name) > 80
        ):
            raise WinGetInventoryError("WinGet inventory source is invalid")
        if not isinstance(packages, list):
            raise WinGetInventoryError("WinGet inventory package list is invalid")
        for item in packages:
            if not isinstance(item, dict):
                raise WinGetInventoryError("WinGet inventory contains an invalid package")
            package_id = item.get("PackageIdentifier")
            version = item.get("Version")
            if (
                not isinstance(package_id, str)
                or not 2 <= len(package_id) <= 160
                or any(ch.isspace() for ch in package_id)
                or (version is not None and (
                    not isinstance(version, str) or not 1 <= len(version) <= 80
                ))
            ):
                raise WinGetInventoryError("WinGet inventory package identity is incomplete")
            key = (package_id.casefold(), version, source_name)
            if key in found:
                raise WinGetInventoryError("WinGet inventory contains duplicate package identities")
            candidate_id = hashlib.sha256(
                json.dumps(key, separators=(",", ":"), ensure_ascii=True).encode("ascii")
            ).hexdigest()[:32]
            found[key] = InstalledPackage(
                candidate_id=candidate_id,
                package_id=package_id,
                version=version,
                source=source_name,
                # WinGet export does not reliably contain the product display name.
                display_name=package_id,
            )
            if len(found) > limit:
                raise WinGetInventoryError("WinGet inventory exceeds the candidate limit")
    return tuple(found.values())


def read_installed_packages(
    *,
    runner: Callable = subprocess.run,
    executable: Path | None = None,
    timeout_seconds: int = 30,
) -> tuple[InstalledPackage, ...]:
    """Run fixed, read-only WinGet export and parse its bounded JSON output."""
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60")
    exe = executable or _winget_executable()
    if not exe.is_absolute() or exe.name.casefold() != "winget.exe":
        raise WinGetInventoryError("WinGet executable path is invalid")
    with tempfile.TemporaryDirectory(prefix="agent-uninstall-inventory-") as directory:
        output = Path(directory) / "inventory.json"
        try:
            result = runner(
                [str(exe), "export", "--output", str(output), "--include-versions",
                 "--accept-source-agreements"],
                shell=False,
                capture_output=True,
                # WinGet stdout/stderr are not used; keep them as bytes so a
                # Windows legacy code page cannot crash subprocess reader threads.
                text=False,
                timeout=timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise WinGetInventoryError("WinGet inventory command failed or timed out") from None
        if getattr(result, "returncode", 1) != 0:
            raise WinGetInventoryError("WinGet inventory command returned an error")
        try:
            if not output.is_file() or output.stat().st_size > 512 * 1024:
                raise WinGetInventoryError("WinGet inventory output is missing or too large")
            payload = output.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raise WinGetInventoryError("WinGet inventory output could not be read") from None
        return parse_winget_export(payload)
