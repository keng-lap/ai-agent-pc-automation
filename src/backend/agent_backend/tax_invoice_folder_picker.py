"""Native local folder picker adapters; no shell command or user path is accepted."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


class NativeFolderPickerUnavailable(RuntimeError):
    """Raised when this desktop session cannot display a native folder picker."""


def choose_invoice_folder() -> Path | None:
    """Open the OS folder dialog in the current interactive user session."""
    try:
        if sys.platform == "win32":
            script = (
                "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding; "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$dialog.Description = 'Select the local invoice folder'; "
                "$dialog.ShowNewFolderButton = $false; "
                "if ($dialog.ShowDialog() -eq "
                "[System.Windows.Forms.DialogResult]::OK) { $dialog.SelectedPath }"
            )
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=300,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        elif sys.platform == "darwin":
            result = subprocess.run(
                ["osascript", "-e", "POSIX path of (choose folder with prompt \"Select the local invoice folder\")"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=300,
                check=False,
            )
        else:
            zenity = shutil.which("zenity")
            kdialog = shutil.which("kdialog")
            if zenity:
                command = [zenity, "--file-selection", "--directory", "--title=Select the local invoice folder"]
            elif kdialog:
                command = [kdialog, "--getexistingdirectory", str(Path.home())]
            else:
                raise NativeFolderPickerUnavailable
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=300, check=False)

        if result.returncode != 0:
            return None
        selected = result.stdout.rstrip("\r\n")
        if not selected:
            return None
        if "\n" in selected or "\r" in selected or "\x00" in selected:
            raise NativeFolderPickerUnavailable
        folder = Path(selected).expanduser()
        if not folder.is_absolute() or not folder.exists() or not folder.is_dir():
            raise NativeFolderPickerUnavailable
        return folder
    except (OSError, subprocess.SubprocessError):
        raise NativeFolderPickerUnavailable from None
