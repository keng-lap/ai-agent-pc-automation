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


@dataclass(frozen=True)
class TaxInvoiceDateFormatSettings:
    date_order: str = "auto"
    calendar: str = "auto"


@dataclass(frozen=True)
class TaxInvoiceCompanyIdentity:
    company_name: str
    tax_id: str
    branch_code: str
    branch_name: str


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
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_invoice_date_format_settings (
                        owner_id TEXT NOT NULL,
                        tax_id TEXT NOT NULL,
                        branch_code TEXT NOT NULL,
                        date_order TEXT NOT NULL DEFAULT 'auto',
                        calendar TEXT NOT NULL DEFAULT 'auto',
                        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (owner_id, tax_id, branch_code)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_invoice_company_identity (
                        owner_id TEXT PRIMARY KEY,
                        company_name TEXT NOT NULL,
                        tax_id TEXT NOT NULL,
                        branch_code TEXT NOT NULL,
                        branch_name TEXT NOT NULL,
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

    def get_company_identity(self, *, owner_id: str) -> TaxInvoiceCompanyIdentity | None:
        owner_id = self._owner(owner_id)
        try:
            with self._lock, self._connect() as connection:
                row = connection.execute(
                    """
                    SELECT company_name, tax_id, branch_code, branch_name
                    FROM tax_invoice_company_identity WHERE owner_id=?
                    """,
                    (owner_id,),
                ).fetchone()
            if row is None:
                return None
            return TaxInvoiceCompanyIdentity(
                company_name=row["company_name"],
                tax_id=row["tax_id"],
                branch_code=row["branch_code"],
                branch_name=row["branch_name"],
            )
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice company identity is unavailable.") from None

    def save_company_identity(
        self, *, owner_id: str, company_name: str, tax_id: str,
        branch_code: str, branch_name: str,
    ) -> TaxInvoiceCompanyIdentity:
        owner_id = self._owner(owner_id)
        values = (company_name, tax_id, branch_code, branch_name)
        if any(not isinstance(value, str) or (not value.strip() and index != 2) for index, value in enumerate(values)):
            raise ValueError("company identity fields must be non-empty")
        if len(company_name.strip()) > 200 or len(tax_id) != 13 or not tax_id.isdigit():
            raise ValueError("invalid company identity")
        checksum = sum(int(tax_id[index]) * (13 - index) for index in range(12))
        if (11 - checksum % 11) % 10 != int(tax_id[12]):
            raise ValueError("invalid company taxpayer ID check digit")
        if (branch_code and (len(branch_code) != 5 or not branch_code.isdigit())) or len(branch_name.strip()) > 80:
            raise ValueError("invalid company branch")
        identity = TaxInvoiceCompanyIdentity(
            company_name=company_name.strip(),
            tax_id=tax_id,
            branch_code=branch_code,
            branch_name=branch_name.strip(),
        )
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO tax_invoice_company_identity
                        (owner_id, company_name, tax_id, branch_code, branch_name, updated_at)
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(owner_id) DO UPDATE SET
                        company_name=excluded.company_name,
                        tax_id=excluded.tax_id,
                        branch_code=excluded.branch_code,
                        branch_name=excluded.branch_name,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (owner_id, identity.company_name, identity.tax_id,
                     identity.branch_code, identity.branch_name),
                )
            return identity
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice company identity could not be saved.") from None


    def get_date_format_settings(
        self, *, owner_id: str, tax_id: str, branch_code: str
    ) -> TaxInvoiceDateFormatSettings:
        owner_id = self._owner(owner_id)
        if not tax_id.isdigit() or len(tax_id) != 13 or (branch_code and (len(branch_code) != 5 or not branch_code.isdigit())):
            raise ValueError("invalid company scope")
        try:
            with self._lock, self._connect() as connection:
                row = connection.execute(
                    """SELECT date_order, calendar FROM tax_invoice_date_format_settings
                    WHERE owner_id=? AND tax_id=? AND branch_code=?""",
                    (owner_id, tax_id, branch_code),
                ).fetchone()
            return TaxInvoiceDateFormatSettings(
                date_order=row["date_order"] if row else "auto",
                calendar=row["calendar"] if row else "auto",
            )
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice date settings are unavailable.") from None

    def save_date_format_settings(
        self, *, owner_id: str, tax_id: str, branch_code: str,
        date_order: str, calendar: str,
    ) -> TaxInvoiceDateFormatSettings:
        owner_id = self._owner(owner_id)
        if not tax_id.isdigit() or len(tax_id) != 13 or (branch_code and (len(branch_code) != 5 or not branch_code.isdigit())):
            raise ValueError("invalid company scope")
        if date_order not in {"auto", "dmy", "mdy", "ymd"}:
            raise ValueError("invalid date order")
        if calendar not in {"auto", "be", "ce"}:
            raise ValueError("invalid calendar")
        value = TaxInvoiceDateFormatSettings(date_order, calendar)
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    """INSERT INTO tax_invoice_date_format_settings
                    (owner_id, tax_id, branch_code, date_order, calendar, updated_at)
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(owner_id, tax_id, branch_code) DO UPDATE SET
                    date_order=excluded.date_order, calendar=excluded.calendar,
                    updated_at=CURRENT_TIMESTAMP""",
                    (owner_id, tax_id, branch_code, date_order, calendar),
                )
            return value
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Invoice date settings could not be saved.") from None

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


    def clear_company_identity(self, *, owner_id: str) -> None:
        """Forget the saved company/branch selection while preserving source-folder settings."""
        owner_id = self._owner(owner_id)
        try:
            with self._lock, self._connect() as connection:
                connection.execute("DELETE FROM tax_invoice_company_identity WHERE owner_id=?", (owner_id,))
        except (sqlite3.Error, OSError):
            raise TaxInvoiceFolderStoreError("Saved company identity could not be cleared.") from None
