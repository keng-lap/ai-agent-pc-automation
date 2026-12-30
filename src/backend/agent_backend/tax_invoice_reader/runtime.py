"""Resolve the locally provisioned OCR runtime without user path configuration."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def find_tesseract_executable() -> str | None:
    """Find a ready local Tesseract install; never download or mutate the host."""
    candidates: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(
            Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe"
        )
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        candidates.append(Path(program_files) / "Tesseract-OCR" / "tesseract.exe")
    path_executable = shutil.which("tesseract")
    if path_executable:
        candidates.append(Path(path_executable))

    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate.resolve())
        except OSError:
            continue
    return None
