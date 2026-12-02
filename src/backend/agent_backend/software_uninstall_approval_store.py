"""Durable, uninstall-only approval records, separate from Install state."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from agent_backend.platform_storage import (
    PlatformStorageUnavailable,
    create_platform_secure_storage,
)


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
        except (PlatformStorageUnavailable, sqlite3.Error):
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
                            updated_at TEXT NOT NULL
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
        try:
            with self._lock, self._connection() as connection:
                row = connection.execute(
                    """SELECT reservation_id, plan_id, state, attempts, result_code, created_at, updated_at
                    FROM software_uninstall_jobs WHERE plan_id = ? AND owner_id = ?""",
                    (plan_id, owner_id),
                ).fetchone()
                if row is None:
                    raise UninstallApprovalConflict("uninstall job not found")
                return dict(zip(("reservation_id", "plan_id", "state", "attempts", "result_code", "created_at", "updated_at"), row, strict=True))
        except sqlite3.Error:
            raise UninstallApprovalStoreError("uninstall job status is unavailable") from None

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
