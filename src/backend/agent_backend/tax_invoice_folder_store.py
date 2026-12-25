"""Per-user local persistence for the selected invoice source folder."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


class TaxInvoiceFolderStoreError(RuntimeError):
    """Raised when local invoice-folder settings cannot be read or written."""


@dataclass(frozen=True)
class TaxInvoiceFolderSettings:
    folder: Path
    recursive: bool = False


class SQLiteTaxInvoiceFolderStore:
    """Stores only local folder settings; never uploads or logs the folder path."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_invoice_folder_settings (
                        owner_id TEXT PRIMARY KEY,
                        folder TEXT NOT NULL,
                        recursive INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
        except (OSError, sqlite3.Error):
            raise TaxInvoiceFolderStoreError("Invoice folder settings are unavailable.") from None

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _owner(owner_id: str) -> str:
        if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 256:
            raise ValueError("invalid owner")
        return owner_id

    def get(self, *, owner_id: str) -> TaxInvoiceFolderSettings | None:
        owner_id = self._owner(owner_id)
        try:
            with self._lock, self._connect() as connection:
                row = connection.execute(
                    "SELECT folder, recursive FROM tax_invoice_folder_settings WHERE owner_id=?",
                    (owner_id,),
                ).fetchone()
            if row is None:
                return None
            return TaxInvoiceFolderSettings(Path(row["folder"]), bool(row["recursive"]))
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice folder settings are unavailable.") from None

    def save(self, *, owner_id: str, folder: Path, recursive: bool = False) -> TaxInvoiceFolderSettings:
        owner_id = self._owner(owner_id)
        if not isinstance(folder, Path):
            raise TypeError("folder must be a pathlib.Path")
        if not folder.is_absolute():
            raise ValueError("folder must be an absolute path")
        if not isinstance(recursive, bool):
            raise TypeError("recursive must be boolean")
        value = TaxInvoiceFolderSettings(folder, recursive)
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO tax_invoice_folder_settings(owner_id, folder, recursive, updated_at)
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(owner_id) DO UPDATE SET
                        folder=excluded.folder,
                        recursive=excluded.recursive,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (owner_id, str(folder), int(recursive)),
                )
            return value
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice folder settings could not be saved.") from None

    def clear(self, *, owner_id: str) -> None:
        owner_id = self._owner(owner_id)
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    "DELETE FROM tax_invoice_folder_settings WHERE owner_id=?",
                    (owner_id,),
                )
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice folder settings could not be cleared.") from None
