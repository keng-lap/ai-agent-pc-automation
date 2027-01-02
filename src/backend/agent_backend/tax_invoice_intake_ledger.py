"""Protected local metadata ledger for restart-safe invoice intake.

Only document identity, folder/path checkpoints and bounded attempt state are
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

_SCHEMA_VERSION = 3
_ZERO_FOLDER_KEY = "0" * 64
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TERMINAL = frozenset({"SUCCEEDED", "NEEDS_REVIEW", "FAILED", "UNKNOWN"})


class TaxInvoiceIntakeLedgerUnavailable(RuntimeError):
    """The local intake ledger is unavailable or cannot be trusted."""


class TaxInvoiceIntakeLedgerConflict(RuntimeError):
    """An intake attempt or checkpoint precondition conflicts."""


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


def _validate_folder_key(value: str) -> str:
    return _validate_digest(value)


def _validate_fingerprint(file_size: int, mtime_ns: int, ctime_ns: int) -> tuple[int, int, int]:
    values = (file_size, mtime_ns, ctime_ns)
    if any(type(item) is not int or item < 0 for item in values):
        raise ValueError("file fingerprint values must be non-negative integers")
    return values


def _validate_code(value: str) -> str:
    if not isinstance(value, str) or not _SAFE_CODE.fullmatch(value):
        raise ValueError("result code is invalid")
    return value


class SQLiteTaxInvoiceIntakeLedger:
    """Owner-scoped source identities, durable folder checkpoints and attempt history."""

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
                if version not in (0, 1, 2, _SCHEMA_VERSION):
                    raise TaxInvoiceIntakeLedgerUnavailable(
                        "Intake ledger schema version is unsupported."
                    )
                if version in (2, _SCHEMA_VERSION):
                    required_columns = {
                        "tax_source_documents": {
                            "source_id", "owner_id", "content_sha256", "created_at",
                            "latest_attempt_id", "version",
                        },
                        "tax_source_observations": {
                            "observation_id", "source_id", "relative_path",
                            "first_seen_at", "last_seen_at",
                        },
                        "tax_extraction_attempts": {
                            "attempt_id", "source_id", "attempt_number", "state",
                            "started_at", "finished_at", "result_code", "folder_key",
                            "relative_path",
                        },
                        "tax_folder_checkpoints": {
                            "owner_id", "folder_key", "relative_path", "source_id",
                            "content_sha256", "file_size", "mtime_ns", "ctime_ns",
                            "state", "last_attempt_id", "updated_at",
                        },
                    }
                    if version == _SCHEMA_VERSION:
                        required_columns["tax_extraction_attempts"].update({
                            "import_id", "period_id", "company_id",
                        })
                        required_columns["tax_import_batches"] = {
                            "import_id", "owner_id", "created_at", "status",
                        }
                    for table_name, expected in required_columns.items():
                        actual = {
                            str(row["name"])
                            for row in connection.execute(
                                f"PRAGMA table_info({table_name})"
                            )
                        }
                        if not expected.issubset(actual):
                            raise TaxInvoiceIntakeLedgerUnavailable(
                                "Intake ledger schema is incomplete."
                            )

                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_source_documents (
                        source_id TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        content_sha256 TEXT NOT NULL CHECK(length(content_sha256) = 64),
                        created_at TEXT NOT NULL,
                        latest_attempt_id TEXT,
                        version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                        UNIQUE(owner_id, content_sha256)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_source_observations (
                        observation_id TEXT PRIMARY KEY,
                        source_id TEXT NOT NULL REFERENCES tax_source_documents(source_id),
                        relative_path TEXT NOT NULL,
                        first_seen_at TEXT NOT NULL,
                        last_seen_at TEXT NOT NULL,
                        UNIQUE(source_id, relative_path)
                    )
                    """
                )
                connection.execute(
                    """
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
                        folder_key TEXT,
                        relative_path TEXT,
                        UNIQUE(source_id, attempt_number)
                    )
                    """
                )
                attempt_columns = {
                    str(row["name"])
                    for row in connection.execute("PRAGMA table_info(tax_extraction_attempts)")
                }
                if "folder_key" not in attempt_columns:
                    connection.execute(
                        "ALTER TABLE tax_extraction_attempts ADD COLUMN folder_key TEXT"
                    )
                if "relative_path" not in attempt_columns:
                    connection.execute(
                        "ALTER TABLE tax_extraction_attempts ADD COLUMN relative_path TEXT"
                    )
                attempt_columns = {
                    str(row["name"])
                    for row in connection.execute("PRAGMA table_info(tax_extraction_attempts)")
                }
                for column in ("import_id", "period_id", "company_id"):
                    if column not in attempt_columns:
                        connection.execute(
                            f"ALTER TABLE tax_extraction_attempts ADD COLUMN {column} TEXT"
                        )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_import_batches (
                        import_id TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'RUNNING'
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_tax_attempts_import ON tax_extraction_attempts(import_id)"
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tax_folder_checkpoints (
                        owner_id TEXT NOT NULL,
                        folder_key TEXT NOT NULL CHECK(length(folder_key) = 64),
                        relative_path TEXT NOT NULL,
                        source_id TEXT NOT NULL REFERENCES tax_source_documents(source_id),
                        content_sha256 TEXT NOT NULL CHECK(length(content_sha256) = 64),
                        file_size INTEGER NOT NULL CHECK(file_size >= 0),
                        mtime_ns INTEGER NOT NULL CHECK(mtime_ns >= 0),
                        ctime_ns INTEGER NOT NULL CHECK(ctime_ns >= 0),
                        state TEXT NOT NULL CHECK(state IN (
                            'DISCOVERED','RUNNING','SUCCEEDED','NEEDS_REVIEW',
                            'FAILED','UNKNOWN','DUPLICATE','SKIPPED'
                        )),
                        last_attempt_id TEXT,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY(owner_id, folder_key, relative_path)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_tax_observations_source
                    ON tax_source_observations(source_id)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_tax_attempts_source
                    ON tax_extraction_attempts(source_id, attempt_number DESC)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_tax_checkpoints_digest
                    ON tax_folder_checkpoints(owner_id, content_sha256)
                    """
                )
                connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
                connection.commit()

                # An interrupted worker is ambiguous. Mark both the attempt and
                # its exact folder checkpoint UNKNOWN; never infer success.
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
                connection.execute(
                    """
                    UPDATE tax_folder_checkpoints
                    SET state='UNKNOWN', updated_at=?
                    WHERE last_attempt_id IN (
                        SELECT attempt_id FROM tax_extraction_attempts
                        WHERE state='UNKNOWN' AND result_code='process_interrupted'
                    )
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
        folder_key: str = _ZERO_FOLDER_KEY,
        file_size: int = 0,
        mtime_ns: int = 0,
        ctime_ns: int = 0,
    ) -> dict[str, Any]:
        owner = _validate_owner(owner_id)
        relative = _validate_relative_path(relative_path)
        digest = _validate_digest(content_sha256)
        folder = _validate_folder_key(folder_key)
        fingerprint = _validate_fingerprint(file_size, mtime_ns, ctime_ns)
        timestamp = _utc_text(self._clock())
        # The folder key is a one-way hash of the canonical selected folder.
        # Prefixing it keeps the legacy observation table folder-scoped too.
        observation_key = f"{folder}/{relative}"
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT source_id, latest_attempt_id FROM tax_source_documents "
                    "WHERE owner_id=? AND content_sha256=?",
                    (owner, digest),
                ).fetchone()
                is_existing_content = row is not None
                latest_attempt_state = None
                if row is not None and row["latest_attempt_id"] is not None:
                    latest_attempt = connection.execute(
                        "SELECT state FROM tax_extraction_attempts WHERE attempt_id=?",
                        (row["latest_attempt_id"],),
                    ).fetchone()
                    latest_attempt_state = str(latest_attempt["state"]) if latest_attempt else None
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
                    (source_id, observation_key),
                ).fetchone()
                if observation is None:
                    # Migrate a v1 observation whose folder root was not yet
                    # part of its key. Preserve it under the hashed folder key.
                    legacy = connection.execute(
                        """
                        SELECT observation_id FROM tax_source_observations
                        WHERE source_id=? AND relative_path=?
                        """,
                        (source_id, relative),
                    ).fetchone()
                    if legacy is not None:
                        connection.execute(
                            """
                            UPDATE tax_source_observations SET relative_path=?
                            WHERE observation_id=?
                            """,
                            (observation_key, legacy["observation_id"]),
                        )
                        observation = legacy
                if observation is None:
                    connection.execute(
                        """
                        INSERT INTO tax_source_observations
                            (observation_id, source_id, relative_path, first_seen_at, last_seen_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (uuid.uuid4().hex, source_id, observation_key, timestamp, timestamp),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE tax_source_observations SET last_seen_at=?
                        WHERE source_id=? AND relative_path=?
                        """,
                        (timestamp, source_id, observation_key),
                    )

                checkpoint = connection.execute(
                    """
                    SELECT content_sha256, state FROM tax_folder_checkpoints
                    WHERE owner_id=? AND folder_key=? AND relative_path=?
                    """,
                    (owner, folder, relative),
                ).fetchone()
                same_path_content = checkpoint is not None and checkpoint["content_sha256"] == digest
                if same_path_content:
                    connection.execute(
                        """
                        UPDATE tax_folder_checkpoints
                        SET file_size=?, mtime_ns=?, ctime_ns=?, updated_at=?
                        WHERE owner_id=? AND folder_key=? AND relative_path=?
                        """,
                        (*fingerprint, timestamp, owner, folder, relative),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO tax_folder_checkpoints (
                            owner_id, folder_key, relative_path, source_id, content_sha256,
                            file_size, mtime_ns, ctime_ns, state, last_attempt_id, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'DISCOVERED', NULL, ?)
                        ON CONFLICT(owner_id, folder_key, relative_path) DO UPDATE SET
                            source_id=excluded.source_id,
                            content_sha256=excluded.content_sha256,
                            file_size=excluded.file_size,
                            mtime_ns=excluded.mtime_ns,
                            ctime_ns=excluded.ctime_ns,
                            state='DISCOVERED',
                            last_attempt_id=NULL,
                            updated_at=excluded.updated_at
                        """,
                        (owner, folder, relative, source_id, digest, *fingerprint, timestamp),
                    )
                connection.commit()
                return {
                    "source_id": source_id,
                    "duplicate_content": is_existing_content,
                    "new_path": observation is None,
                    "same_path_content": same_path_content,
                    "checkpoint_state": str(checkpoint["state"]) if same_path_content else "DISCOVERED",
                    "latest_attempt_state": latest_attempt_state,
                }
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Source observation could not be persisted."
            ) from None

    def should_process(
        self,
        *,
        owner_id: str,
        folder_key: str,
        relative_path: str,
        content_sha256: str,
        force_reread: bool = False,
    ) -> bool:
        owner = _validate_owner(owner_id)
        folder = _validate_folder_key(folder_key)
        relative = _validate_relative_path(relative_path)
        digest = _validate_digest(content_sha256)
        if type(force_reread) is not bool:
            raise ValueError("force_reread must be boolean")
        if force_reread:
            return True
        try:
            with self._connection() as connection:
                row = connection.execute(
                    """
                    SELECT source_id, content_sha256, state FROM tax_folder_checkpoints
                    WHERE owner_id=? AND folder_key=? AND relative_path=?
                    """,
                    (owner, folder, relative),
                ).fetchone()
                if row is None or row["content_sha256"] != digest:
                    return True
                checkpoint_state = str(row["state"])
                if checkpoint_state not in {"DISCOVERED", "UNKNOWN"}:
                    return False
                latest = connection.execute(
                    """
                    SELECT state FROM tax_extraction_attempts
                    WHERE source_id=? ORDER BY attempt_number DESC LIMIT 1
                    """,
                    (row["source_id"],),
                ).fetchone()
                if latest is None:
                    return True
                return str(latest["state"]) == "UNKNOWN"
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Folder checkpoint could not be read."
            ) from None

    def get_checkpoint(
        self, *, owner_id: str, folder_key: str, relative_path: str
    ) -> dict[str, Any] | None:
        owner = _validate_owner(owner_id)
        folder = _validate_folder_key(folder_key)
        relative = _validate_relative_path(relative_path)
        try:
            with self._connection() as connection:
                row = connection.execute(
                    """
                    SELECT source_id, content_sha256, file_size, mtime_ns, ctime_ns,
                           state, last_attempt_id, updated_at
                    FROM tax_folder_checkpoints
                    WHERE owner_id=? AND folder_key=? AND relative_path=?
                    """,
                    (owner, folder, relative),
                ).fetchone()
                return dict(row) if row is not None else None
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Folder checkpoint could not be read."
            ) from None

    def set_checkpoint_state(
        self,
        *,
        owner_id: str,
        folder_key: str,
        relative_path: str,
        state: str,
    ) -> None:
        owner = _validate_owner(owner_id)
        folder = _validate_folder_key(folder_key)
        relative = _validate_relative_path(relative_path)
        if state not in {"DUPLICATE", "SKIPPED"}:
            raise ValueError("checkpoint state is invalid")
        timestamp = _utc_text(self._clock())
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                updated = connection.execute(
                    """
                    UPDATE tax_folder_checkpoints
                    SET state=?, last_attempt_id=NULL, updated_at=?
                    WHERE owner_id=? AND folder_key=? AND relative_path=?
                      AND state IN ('DISCOVERED','UNKNOWN')
                    """,
                    (state, timestamp, owner, folder, relative),
                )
                if updated.rowcount != 1:
                    existing = connection.execute(
                        """
                        SELECT 1 FROM tax_folder_checkpoints
                        WHERE owner_id=? AND folder_key=? AND relative_path=?
                        """,
                        (owner, folder, relative),
                    ).fetchone()
                    if existing is None:
                        raise TaxInvoiceIntakeLedgerConflict("folder checkpoint not found")
                connection.commit()
        except TaxInvoiceIntakeLedgerConflict:
            raise
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Folder checkpoint could not be updated."
            ) from None

    def begin_attempt(
        self,
        *,
        owner_id: str,
        source_id: str,
        folder_key: str | None = None,
        relative_path: str | None = None,
        force_reread: bool = False,
        import_id: str | None = None,
    ) -> str:
        owner = _validate_owner(owner_id)
        if import_id is not None and not re.fullmatch(r"[0-9a-f]{32}", import_id):
            raise ValueError("import identity is invalid")
        if not isinstance(source_id, str) or not re.fullmatch(r"[0-9a-f]{32}", source_id):
            raise ValueError("source identity is invalid")
        if (folder_key is None) != (relative_path is None):
            raise ValueError("folder key and relative path must be supplied together")
        folder = _validate_folder_key(folder_key) if folder_key is not None else None
        relative = _validate_relative_path(relative_path) if relative_path is not None else None
        if type(force_reread) is not bool:
            raise ValueError("force_reread must be boolean")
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
                active = connection.execute(
                    """
                    SELECT attempt_id FROM tax_extraction_attempts
                    WHERE source_id=? AND state='RUNNING'
                    """,
                    (source_id,),
                ).fetchone()
                if active is not None and not force_reread:
                    raise TaxInvoiceIntakeLedgerConflict("source already has an active attempt")
                # An explicitly requested reread fences any prior worker.
                if active is not None:
                    connection.execute(
                        """
                        UPDATE tax_extraction_attempts
                        SET state='UNKNOWN', finished_at=?, result_code='superseded_attempt'
                        WHERE source_id=? AND state='RUNNING'
                        """,
                        (timestamp, source_id),
                    )
                connection.execute(
                    """
                    UPDATE tax_folder_checkpoints
                    SET state='UNKNOWN', updated_at=?
                    WHERE last_attempt_id IN (
                        SELECT attempt_id FROM tax_extraction_attempts
                        WHERE source_id=? AND result_code='superseded_attempt'
                    )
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
                        (attempt_id, source_id, attempt_number, state, started_at,
                         folder_key, relative_path, import_id)
                    VALUES (?, ?, ?, 'RUNNING', ?, ?, ?, ?)
                    """,
                    (attempt_id, source_id, number, timestamp, folder, relative, import_id),
                )
                connection.execute(
                    """
                    UPDATE tax_source_documents
                    SET latest_attempt_id=?, version=version+1
                    WHERE source_id=? AND owner_id=?
                    """,
                    (attempt_id, source_id, owner),
                )
                if folder is not None and relative is not None:
                    updated = connection.execute(
                        """
                        UPDATE tax_folder_checkpoints
                        SET state='RUNNING', last_attempt_id=?, updated_at=?
                        WHERE owner_id=? AND folder_key=? AND relative_path=? AND source_id=?
                        """,
                        (attempt_id, timestamp, owner, folder, relative, source_id),
                    )
                    if updated.rowcount != 1:
                        raise TaxInvoiceIntakeLedgerConflict(
                            "folder checkpoint is stale or unavailable"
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
                    SELECT a.state, a.source_id, a.folder_key, a.relative_path,
                           d.latest_attempt_id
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
                if row["folder_key"] is not None and row["relative_path"] is not None:
                    connection.execute(
                        """
                        UPDATE tax_folder_checkpoints
                        SET state=?, updated_at=?
                        WHERE owner_id=? AND folder_key=? AND relative_path=?
                          AND last_attempt_id=? AND source_id=?
                        """,
                        (
                            state, timestamp, owner, row["folder_key"], row["relative_path"],
                            attempt_id, row["source_id"],
                        ),
                    )
                    # If the path now points at different bytes, preserve this
                    # attempt's result but never overwrite the newer checkpoint.
                connection.commit()
        except TaxInvoiceIntakeLedgerConflict:
            raise
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Extraction attempt result could not be persisted."
            ) from None

    def get_folder_cursor(
        self, *, owner_id: str, folder_key: str
    ) -> dict[str, tuple[int, int, int, str]]:
        """Load only terminal per-file checkpoints for a restart-safe watch cursor.

        UNKNOWN, RUNNING and DISCOVERED rows are deliberately excluded so the
        scanner will read and reconcile them instead of skipping interrupted work.
        """
        owner = _validate_owner(owner_id)
        folder = _validate_folder_key(folder_key)
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT relative_path, file_size, mtime_ns, ctime_ns, content_sha256
                    FROM tax_folder_checkpoints
                    WHERE owner_id=? AND folder_key=?
                      AND state IN (
                          'SUCCEEDED','NEEDS_REVIEW','FAILED','DUPLICATE','SKIPPED'
                      )
                    """,
                    (owner, folder),
                ).fetchall()
                return {
                    str(row["relative_path"]): (
                        int(row["file_size"]),
                        int(row["mtime_ns"]),
                        int(row["ctime_ns"]),
                        str(row["content_sha256"]),
                    )
                    for row in rows
                }
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable(
                "Folder cursor could not be read."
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



    def create_import_batch(self, *, owner_id: str) -> str:
        owner = _validate_owner(owner_id)
        import_id = uuid.uuid4().hex
        try:
            with self._lock, self._connection() as connection:
                connection.execute(
                    "INSERT INTO tax_import_batches(import_id, owner_id, created_at, status) VALUES (?, ?, ?, 'RUNNING')",
                    (import_id, owner, _utc_text(self._clock())),
                )
            return import_id
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Import batch could not be created.") from None

    def set_attempt_scope(self, *, owner_id: str, attempt_id: str,
                          period_id: str | None = None, company_id: str | None = None) -> None:
        owner = _validate_owner(owner_id)
        if period_id is not None and not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", period_id):
            raise ValueError("tax period is invalid")
        if company_id is not None and not re.fullmatch(r"[0-9a-f]{32}", company_id):
            raise ValueError("company identity is invalid")
        try:
            with self._lock, self._connection() as connection:
                connection.execute(
                    """UPDATE tax_extraction_attempts SET period_id=?, company_id=?
                       WHERE attempt_id=? AND source_id IN
                       (SELECT source_id FROM tax_source_documents WHERE owner_id=?)""",
                    (period_id, company_id, attempt_id, owner),
                )
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Import scope could not be saved.") from None


    def assign_company_to_unassigned(
        self, *, owner_id: str, company_id: str, attempt_ids: list[str],
    ) -> int:
        owner = _validate_owner(owner_id)
        if not re.fullmatch(r"[0-9a-f]{32}", company_id or ""):
            raise ValueError("company identity is invalid")
        ids = list(dict.fromkeys(attempt_ids))
        if any(not re.fullmatch(r"[0-9a-f]{32}", item) for item in ids):
            raise ValueError("attempt identity is invalid")
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        try:
            with self._lock, self._connection() as connection:
                result = connection.execute(
                    f"""UPDATE tax_extraction_attempts SET company_id=?
                       WHERE attempt_id IN ({marks}) AND source_id IN
                       (SELECT source_id FROM tax_source_documents WHERE owner_id=?)""",
                    [company_id, *ids, owner],
                )
                return int(result.rowcount)
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Company scope could not be assigned.") from None

    def list_cleanup_scopes(self, *, owner_id: str) -> dict[str, list[dict[str, Any]]]:
        owner = _validate_owner(owner_id)
        try:
            with self._connection() as connection:
                imports = connection.execute(
                    """SELECT b.import_id, b.created_at, COUNT(a.attempt_id) AS documents
                       FROM tax_import_batches b LEFT JOIN tax_extraction_attempts a ON a.import_id=b.import_id
                       WHERE b.owner_id=? GROUP BY b.import_id ORDER BY b.created_at DESC""", (owner,)
                ).fetchall()
                periods = connection.execute(
                    """SELECT period_id, COUNT(*) AS documents FROM tax_extraction_attempts a
                       JOIN tax_source_documents d ON d.source_id=a.source_id
                       WHERE d.owner_id=? AND period_id IS NOT NULL GROUP BY period_id ORDER BY period_id DESC""",
                    (owner,),
                ).fetchall()
                companies = connection.execute(
                    """SELECT company_id, COUNT(*) AS documents FROM tax_extraction_attempts a
                       JOIN tax_source_documents d ON d.source_id=a.source_id
                       WHERE d.owner_id=? AND company_id IS NOT NULL GROUP BY company_id""", (owner,)
                ).fetchall()
                unassigned = connection.execute(
                    """SELECT COUNT(*) AS documents FROM tax_extraction_attempts a
                       JOIN tax_source_documents d ON d.source_id=a.source_id
                       WHERE d.owner_id=? AND a.import_id IS NULL""",
                    (owner,),
                ).fetchone()
            return {"imports": [dict(row) for row in imports],
                    "periods": [dict(row) for row in periods],
                    "companies": [dict(row) for row in companies],
                    "unassigned": [{"scope_id": "legacy", "documents": int(unassigned["documents"])}]
                    if int(unassigned["documents"]) else []}
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Cleanup scopes could not be listed.") from None

    def resolve_cleanup_attempts(self, *, owner_id: str, scope_type: str, scope_id: str) -> list[str]:
        owner = _validate_owner(owner_id)
        columns = {"import": "a.import_id", "period": "a.period_id", "company": "a.company_id"}
        if scope_type == "unassigned":
            if scope_id != "legacy":
                raise ValueError("cleanup scope is invalid")
        elif scope_type not in columns or not isinstance(scope_id, str) or not scope_id:
            raise ValueError("cleanup scope is invalid")
        if scope_type == "import" and not re.fullmatch(r"[0-9a-f]{32}", scope_id):
            raise ValueError("import identity is invalid")
        if scope_type == "period" and not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", scope_id):
            raise ValueError("tax period is invalid")
        if scope_type == "company" and not re.fullmatch(r"[0-9a-f]{32}", scope_id):
            raise ValueError("company identity is invalid")
        try:
            with self._connection() as connection:
                if scope_type == "unassigned":
                    rows = connection.execute(
                        """SELECT a.attempt_id FROM tax_extraction_attempts a
                           JOIN tax_source_documents d ON d.source_id=a.source_id
                           WHERE d.owner_id=? AND a.import_id IS NULL""",
                        (owner,),
                    ).fetchall()
                else:
                    rows = connection.execute(
                        f"""SELECT a.attempt_id FROM tax_extraction_attempts a
                            JOIN tax_source_documents d ON d.source_id=a.source_id
                            WHERE d.owner_id=? AND {columns[scope_type]}=?""", (owner, scope_id)
                    ).fetchall()
            return [str(row["attempt_id"]) for row in rows]
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Cleanup scope could not be resolved.") from None

    def delete_scoped_attempts(self, *, owner_id: str, attempt_ids: list[str]) -> dict[str, int]:
        owner = _validate_owner(owner_id)
        ids = list(dict.fromkeys(attempt_ids))
        if any(not re.fullmatch(r"[0-9a-f]{32}", item) for item in ids):
            raise ValueError("attempt identity is invalid")
        if not ids:
            return {"attempts": 0, "sources": 0, "observations": 0}
        marks = ",".join("?" for _ in ids)
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                owned = connection.execute(
                    f"""SELECT a.attempt_id, a.source_id FROM tax_extraction_attempts a
                        JOIN tax_source_documents d ON d.source_id=a.source_id
                        WHERE d.owner_id=? AND a.attempt_id IN ({marks})""", [owner, *ids]
                ).fetchall()
                valid_ids = [str(row["attempt_id"]) for row in owned]
                source_ids = list({str(row["source_id"]) for row in owned})
                if valid_ids:
                    valid_marks = ",".join("?" for _ in valid_ids)
                    connection.execute(
                        f"DELETE FROM tax_extraction_attempts WHERE attempt_id IN ({valid_marks})", valid_ids
                    )
                    connection.execute(
                        f"DELETE FROM tax_folder_checkpoints WHERE owner_id=? AND last_attempt_id IN ({valid_marks})",
                        [owner, *valid_ids],
                    )
                removed_sources = removed_observations = 0
                for source_id in source_ids:
                    remaining = connection.execute(
                        "SELECT COUNT(*) FROM tax_extraction_attempts WHERE source_id=?", (source_id,)
                    ).fetchone()[0]
                    if not remaining:
                        connection.execute(
                            "DELETE FROM tax_folder_checkpoints WHERE owner_id=? AND source_id=?",
                            (owner, source_id),
                        )
                        removed_observations += connection.execute(
                            "DELETE FROM tax_source_observations WHERE source_id=?", (source_id,)
                        ).rowcount
                        removed_sources += connection.execute(
                            "DELETE FROM tax_source_documents WHERE source_id=? AND owner_id=?", (source_id, owner)
                        ).rowcount
                    else:
                        latest = connection.execute(
                            "SELECT attempt_id FROM tax_extraction_attempts WHERE source_id=? ORDER BY attempt_number DESC LIMIT 1",
                            (source_id,),
                        ).fetchone()
                        connection.execute(
                            "UPDATE tax_source_documents SET latest_attempt_id=? WHERE source_id=? AND owner_id=?",
                            (latest["attempt_id"] if latest else None, source_id, owner),
                        )
                connection.execute(
                    """DELETE FROM tax_import_batches WHERE owner_id=?
                       AND import_id NOT IN (
                           SELECT DISTINCT import_id FROM tax_extraction_attempts
                           WHERE import_id IS NOT NULL
                       )""",
                    (owner,),
                )
                connection.commit()
                return {"attempts": len(valid_ids), "sources": removed_sources,
                        "observations": removed_observations}
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Scoped imported data could not be deleted safely.") from None

    def clear_owner_data(self, *, owner_id: str) -> dict[str, int]:
        """Remove all imported source identities, observations, attempts and checkpoints for one owner."""
        owner = _validate_owner(owner_id)
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                source_ids = [str(row["source_id"]) for row in connection.execute(
                    "SELECT source_id FROM tax_source_documents WHERE owner_id=?", (owner,)
                ).fetchall()]
                if source_ids:
                    placeholders = ",".join("?" for _ in source_ids)
                    attempts = connection.execute(
                        f"SELECT COUNT(*) AS n FROM tax_extraction_attempts WHERE source_id IN ({placeholders})",
                        source_ids,
                    ).fetchone()["n"]
                    observations = connection.execute(
                        f"SELECT COUNT(*) AS n FROM tax_source_observations WHERE source_id IN ({placeholders})",
                        source_ids,
                    ).fetchone()["n"]
                    connection.execute("DELETE FROM tax_folder_checkpoints WHERE owner_id=?", (owner,))
                    connection.execute(
                        f"DELETE FROM tax_extraction_attempts WHERE source_id IN ({placeholders})", source_ids
                    )
                    connection.execute(
                        f"DELETE FROM tax_source_observations WHERE source_id IN ({placeholders})", source_ids
                    )
                    connection.execute("DELETE FROM tax_source_documents WHERE owner_id=?", (owner,))
                else:
                    attempts = observations = 0
                    connection.execute("DELETE FROM tax_folder_checkpoints WHERE owner_id=?", (owner,))
                connection.commit()
                return {"sources": len(source_ids), "attempts": int(attempts), "observations": int(observations)}
        except (sqlite3.Error, OSError):
            raise TaxInvoiceIntakeLedgerUnavailable("Imported intake data could not be cleared safely.") from None
