"""Read-only local invoice-folder intake with manual and polling-watch modes.

The caller owns the UI folder picker and polling scheduler. This module never
moves, renames, deletes, or uploads source files.
"""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Callable
from pathlib import Path

from .batch import InputDocument

_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
}
_IGNORED_SUFFIXES = {".tmp", ".part", ".crdownload", ".download"}


class FolderScanMode(StrEnum):
    MANUAL = "manual"
    WATCH = "watch"


class FolderEntryState(StrEnum):
    QUEUED = "queued"
    DUPLICATE = "duplicate"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class FolderSourceConfig:
    folder: Path
    recursive: bool = True
    mode: FolderScanMode = FolderScanMode.MANUAL
    max_files_per_scan: int = 2_000
    max_file_bytes: int = 15 * 1024 * 1024
    max_total_bytes_per_scan: int = 256 * 1024 * 1024
    settle_seconds: float = 2.0

    def __post_init__(self) -> None:
        if self.max_files_per_scan < 1 or self.max_files_per_scan > 20_000:
            raise ValueError("max_files_per_scan must be between 1 and 20000")
        if self.max_file_bytes < 1 or self.max_file_bytes > 100 * 1024 * 1024:
            raise ValueError("max_file_bytes must be between 1 byte and 100 MiB")
        if self.max_total_bytes_per_scan < 1 or self.max_total_bytes_per_scan > 1024 * 1024 * 1024:
            raise ValueError("max_total_bytes_per_scan must be between 1 byte and 1 GiB")
        if self.settle_seconds < 0 or self.settle_seconds > 300:
            raise ValueError("settle_seconds must be between 0 and 300")


@dataclass(frozen=True)
class FolderScanEntry:
    relative_path: str
    state: FolderEntryState
    content_sha256: str | None = None
    document: InputDocument | None = None
    error_code: str | None = None
    fingerprint: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class FolderScanResult:
    entries: tuple[FolderScanEntry, ...]
    cursor: dict[str, tuple[int, int, int, str]]
    files_seen: int
    limit_reached: bool

    @property
    def documents(self) -> tuple[InputDocument, ...]:
        return tuple(
            entry.document
            for entry in self.entries
            if entry.state == FolderEntryState.QUEUED and entry.document is not None
        )


class FolderScanner:
    """Scan an explicitly selected local directory without changing its contents."""

    def scan(
        self,
        config: FolderSourceConfig,
        *,
        known_sha256: frozenset[str] = frozenset(),
        cursor: dict[str, tuple[int, int, int, str]] | None = None,
        progress_callback: Callable[[int], None] | None = None,
    ) -> FolderScanResult:
        root_input = Path(config.folder).expanduser()
        if root_input.is_symlink() or root_input.is_junction():
            raise ValueError("invoice folder must not be a symbolic link or junction")
        try:
            root = root_input.resolve(strict=True)
        except OSError as exc:
            raise ValueError("invoice folder is unavailable or not a directory") from exc
        if root != root_input.absolute():
            raise ValueError("invoice folder must not traverse a symbolic link or junction")
        if not root.is_dir():
            raise ValueError("invoice folder must be a directory")

        prior = cursor or {}
        next_cursor: dict[str, tuple[int, int, int, str]] = {}
        entries: list[FolderScanEntry] = []
        seen_hashes = set(known_sha256)
        if cursor is not None:
            seen_hashes.update(
                item[3] for item in cursor.values() if len(item) == 4
            )
        files_seen = 0
        total_bytes_read = 0
        limit_reached = False

        for candidate in self._iter_files(root, config.recursive):
            if files_seen >= config.max_files_per_scan:
                limit_reached = True
                break
            if candidate.is_symlink() or candidate.is_junction() or not candidate.is_file():
                continue
            if candidate.name.startswith(".") or candidate.suffix.lower() in _IGNORED_SUFFIXES:
                continue
            media_type = _MEDIA_TYPES.get(candidate.suffix.lower())
            if media_type is None:
                continue
            files_seen += 1
            if progress_callback is not None:
                progress_callback(files_seen)
            relative = candidate.relative_to(root).as_posix()
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
                if resolved != candidate.absolute():
                    raise ValueError("symbolic_link_not_allowed")
                before = candidate.stat()
                fingerprint = (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                if cursor is not None and time.time_ns() - before.st_mtime_ns < int(config.settle_seconds * 1_000_000_000):
                    entries.append(
                        FolderScanEntry(
                            relative, FolderEntryState.SKIPPED,
                            error_code="file_not_settled",
                        )
                    )
                    continue
                if before.st_size <= 0:
                    raise ValueError("empty_file")
                if before.st_size > config.max_file_bytes:
                    raise ValueError("file_too_large")
                if total_bytes_read + before.st_size > config.max_total_bytes_per_scan:
                    entries.append(
                        FolderScanEntry(
                            relative, FolderEntryState.FAILED,
                            error_code="scan_total_size_limit",
                        )
                    )
                    limit_reached = True
                    break
                content = candidate.read_bytes()
                total_bytes_read += len(content)
                after = candidate.stat()
                if (
                    before.st_size,
                    before.st_mtime_ns,
                    before.st_ctime_ns,
                    before.st_ino,
                ) != (
                    after.st_size,
                    after.st_mtime_ns,
                    after.st_ctime_ns,
                    after.st_ino,
                ) or len(content) != after.st_size:
                    raise ValueError("file_changed_during_read")
                digest = hashlib.sha256(content).hexdigest()
                next_cursor[relative] = (*fingerprint, digest)
                # File metadata is only a discovery hint. Always hash the bytes
                # before deciding that a previously observed path is unchanged.
                previous = prior.get(relative)
                if cursor is not None and previous is not None and len(previous) == 4 and previous[3] == digest:
                    entries.append(
                        FolderScanEntry(
                            relative, FolderEntryState.SKIPPED, digest,
                            error_code="unchanged_content", fingerprint=fingerprint,
                        )
                    )
                    continue
                if digest in seen_hashes:
                    entries.append(
                        FolderScanEntry(
                            relative, FolderEntryState.DUPLICATE, digest,
                            fingerprint=fingerprint,
                        )
                    )
                    continue
                seen_hashes.add(digest)
                entries.append(
                    FolderScanEntry(
                        relative,
                        FolderEntryState.QUEUED,
                        digest,
                        InputDocument(candidate.name, media_type, content),
                        fingerprint=fingerprint,
                    )
                )
            except (OSError, ValueError) as exc:
                safe_errors = {
                    "empty_file",
                    "file_too_large",
                    "file_changed_during_read",
                    "symbolic_link_not_allowed",
                }
                code = (
                    str(exc)
                    if isinstance(exc, ValueError) and str(exc) in safe_errors
                    else "invalid_or_unsafe_path"
                    if isinstance(exc, ValueError)
                    else "file_unavailable"
                )
                entries.append(
                    FolderScanEntry(relative, FolderEntryState.FAILED, error_code=code)
                )

        return FolderScanResult(tuple(entries), next_cursor, files_seen, limit_reached)

    @staticmethod
    def _iter_files(root: Path, recursive: bool):
        if recursive:
            for current, directories, filenames in os.walk(root, followlinks=False):
                directories[:] = [
                    name
                    for name in directories
                    if not name.startswith(".")
                    and not (Path(current) / name).is_symlink()
                    and not (Path(current) / name).is_junction()
                ]
                for filename in sorted(filenames):
                    yield Path(current) / filename
        else:
            for candidate in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
                if candidate.is_file() or candidate.is_symlink() or candidate.is_junction():
                    yield candidate


@dataclass
class FolderWatchSession:
    """In-memory polling cursor; the host app schedules calls to poll()."""

    scanner: FolderScanner
    config: FolderSourceConfig
    cursor: dict[str, tuple[int, int, int, str]] | None = None

    def __post_init__(self) -> None:
        if self.config.mode != FolderScanMode.WATCH:
            raise ValueError("watch session requires mode=watch")

    def poll(self, *, known_sha256: frozenset[str] = frozenset()) -> FolderScanResult:
        result = self.scanner.scan(
            self.config,
            known_sha256=known_sha256,
            cursor=self.cursor if self.cursor is not None else {},
        )
        self.cursor = result.cursor
        return result
