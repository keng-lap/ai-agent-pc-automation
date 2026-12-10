"""Durable, uninstall-only approval records, separate from Install state."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .platform_storage import (
    PlatformStorageUnavailable,
    create_platform_secure_storage,
)


def _sqlite_error_context(error: sqlite3.Error) -> str:
    """Return safe SQLite diagnostics without exposing SQL or filesystem details."""
    name = getattr(error, "sqlite_errorname", None)
    code = getattr(error, "sqlite_errorcode", None)
    if not isinstance(name, str) or not name.isascii() or not name.replace("_", "").isalnum():
        name = "SQLITE_ERROR"
    if type(code) is not int or code < 0:
        return f"sqlite_error={name}"
    return f"sqlite_error={name}; sqlite_errorcode={code}"


class UninstallApprovalStoreError(RuntimeError):
    """Base error for uninstall approval persistence."""


class UninstallApprovalConflict(UninstallApprovalStoreError):
    """An approval already exists, was consumed, or no longer matches."""


class UninstallApprovalExpired(UninstallApprovalStoreError):
    """The exact-action approval expired before consumption."""


def _timestamp(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("approval timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _job_row(connection: sqlite3.Connection, row: tuple) -> dict:
    columns = connection.execute("PRAGMA table_info(software_uninstall_jobs)").fetchall()
    return dict(zip((column[1] for column in columns), row, strict=True))


def _valid_hex(value: str, length: int) -> bool:
    return (
        isinstance(value, str)
        and len(value) == length
        and all(char in "0123456789abcdef" for char in value)
    )


class SQLiteSoftwareUninstallApprovalStore:
    """Append-only exact binding plus one-way ACTIVE-to-CONSUMED state."""

    def __init__(self, path: Path | str, *, clock=None, secure_storage=None) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_absolute():
            raise ValueError("uninstall approval-store path must be absolute")
        self._clock = clock or (lambda: datetime.now(UTC))
        self._secure_storage = secure_storage or create_platform_secure_storage()
        self._lock = threading.RLock()
        self._initialize()

    @contextmanager
    def _connection(self):
        try:
            with self._secure_storage.protect_database(self.path) as lease:
                connection = sqlite3.connect(
                    self.path,
                    timeout=5.0,
                    isolation_level=None,
                    check_same_thread=False,
                )
                try:
                    connection.execute("PRAGMA busy_timeout = 5000")
                    connection.execute("PRAGMA synchronous = FULL")
                    mode = connection.execute("PRAGMA journal_mode").fetchone()
                    if not mode or str(mode[0]).lower() != "wal":
                        raise UninstallApprovalStoreError("uninstall approval database is not in WAL mode")
                    lease.verify()
                    yield connection
                    lease.verify()
                finally:
                    connection.close()
        except PlatformStorageUnavailable:
            raise UninstallApprovalStoreError("uninstall approval storage is unavailable") from None

    def _initialize(self) -> None:
        try:
            with self._secure_storage.protect_database(self.path) as lease:
                connection = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
                try:
                    mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
                    if not mode or str(mode[0]).lower() != "wal":
                        raise UninstallApprovalStoreError("uninstall approval database could not enter WAL mode")
                    connection.executescript(
                        """
                        CREATE TABLE IF NOT EXISTS software_uninstall_approvals (
                            approval_id TEXT PRIMARY KEY CHECK(length(approval_id) = 32),
                            owner_id TEXT NOT NULL,
                            session_id TEXT NOT NULL,
                            plan_id TEXT NOT NULL CHECK(length(plan_id) = 32),
                            plan_digest TEXT NOT NULL CHECK(length(plan_digest) = 64),
                            action_digest TEXT NOT NULL CHECK(length(action_digest) = 64),
                            expires_at TEXT NOT NULL,
                            created_at TEXT NOT NULL,
                            state TEXT NOT NULL CHECK(state IN ('ACTIVE', 'CONSUMED', 'EXPIRED', 'REVOKED')),
                            UNIQUE(owner_id, plan_id)
                        );
                        CREATE TABLE IF NOT EXISTS software_uninstall_jobs (
                            reservation_id TEXT PRIMARY KEY CHECK(length(reservation_id) = 32),
                            owner_id TEXT NOT NULL,
                            plan_id TEXT NOT NULL UNIQUE CHECK(length(plan_id) = 32),
                            approval_id TEXT NOT NULL UNIQUE,
                            action_digest TEXT NOT NULL CHECK(length(action_digest) = 64),
                            binding_json TEXT NOT NULL,
                            state TEXT NOT NULL CHECK(state IN ('QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING', 'SUCCEEDED', 'FAILED', 'UNKNOWN')),
                            attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
                            result_code TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL,
                            worker_id TEXT,
                            lease_expires_at TEXT,
                            version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0)
                        );
                        CREATE TRIGGER IF NOT EXISTS uninstall_job_binding_immutable
                        BEFORE UPDATE OF reservation_id, owner_id, plan_id, approval_id, action_digest, binding_json, created_at
                        ON software_uninstall_jobs
                        BEGIN
                            SELECT RAISE(ABORT, 'uninstall job binding is immutable');
                        END;
                        CREATE TRIGGER IF NOT EXISTS uninstall_job_no_delete
                        BEFORE DELETE ON software_uninstall_jobs
                        BEGIN
                            SELECT RAISE(ABORT, 'uninstall jobs are append-only');
                        END;
                        CREATE TRIGGER IF NOT EXISTS uninstall_approval_payload_immutable
                        BEFORE UPDATE OF approval_id, owner_id, session_id, plan_id,
                            plan_digest, action_digest, expires_at, created_at
                        ON software_uninstall_approvals
                        BEGIN
                            SELECT RAISE(ABORT, 'uninstall approval binding is immutable');
                        END;
                        CREATE TRIGGER IF NOT EXISTS uninstall_approval_no_delete
                        BEFORE DELETE ON software_uninstall_approvals
                        BEGIN
                            SELECT RAISE(ABORT, 'uninstall approvals are append-only');
                        END;
                        """
                    )
                    columns = {
                        row[1] for row in connection.execute(
                            "PRAGMA table_info(software_uninstall_jobs)"
                        ).fetchall()
                    }
                    for name, definition in (
                        ("worker_id", "TEXT"),
                        ("lease_expires_at", "TEXT"),
                        ("version", "INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0)"),
                    ):
                        if name not in columns:
                            connection.execute(
                                f"ALTER TABLE software_uninstall_jobs ADD COLUMN {name} {definition}"
                            )
                    lease.verify()
                finally:
                    connection.close()
        except PlatformStorageUnavailable:
            raise UninstallApprovalStoreError("uninstall approval storage is unavailable") from None

    def create_approval(
        self,
        *,
        approval_id: str,
        owner_id: str,
        session_id: str,
        plan_id: str,
        plan_digest: str,
        action_digest: str,
        expires_at: datetime,
    ) -> None:
        if not _valid_hex(approval_id, 32) or not _valid_hex(plan_id, 32):
            raise ValueError("approval and plan identifiers must be lowercase hexadecimal")
        if not _valid_hex(plan_digest, 64) or not _valid_hex(action_digest, 64):
            raise ValueError("approval digests must be lowercase SHA-256")
        for value in (owner_id, session_id):
            if not isinstance(value, str) or not value or len(value) > 256 or value.strip() != value:
                raise ValueError("approval owner and session are required")
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None or expires_at <= now:
            raise UninstallApprovalExpired("uninstall approval expiry is not in the future")
        try:
            with self._lock, self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO software_uninstall_approvals (
                        approval_id, owner_id, session_id, plan_id, plan_digest,
                        action_digest, expires_at, created_at, state
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
                    """,
                    (
                        approval_id, owner_id, session_id, plan_id, plan_digest,
                        action_digest, _timestamp(expires_at), _timestamp(now),
                    ),
                )
        except sqlite3.IntegrityError:
            raise UninstallApprovalConflict("an uninstall approval already exists for this plan") from None
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall approval storage is unavailable") from None

    def has_active_approval(self, *, owner_id: str, plan_id: str, plan_digest: str, action_digest: str) -> bool:
        """Return whether this exact plan already owns a live approval challenge."""
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise UninstallApprovalStoreError("approval clock must return an aware timestamp")
        try:
            with self._lock, self._connection() as connection:
                row = connection.execute(
                    """
                    SELECT state, expires_at, plan_digest, action_digest
                    FROM software_uninstall_approvals
                    WHERE owner_id = ? AND plan_id = ?
                    """,
                    (owner_id, plan_id),
                ).fetchone()
                if row is None:
                    return False
                if row[0] == "ACTIVE" and _timestamp(now) >= row[1]:
                    connection.execute(
                        "UPDATE software_uninstall_approvals SET state = 'EXPIRED' WHERE owner_id = ? AND plan_id = ? AND state = 'ACTIVE'",
                        (owner_id, plan_id),
                    )
                    return False
                if row[0] == "ACTIVE":
                    if row[2] != plan_digest or row[3] != action_digest:
                        raise UninstallApprovalConflict("active approval binding differs from current plan")
                    return True
                if row[0] in {"CONSUMED", "REVOKED"}:
                    raise UninstallApprovalConflict("approval for this plan is no longer available")
                return False
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall approval storage is unavailable") from None

    def consume_and_enqueue(
        self,
        *,
        approval_id: str,
        owner_id: str,
        session_id: str,
        plan_id: str,
        plan_digest: str,
        action_digest: str,
        binding_json: str,
    ) -> str:
        """Atomically consume exact approval and reserve one inert uninstall job."""
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise UninstallApprovalStoreError("approval clock must return an aware timestamp")
        reservation_id = uuid.uuid4().hex
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    """SELECT state, expires_at FROM software_uninstall_approvals
                    WHERE approval_id = ? AND owner_id = ? AND session_id = ?
                      AND plan_id = ? AND plan_digest = ? AND action_digest = ?""",
                    (approval_id, owner_id, session_id, plan_id, plan_digest, action_digest),
                ).fetchone()
                if row is None or row[0] != "ACTIVE":
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall approval is missing or already consumed")
                if _timestamp(now) >= row[1]:
                    connection.execute(
                        "UPDATE software_uninstall_approvals SET state = 'EXPIRED' WHERE approval_id = ? AND state = 'ACTIVE'",
                        (approval_id,),
                    )
                    connection.commit()
                    raise UninstallApprovalExpired("uninstall approval expired")
                connection.execute(
                    "UPDATE software_uninstall_approvals SET state = 'CONSUMED' WHERE approval_id = ? AND state = 'ACTIVE'",
                    (approval_id,),
                )
                stamp = _timestamp(now)
                connection.execute(
                    """INSERT INTO software_uninstall_jobs (
                        reservation_id, owner_id, plan_id, approval_id, action_digest,
                        binding_json, state, attempts, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'QUEUED', 0, ?, ?)""",
                    (reservation_id, owner_id, plan_id, approval_id, action_digest, binding_json, stamp, stamp),
                )
                connection.commit()
                return reservation_id
        except sqlite3.IntegrityError:
            raise UninstallApprovalConflict("an uninstall job already exists for this plan") from None
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall job could not be durably queued") from None

    def get_job_for_plan(self, *, plan_id: str, owner_id: str) -> dict:
        """Return an owner-scoped job and its immutable binding for safe projection."""
        try:
            with self._lock, self._connection() as connection:
                row = connection.execute(
                    """SELECT reservation_id, plan_id, state, attempts, result_code,
                              created_at, updated_at, binding_json
                       FROM software_uninstall_jobs WHERE plan_id = ? AND owner_id = ?""",
                    (plan_id, owner_id),
                ).fetchone()
                if row is None:
                    raise UninstallApprovalConflict("uninstall job not found")
                keys = (
                    "reservation_id", "plan_id", "state", "attempts",
                    "result_code", "created_at", "updated_at", "binding_json",
                )
                return dict(zip(keys, row, strict=True))
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall job status is unavailable") from None

    def list_jobs(self, *, owner_id: str, limit: int = 50) -> list[dict]:
        """Return bounded owner-scoped jobs with binding for allowlisted projection."""
        if not isinstance(owner_id, str) or not owner_id or len(owner_id) > 256:
            raise ValueError("owner_id is invalid")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        try:
            with self._lock, self._connection() as connection:
                rows = connection.execute(
                    """SELECT reservation_id, plan_id, state, attempts, result_code,
                              created_at, updated_at, binding_json
                       FROM software_uninstall_jobs
                       WHERE owner_id = ?
                       ORDER BY created_at DESC, reservation_id DESC
                       LIMIT ?""",
                    (owner_id, limit),
                ).fetchall()
                keys = (
                    "reservation_id", "plan_id", "state", "attempts",
                    "result_code", "created_at", "updated_at", "binding_json",
                )
                return [dict(zip(keys, row, strict=True)) for row in rows]
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall job history is unavailable") from None

    def heartbeat_job(
        self, reservation_id: str, *, worker_id: str, lease_seconds: int = 120
    ) -> dict:
        """Extend a live worker lease; an expired lease can never be resurrected."""
        if not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 128:
            raise ValueError("worker_id is invalid")
        if type(lease_seconds) is not int or not 30 <= lease_seconds <= 900:
            raise ValueError("lease_seconds must be between 30 and 900")
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise UninstallApprovalStoreError("approval clock must return an aware timestamp")
        stamp = _timestamp(now)
        expiry = _timestamp(now + timedelta(seconds=lease_seconds))
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    """UPDATE software_uninstall_jobs
                       SET lease_expires_at = ?, version = version + 1, updated_at = ?
                       WHERE reservation_id = ? AND worker_id = ?
                         AND state IN ('CLAIMED', 'RUNNING', 'VERIFYING')
                         AND lease_expires_at IS NOT NULL AND lease_expires_at > ?""",
                    (expiry, stamp, reservation_id, worker_id, stamp),
                )
                if cursor.rowcount != 1:
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall worker lease is stale or expired")
                row = connection.execute(
                    "SELECT * FROM software_uninstall_jobs WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
                connection.commit()
                return _job_row(connection, row)
        except UninstallApprovalConflict:
            raise
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall worker lease could not be renewed") from None

    def claim_next_job(
        self, *, worker_id: str, lease_seconds: int = 120
    ) -> dict | None:
        """Atomically claim one queued uninstall; an expired lease becomes UNKNOWN."""
        if not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 128:
            raise ValueError("worker_id is invalid")
        if type(lease_seconds) is not int or not 30 <= lease_seconds <= 900:
            raise ValueError("lease_seconds must be between 30 and 900")
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise UninstallApprovalStoreError("approval clock must return an aware timestamp")
        stamp = _timestamp(now)
        expiry = _timestamp(now + timedelta(seconds=lease_seconds))
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """UPDATE software_uninstall_jobs
                    SET state='UNKNOWN', result_code='WORKER_LEASE_EXPIRED',
                        worker_id=NULL, lease_expires_at=NULL, version=version+1, updated_at=?
                    WHERE state IN ('CLAIMED','RUNNING','VERIFYING')
                      AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?""",
                    (stamp, stamp),
                )
                row = connection.execute(
                    """SELECT reservation_id FROM software_uninstall_jobs
                    WHERE state='QUEUED' AND attempts=0
                    ORDER BY created_at, reservation_id LIMIT 1"""
                ).fetchone()
                if row is None:
                    connection.commit()
                    return None
                connection.execute(
                    """UPDATE software_uninstall_jobs
                    SET state='CLAIMED', worker_id=?, lease_expires_at=?,
                        attempts=1, version=version+1, updated_at=?
                    WHERE reservation_id=? AND state='QUEUED' AND attempts=0""",
                    (worker_id, expiry, stamp, row[0]),
                )
                claimed = connection.execute(
                    "SELECT * FROM software_uninstall_jobs WHERE reservation_id=?",
                    (row[0],),
                ).fetchone()
                connection.commit()
                return _job_row(connection, claimed)
        except sqlite3.Error as exc:
            raise UninstallApprovalStoreError(
                f"uninstall job could not be claimed: {_sqlite_error_context(exc)}"
            ) from None

    def transition_job(
        self, reservation_id: str, *, worker_id: str, target: str,
        result_code: str | None = None,
    ) -> dict:
        """Move one claimed job forward while the worker's lease remains valid."""
        allowed = {
            "CLAIMED": {"RUNNING", "FAILED", "UNKNOWN"},
            "RUNNING": {"VERIFYING", "FAILED", "UNKNOWN"},
            "VERIFYING": {"SUCCEEDED", "FAILED", "UNKNOWN"},
        }
        if target not in {"RUNNING", "VERIFYING", "SUCCEEDED", "FAILED", "UNKNOWN"}:
            raise ValueError("invalid uninstall job state")
        if result_code is not None and (
            not isinstance(result_code, str) or not 1 <= len(result_code) <= 64
            or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for ch in result_code)
        ):
            raise ValueError("invalid uninstall result code")
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise UninstallApprovalStoreError("approval clock must return an aware timestamp")
        stamp = _timestamp(now)
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT state, worker_id, lease_expires_at FROM software_uninstall_jobs WHERE reservation_id=?",
                    (reservation_id,),
                ).fetchone()
                if row is None:
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall job not found")
                if row[1] != worker_id or row[2] is None or row[2] <= stamp:
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall worker lease is stale or expired")
                if target not in allowed.get(row[0], set()):
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall job transition is not allowed")
                terminal = target in {"SUCCEEDED", "FAILED", "UNKNOWN"}
                connection.execute(
                    """UPDATE software_uninstall_jobs
                    SET state=?, result_code=?, worker_id=?, lease_expires_at=?,
                        version=version+1, updated_at=? WHERE reservation_id=?""",
                    (target, result_code, None if terminal else worker_id,
                     None if terminal else row[2], stamp, reservation_id),
                )
                updated = connection.execute(
                    "SELECT * FROM software_uninstall_jobs WHERE reservation_id=?",
                    (reservation_id,),
                ).fetchone()
                connection.commit()
                return _job_row(connection, updated)
        except UninstallApprovalConflict:
            raise
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall job transition could not be persisted") from None

    def consume_approval(
        self,
        *,
        approval_id: str,
        owner_id: str,
        session_id: str,
        plan_id: str,
        plan_digest: str,
        action_digest: str,
    ) -> None:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise UninstallApprovalStoreError("approval clock must return an aware timestamp")
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    """
                    SELECT state, expires_at FROM software_uninstall_approvals
                    WHERE approval_id = ? AND owner_id = ? AND session_id = ?
                        AND plan_id = ? AND plan_digest = ? AND action_digest = ?
                    """,
                    (approval_id, owner_id, session_id, plan_id, plan_digest, action_digest),
                ).fetchone()
                if row is None or row[0] != "ACTIVE":
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall approval is missing or already consumed")
                if _timestamp(now) >= row[1]:
                    connection.execute(
                        "UPDATE software_uninstall_approvals SET state = 'EXPIRED' WHERE approval_id = ? AND state = 'ACTIVE'",
                        (approval_id,),
                    )
                    connection.commit()
                    raise UninstallApprovalExpired("uninstall approval expired")
                cursor = connection.execute(
                    """
                    UPDATE software_uninstall_approvals SET state = 'CONSUMED'
                    WHERE approval_id = ? AND state = 'ACTIVE'
                    """,
                    (approval_id,),
                )
                if cursor.rowcount != 1:
                    connection.rollback()
                    raise UninstallApprovalConflict("uninstall approval was concurrently consumed")
                connection.commit()
        except PlatformStorageUnavailable:
            raise UninstallApprovalStoreError("uninstall approval storage is unavailable") from None
