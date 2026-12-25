"""Protected local metadata ledger for restart-safe invoice intake.

Only document identity, relative-path observations and bounded attempt state are
persisted. Invoice bytes, OCR text and extracted field values never enter this DB.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .platform_storage import PlatformStorageUnavailable, create_platform_secure_storage

_SCHEMA_VERSION = 1
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TERMINAL = frozenset({"SUCCEEDED", "NEEDS_REVIEW", "FAILED", "UNKNOWN"})


class TaxInvoiceIntakeLedgerUnavailable(RuntimeError):
    """The local intake ledger is unavailable or cannot be trusted."""


class TaxInvoiceIntakeLedgerConflict(RuntimeError):
    """An intake attempt is stale or its lifecycle precondition conflicts."""


def _utc_text(value: datetime | None = None) -> str:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return current.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _validate_owner(owner_id: str) -> str:
    if (
        not isinstance(owner_id, str)
        or not owner_id
        or len(owner_id) > 256
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in owner_id)
    ):
        raise ValueError("owner identity is invalid")
    return owner_id


def _validate_digest(value: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError("content digest must be a lowercase SHA-256 value")
    return value


def _validate_relative_path(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 1024
        or value.startswith(("/", "\\\\"))
        or "\\\\" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in value)
    ):
        raise ValueError("relative source path is invalid")
    return value


def _validate_code(value: str) -> str:
    if not isinstance(value, str) or not _SAFE_CODE.fullmatch(value):
        raise ValueError("result code is invalid")
    return value


class SQLiteTaxInvoiceIntakeLedger:
    """Owner-scoped source identities and immutable extraction-attempt history."""

    def __init__(self, path: Path | str, *, clock=None, secure_storage=None) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_absolute():
            raise TaxInvoiceIntakeLedgerUnavailable("Intake ledger path must be absolute.")
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        try:
            self._secure_storage = secure_storage or create_platform_secure_storage()
        except PlatformStorageUnavailable:
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Intake ledger storage protection is unavailable."
            ) from None
        self._initialize()

    @contextmanager
    def _connection(self, *, require_wal: bool = True) -> Iterator[sqlite3.Connection]:
        try:
            with self._secure_storage.protect_database(self.path) as lease:
                connection = sqlite3.connect(
                    self.path, timeout=5.0, isolation_level=None, check_same_thread=False
                )
                try:
                    connection.row_factory = sqlite3.Row
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute("PRAGMA busy_timeout = 5000")
                    connection.execute("PRAGMA synchronous = FULL")
                    if require_wal:
                        mode = connection.execute("PRAGMA journal_mode").fetchone()
                        if not mode or str(mode[0]).lower() != "wal":
                            raise TaxInvoiceIntakeLedgerUnavailable(
                                "Intake ledger is not in the required WAL mode."
                            )
                    lease.verify()
                    yield connection
                    lease.verify()
                finally:
                    connection.close()
        except PlatformStorageUnavailable:
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Intake ledger storage protection is unavailable."
            ) from None

    def _initialize(self) -> None:
        try:
            with self._lock, self._connection(require_wal=False) as connection:
                mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
                if not mode or str(mode[0]).lower() != "wal":
                    raise TaxInvoiceIntakeLedgerUnavailable(
                        "Intake ledger could not enable WAL mode."
                    )
                integrity = connection.execute("PRAGMA integrity_check").fetchone()
                if not integrity or str(integrity[0]).lower() != "ok":
                    raise TaxInvoiceIntakeLedgerUnavailable(
                        "Intake ledger integrity check failed."
                    )
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version not in (0, _SCHEMA_VERSION):
                    raise TaxInvoiceIntakeLedgerUnavailable(
                        "Intake ledger schema version is unsupported."
                    )
                connection.executescript(
                    """
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS tax_source_documents (
                        source_id TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        content_sha256 TEXT NOT NULL CHECK(length(content_sha256) = 64),
                        created_at TEXT NOT NULL,
                        latest_attempt_id TEXT,
                        version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                        UNIQUE(owner_id, content_sha256)
                    );
                    CREATE TABLE IF NOT EXISTS tax_source_observations (
                        observation_id TEXT PRIMARY KEY,
                        source_id TEXT NOT NULL REFERENCES tax_source_documents(source_id),
                        relative_path TEXT NOT NULL,
                        first_seen_at TEXT NOT NULL,
                        last_seen_at TEXT NOT NULL,
                        UNIQUE(source_id, relative_path)
                    );
                    CREATE TABLE IF NOT EXISTS tax_extraction_attempts (
                        attempt_id TEXT PRIMARY KEY,
                        source_id TEXT NOT NULL REFERENCES tax_source_documents(source_id),
                        attempt_number INTEGER NOT NULL CHECK(attempt_number > 0),
                        state TEXT NOT NULL CHECK(state IN (
                            'RUNNING','SUCCEEDED','NEEDS_REVIEW','FAILED','UNKNOWN'
                        )),
                        started_at TEXT NOT NULL,
                        finished_at TEXT,
                        result_code TEXT,
                        UNIQUE(source_id, attempt_number)
                    );
                    CREATE INDEX IF NOT EXISTS idx_tax_observations_source
                        ON tax_source_observations(source_id);
                    CREATE INDEX IF NOT EXISTS idx_tax_attempts_source
                        ON tax_extraction_attempts(source_id, attempt_number DESC);
                    PRAGMA user_version = 1;
                    COMMIT;
                    """
                )
                # Any RUNNING attempt left by a prior process is ambiguous. Never
                # infer success from a process restart; require explicit reread.
                timestamp = _utc_text(self._clock())
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    UPDATE tax_extraction_attempts
                    SET state='UNKNOWN', finished_at=?, result_code='process_interrupted'
                    WHERE state='RUNNING'
                    """,
                    (timestamp,),
                )
                connection.commit()
        except TaxInvoiceIntakeLedgerUnavailable:
            raise
        except (OSError, sqlite3.Error, PlatformStorageUnavailable):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Intake ledger could not be initialized or recovered."
            ) from None

    def observe(
        self,
        *,
        owner_id: str,
        relative_path: str,
        content_sha256: str,
    ) -> dict[str, Any]:
        owner = _validate_owner(owner_id)
        relative = _validate_relative_path(relative_path)
        digest = _validate_digest(content_sha256)
        timestamp = _utc_text(self._clock())
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT source_id FROM tax_source_documents "
                    "WHERE owner_id=? AND content_sha256=?",
                    (owner, digest),
                ).fetchone()
                is_existing_content = row is not None
                if row is None:
                    source_id = uuid.uuid4().hex
                    connection.execute(
                        """
                        INSERT INTO tax_source_documents
                            (source_id, owner_id, content_sha256, created_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (source_id, owner, digest, timestamp),
                    )
                else:
                    source_id = str(row["source_id"])
                observation = connection.execute(
                    """
                    SELECT observation_id FROM tax_source_observations
                    WHERE source_id=? AND relative_path=?
                    """,
                    (source_id, relative),
                ).fetchone()
                if observation is None:
                    connection.execute(
                        """
                        INSERT INTO tax_source_observations
                            (observation_id, source_id, relative_path, first_seen_at, last_seen_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (uuid.uuid4().hex, source_id, relative, timestamp, timestamp),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE tax_source_observations SET last_seen_at=?
                        WHERE source_id=? AND relative_path=?
                        """,
                        (timestamp, source_id, relative),
                    )
                connection.commit()
                return {
                    "source_id": source_id,
                    "duplicate_content": is_existing_content,
                    "new_path": observation is None,
                }
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Source observation could not be persisted."
            ) from None

    def begin_attempt(self, *, owner_id: str, source_id: str) -> str:
        owner = _validate_owner(owner_id)
        if not isinstance(source_id, str) or not re.fullmatch(r"[0-9a-f]{32}", source_id):
            raise ValueError("source identity is invalid")
        attempt_id = uuid.uuid4().hex
        timestamp = _utc_text(self._clock())
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                source = connection.execute(
                    "SELECT source_id FROM tax_source_documents WHERE source_id=? AND owner_id=?",
                    (source_id, owner),
                ).fetchone()
                if source is None:
                    raise TaxInvoiceIntakeLedgerConflict("source document not found")
                # A newer explicit reread fences any worker still holding an
                # older attempt. Its eventual completion can no longer commit.
                connection.execute(
                    """
                    UPDATE tax_extraction_attempts
                    SET state='UNKNOWN', finished_at=?, result_code='superseded_attempt'
                    WHERE source_id=? AND state='RUNNING'
                    """,
                    (timestamp, source_id),
                )
                previous = connection.execute(
                    "SELECT COALESCE(MAX(attempt_number), 0) AS number "
                    "FROM tax_extraction_attempts WHERE source_id=?",
                    (source_id,),
                ).fetchone()
                number = int(previous["number"]) + 1
                connection.execute(
                    """
                    INSERT INTO tax_extraction_attempts
                        (attempt_id, source_id, attempt_number, state, started_at)
                    VALUES (?, ?, ?, 'RUNNING', ?)
                    """,
                    (attempt_id, source_id, number, timestamp),
                )
                connection.execute(
                    """
                    UPDATE tax_source_documents
                    SET latest_attempt_id=?, version=version+1
                    WHERE source_id=? AND owner_id=?
                    """,
                    (attempt_id, source_id, owner),
                )
                connection.commit()
                return attempt_id
        except TaxInvoiceIntakeLedgerConflict:
            raise
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Extraction attempt could not be started."
            ) from None

    def finish_attempt(
        self,
        attempt_id: str,
        *,
        owner_id: str,
        state: str,
        result_code: str,
    ) -> None:
        owner = _validate_owner(owner_id)
        if state not in _TERMINAL:
            raise ValueError("attempt terminal state is invalid")
        code = _validate_code(result_code)
        if not isinstance(attempt_id, str) or not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
            raise ValueError("attempt identity is invalid")
        timestamp = _utc_text(self._clock())
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    """
                    SELECT a.state, a.source_id, d.latest_attempt_id
                    FROM tax_extraction_attempts a
                    JOIN tax_source_documents d ON d.source_id=a.source_id
                    WHERE a.attempt_id=? AND d.owner_id=?
                    """,
                    (attempt_id, owner),
                ).fetchone()
                if row is None or row["state"] != "RUNNING" or row["latest_attempt_id"] != attempt_id:
                    raise TaxInvoiceIntakeLedgerConflict("attempt is stale or not active")
                connection.execute(
                    """
                    UPDATE tax_extraction_attempts
                    SET state=?, finished_at=?, result_code=?
                    WHERE attempt_id=? AND state='RUNNING'
                    """,
                    (state, timestamp, code, attempt_id),
                )
                connection.commit()
        except TaxInvoiceIntakeLedgerConflict:
            raise
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Extraction attempt result could not be persisted."
            ) from None

    def list_attempts(self, *, owner_id: str, content_sha256: str) -> list[dict[str, Any]]:
        owner = _validate_owner(owner_id)
        digest = _validate_digest(content_sha256)
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT a.attempt_id, a.attempt_number, a.state, a.started_at,
                           a.finished_at, a.result_code
                    FROM tax_extraction_attempts a
                    JOIN tax_source_documents d ON d.source_id=a.source_id
                    WHERE d.owner_id=? AND d.content_sha256=?
                    ORDER BY a.attempt_number
                    """,
                    (owner, digest),
                ).fetchall()
                return [dict(row) for row in rows]
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Extraction attempt history could not be read."
            ) from None
