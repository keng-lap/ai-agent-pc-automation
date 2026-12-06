"""Read-only local fixed-drive capacity snapshot for pre-install UX."""

from __future__ import annotations

import ctypes
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from collections.abc import Callable

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter()
_DRIVE_FIXED = 3


class DriveCapacity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    drive: str
    total_bytes: int
    free_bytes: int
    is_staging_volume: bool


class StorageSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    available: bool
    reason: str | None
    checked_at: str
    drives: tuple[DriveCapacity, ...]


def _windows_fixed_drive_roots() -> tuple[str, ...]:
    """Return fixed logical drive roots without enumerating files or directories."""
    if sys.platform != "win32":
        return ()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetLogicalDrives.restype = ctypes.c_uint32
    kernel32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetDriveTypeW.restype = ctypes.c_uint32
    mask = kernel32.GetLogicalDrives()
    roots = []
    for index in range(26):
        if not mask & (1 << index):
            continue
        root = f"{chr(ord('A') + index)}:\\"
        if kernel32.GetDriveTypeW(root) == _DRIVE_FIXED:
            roots.append(root)
    return tuple(roots)


def collect_storage_snapshot(
    work_root: Path,
    *,
    drive_roots: tuple[str, ...] | None = None,
    usage_reader: Callable = shutil.disk_usage,
) -> StorageSnapshot:
    """Collect capacity only; never expose paths or inspect drive contents."""
    checked_at = datetime.now(UTC).isoformat()
    if sys.platform != "win32":
        return StorageSnapshot(
            available=False,
            reason="platform_unsupported",
            checked_at=checked_at,
            drives=(),
        )
    try:
        roots = _windows_fixed_drive_roots() if drive_roots is None else drive_roots
    except (OSError, AttributeError, TypeError):
        return StorageSnapshot(
            available=False,
            reason="drive_enumeration_unavailable",
            checked_at=checked_at,
            drives=(),
        )
    if not roots:
        return StorageSnapshot(
            available=False,
            reason="no_fixed_drives_found",
            checked_at=checked_at,
            drives=(),
        )

    staging_drive = PureWindowsPath(str(work_root)).drive.upper()
    drives = []
    inaccessible = False
    for root in roots:
        drive = PureWindowsPath(root).drive.upper()
        if len(drive) != 2 or drive[1] != ":":
            inaccessible = True
            continue
        try:
            usage = usage_reader(root)
            if usage.total < 0 or usage.free < 0 or usage.free > usage.total:
                inaccessible = True
                continue
        except (OSError, ValueError, TypeError):
            inaccessible = True
            continue
        drives.append(
            DriveCapacity(
                drive=drive,
                total_bytes=int(usage.total),
                free_bytes=int(usage.free),
                is_staging_volume=drive == staging_drive,
            )
        )

    drives.sort(key=lambda item: item.drive)
    if not drives:
        return StorageSnapshot(
            available=False,
            reason="drive_capacity_unavailable",
            checked_at=checked_at,
            drives=(),
        )
    return StorageSnapshot(
        available=True,
        reason="partial" if inaccessible else None,
        checked_at=checked_at,
        drives=tuple(drives),
    )


@router.get("/api/system/storage", response_model=StorageSnapshot)
def get_storage_snapshot(request: Request) -> StorageSnapshot:
    """Return fixed-drive capacity and the staging volume for the current user."""
    settings = getattr(request.app.state, "settings", None)
    job_store_path = getattr(settings, "job_store_path", None)
    if not job_store_path:
        return StorageSnapshot(
            available=False,
            reason="staging_location_unavailable",
            checked_at=datetime.now(UTC).isoformat(),
            drives=(),
        )
    work_root = Path(job_store_path).parent / "winget-work"
    return collect_storage_snapshot(work_root)
