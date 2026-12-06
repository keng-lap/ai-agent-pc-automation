"""Immutable multi-package bundle approval domain and protected SQLite store (P6-612-F4)."""

from __future__ import annotations

import hashlib
import heapq
import json
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .platform_storage import PlatformStorageUnavailable, create_platform_secure_storage

MIN_BUNDLE_ITEMS = 1
MAX_BUNDLE_ITEMS = 20
MAX_ACTIVE_BUNDLES = 64
BUNDLE_APPROVAL_TTL = timedelta(minutes=2)
MAX_STORED_BUNDLES = 512
_DIGEST = r"^[0-9a-f]{64}$"
_ID = r"^[0-9a-f]{32}$"


class BundleError(RuntimeError):
    """Base error for a rejected or unavailable bundle operation."""


class BundleConflict(BundleError):
    """The bundle or one of its child plans conflicts with existing state."""


class BundleNotFound(BundleError):
    """The owner-scoped bundle does not exist."""


class BundleUnavailable(BundleError):
    """Protected bundle storage is unavailable or cannot be trusted."""


class BundleItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    plan_id: str = Field(pattern=_ID)
    depends_on: tuple[str, ...] = Field(default=(), max_length=19)

    @field_validator("depends_on", mode="before")
    @classmethod
    def accept_json_dependency_arrays(cls, value):
        # FastAPI validates decoded JSON as Python objects; strict tuple fields
        # otherwise reject the JSON arrays sent by the browser.
        return tuple(value) if isinstance(value, list) else value

    @field_validator("depends_on")
    @classmethod
    def unique_dependencies(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("duplicate dependency")
        return value


class BundleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: tuple[BundleItemRequest, ...] = Field(min_length=MIN_BUNDLE_ITEMS, max_length=MAX_BUNDLE_ITEMS)

    @field_validator("items", mode="before")
    @classmethod
    def accept_json_item_arrays(cls, value):
        # Keep strict validation for every item field while accepting the JSON
        # array representation produced by the frontend HTTP client.
        return tuple(value) if isinstance(value, list) else value


class BundleItemBinding(BaseModel):
    """Backend-resolved exact child plan and evidence; never accepted from the browser."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    item_id: str = Field(pattern=_ID)
    plan_id: str = Field(pattern=_ID)
    plan_digest: str = Field(pattern=_DIGEST)
    evidence_id: str = Field(pattern=_ID)
    approval_digest: str = Field(pattern=_DIGEST)
    binding_json: str = Field(min_length=2, max_length=16384)
    package_source: Literal["winget"]
    package_id: str = Field(min_length=1, max_length=160)
    package_name: str = Field(min_length=1, max_length=200)
    publisher: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=80)
    architecture: Literal["x86", "x64", "arm64"]
    scope: Literal["user", "machine"]
    evidence_expires_at: datetime
    depends_on: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_time(self) -> BundleItemBinding:
        if self.evidence_expires_at.tzinfo is None or self.evidence_expires_at.utcoffset() is None:
            raise ValueError("evidence expiry must be timezone-aware")
        if self.evidence_expires_at.utcoffset() != timedelta(0):
            raise ValueError("evidence expiry must be UTC")
        return self


@dataclass(frozen=True, slots=True)
class BundleRecord:
    bundle_id: str
    owner_id: str
    session_digest: str
    bundle_digest: str
    challenge_id: str
    state: str
    items_json: str
    topological_order_json: str
    created_at: str
    expires_at: str
    approved_at: str | None
    version: int


def owner_digest(owner_id: str) -> str:
    if not isinstance(owner_id, str) or not 1 <= len(owner_id) <= 256:
        raise ValueError("invalid owner")
    return hashlib.sha256(owner_id.encode("utf-8")).hexdigest()


def session_digest(session_id: str) -> str:
    if not isinstance(session_id, str) or not 1 <= len(session_id) <= 128:
        raise ValueError("invalid session")
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def validate_dependency_order(items: tuple[BundleItemBinding, ...]) -> tuple[str, ...]:
    """Validate a same-bundle DAG and return deterministic Kahn topological order."""
    if not MIN_BUNDLE_ITEMS <= len(items) <= MAX_BUNDLE_ITEMS:
        raise ValueError("bundle item count is outside the supported range")
    by_id = {item.item_id: item for item in items}
    if len(by_id) != len(items):
        raise ValueError("duplicate bundle item")
    plan_ids = [item.plan_id for item in items]
    if len(plan_ids) != len(set(plan_ids)):
        raise ValueError("duplicate child plan")
    indegree = {item_id: 0 for item_id in by_id}
    outgoing: dict[str, list[str]] = {item_id: [] for item_id in by_id}
    for item in items:
        if len(item.depends_on) != len(set(item.depends_on)):
            raise ValueError("duplicate dependency")
        for dependency in item.depends_on:
            if dependency == item.item_id or dependency not in by_id:
                raise ValueError("dependency is missing or self-referential")
            outgoing[dependency].append(item.item_id)
            indegree[item.item_id] += 1
    ordinal = {item.item_id: index for index, item in enumerate(items)}
    ready = [(ordinal[item_id], item_id) for item_id, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        _index, item_id = heapq.heappop(ready)
        ordered.append(item_id)
        for child_id in sorted(outgoing[item_id], key=lambda value: (ordinal[value], value)):
            indegree[child_id] -= 1
            if indegree[child_id] == 0:
                heapq.heappush(ready, (ordinal[child_id], child_id))
    if len(ordered) != len(items):
        raise ValueError("dependency graph contains a cycle")
    return tuple(ordered)


def canonical_bundle_digest(
    *,
    bundle_id: str,
    owner_hash: str,
    session_hash: str,
    created_at: datetime,
    expires_at: datetime,
    items: tuple[BundleItemBinding, ...],
    topological_order: tuple[str, ...],
) -> str:
    if not re_fullmatch(_ID, bundle_id) or not re_fullmatch(_DIGEST, owner_hash) or not re_fullmatch(_DIGEST, session_hash):
        raise ValueError("invalid bundle digest identity")
    payload = {
        "schema_version": "p6-612-bundle-v1",
        "action": "software.install.bundle",
        "bundle_id": bundle_id,
        "owner_digest": owner_hash,
        "session_binding_digest": session_hash,
        "created_at": _utc(created_at),
        "expires_at": _utc(expires_at),
        "policy_id": "continue-independent-v1",
        "items": [item.model_dump(mode="json") for item in items],
        "topological_order": list(topological_order),
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _utc(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamps must be UTC")
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def re_fullmatch(pattern: str, value: str) -> bool:
    import re
    return re.fullmatch(pattern, value) is not None


class SQLiteBundleStore:
    """Protected local SQLite parent/child approval records; no dispatch capability."""

    def __init__(self, path: Path | str, *, clock=None, secure_storage=None) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_absolute():
            raise BundleUnavailable("Bundle-store path must be absolute.")
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._secure_storage = secure_storage or create_platform_secure_storage()
        try:
            self._initialize()
        except Exception:
            close = getattr(self._secure_storage, "close", None)
            if close is not None:
                close()
            raise

    def close(self) -> None:
        """Release the platform storage adapter after the application stops."""
        close = getattr(self._secure_storage, "close", None)
        if close is not None:
            close()

    def get_execution_enabled(self, *, owner_id: str) -> bool:
        """Read the persisted owner-scoped live bundle execution switch; default OFF."""
        if not isinstance(owner_id, str) or not 1 <= len(owner_id) <= 256:
            raise ValueError("bundle settings owner is invalid")
        try:
            with self._lock, self._connection() as connection:
                row = connection.execute(
                    "SELECT enabled FROM bundle_runtime_settings WHERE owner_id=?",
                    (owner_id,),
                ).fetchone()
                if row is None:
                    return False
                value = row["enabled"]
                if type(value) is not int or value not in (0, 1):
                    raise BundleUnavailable("Bundle execution setting is invalid.")
                return value == 1
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle execution setting could not be read.") from None

    def set_execution_enabled(
        self, *, owner_id: str, enabled: bool, now: datetime | None = None
    ) -> bool:
        """Atomically persist the owner-scoped live bundle execution switch."""
        if (
            not isinstance(owner_id, str)
            or not 1 <= len(owner_id) <= 256
            or type(enabled) is not bool
        ):
            raise ValueError("bundle settings value is invalid")
        timestamp = (now or self._clock()).astimezone(UTC).isoformat()
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """INSERT INTO bundle_runtime_settings(owner_id,enabled,updated_at)
                    VALUES (?,?,?)
                    ON CONFLICT(owner_id) DO UPDATE SET
                    enabled=excluded.enabled,updated_at=excluded.updated_at""",
                    (owner_id, int(enabled), timestamp),
                )
                connection.commit()
            return enabled
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle execution setting could not be persisted.") from None

    @contextmanager
    def _connection(self, *, require_wal: bool = True) -> Iterator[sqlite3.Connection]:
        try:
            with self._secure_storage.protect_database(self.path) as lease:
                connection = sqlite3.connect(self.path, timeout=5.0, isolation_level=None, check_same_thread=False)
                try:
                    connection.row_factory = sqlite3.Row
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute("PRAGMA busy_timeout = 5000")
                    connection.execute("PRAGMA synchronous = FULL")
                    if require_wal:
                        mode = connection.execute("PRAGMA journal_mode").fetchone()
                        if not mode or str(mode[0]).lower() != "wal":
                            raise BundleUnavailable("Bundle database is not in WAL mode.")
                    lease.verify()
                    yield connection
                    lease.verify()
                finally:
                    connection.close()
        except PlatformStorageUnavailable:
            raise BundleUnavailable("Protected bundle storage is unavailable.") from None
        except sqlite3.Error:
            raise BundleUnavailable("Bundle database operation failed.") from None

    def _initialize(self) -> None:
        try:
            with self._lock, self._connection(require_wal=False) as connection:
                mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
                if not mode or str(mode[0]).lower() != "wal":
                    raise BundleUnavailable("Bundle database could not enter WAL mode.")
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS bundle_runtime_settings (
                        owner_id TEXT PRIMARY KEY,
                        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS bundle_records (
                        bundle_id TEXT PRIMARY KEY CHECK(length(bundle_id)=32),
                        owner_id TEXT NOT NULL,
                        session_digest TEXT NOT NULL CHECK(length(session_digest)=64),
                        bundle_digest TEXT NOT NULL CHECK(length(bundle_digest)=64),
                        challenge_id TEXT NOT NULL UNIQUE CHECK(length(challenge_id)=32),
                        state TEXT NOT NULL CHECK(state IN ('AWAITING_APPROVAL','APPROVED','EXPIRED','REVOKED')),
                        items_json TEXT NOT NULL CHECK(length(items_json) BETWEEN 2 AND 65536),
                        topological_order_json TEXT NOT NULL CHECK(length(topological_order_json) BETWEEN 2 AND 2048),
                        created_at TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        approved_at TEXT,
                        version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0)
                    );
                    CREATE INDEX IF NOT EXISTS idx_bundle_owner_created
                        ON bundle_records(owner_id, created_at DESC);
                    CREATE TABLE IF NOT EXISTS bundle_item_claims (
                        owner_id TEXT NOT NULL,
                        plan_id TEXT NOT NULL CHECK(length(plan_id)=32),
                        bundle_id TEXT NOT NULL REFERENCES bundle_records(bundle_id) ON DELETE CASCADE,
                        PRIMARY KEY(owner_id, plan_id)
                    );
                    CREATE TABLE IF NOT EXISTS bundle_item_bindings (
                        bundle_id TEXT NOT NULL REFERENCES bundle_records(bundle_id) ON DELETE CASCADE,
                        item_id TEXT NOT NULL CHECK(length(item_id)=32),
                        binding_json TEXT NOT NULL CHECK(length(binding_json) BETWEEN 2 AND 16384),
                        PRIMARY KEY(bundle_id, item_id)
                    );
                    CREATE TABLE IF NOT EXISTS bundle_execution_runs (
                        bundle_id TEXT PRIMARY KEY REFERENCES bundle_records(bundle_id) ON DELETE CASCADE,
                        owner_id TEXT NOT NULL,
                        state TEXT NOT NULL CHECK(state IN (
                            'APPROVED','RUNNING','PAUSED_REBOOT','SUCCEEDED',
                            'COMPLETED_WITH_FAILURES','COMPLETED_WITH_UNKNOWN','FAILED','BLOCKED'
                        )),
                        current_item_id TEXT,
                        version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS bundle_execution_items (
                        bundle_id TEXT NOT NULL REFERENCES bundle_execution_runs(bundle_id) ON DELETE CASCADE,
                        item_id TEXT NOT NULL CHECK(length(item_id)=32),
                        ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 0 AND 19),
                        plan_id TEXT NOT NULL CHECK(length(plan_id)=32),
                        plan_digest TEXT NOT NULL CHECK(length(plan_digest)=64),
                        action_digest TEXT NOT NULL CHECK(length(action_digest)=64),
                        depends_on_json TEXT NOT NULL CHECK(length(depends_on_json) BETWEEN 2 AND 2048),
                        state TEXT NOT NULL CHECK(state IN (
                            'NOT_STARTED','QUEUED','CLAIMED','RUNNING','VERIFYING',
                            'SUCCEEDED','FAILED','UNKNOWN','REBOOT_REQUIRED','BLOCKED_DEPENDENCY'
                        )),
                        reservation_id TEXT UNIQUE,
                        result_code TEXT,
                        version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY(bundle_id, item_id),
                        UNIQUE(bundle_id, plan_id)
                    );
                    CREATE TABLE IF NOT EXISTS bundle_execution_events (
                        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                        bundle_id TEXT NOT NULL REFERENCES bundle_execution_runs(bundle_id) ON DELETE CASCADE,
                        owner_id TEXT NOT NULL,
                        item_id TEXT,
                        event_code TEXT NOT NULL CHECK(event_code IN (
                            'BUNDLE_APPROVED','BUNDLE_STATE_CHANGED','CHILD_STATE_CHANGED'
                        )),
                        previous_state TEXT,
                        state TEXT NOT NULL,
                        result_code TEXT,
                        occurred_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_bundle_events_owner_sequence
                        ON bundle_execution_events(bundle_id, owner_id, sequence);
                    CREATE TRIGGER IF NOT EXISTS bundle_execution_events_no_update
                    BEFORE UPDATE ON bundle_execution_events
                    BEGIN
                        SELECT RAISE(ABORT, 'bundle execution events are append-only');
                    END;
                    CREATE TRIGGER IF NOT EXISTS bundle_execution_events_no_delete
                    BEFORE DELETE ON bundle_execution_events
                    BEGIN
                        SELECT RAISE(ABORT, 'bundle execution events are append-only');
                    END;
                    """
                )
                # Legacy pending approvals without separately persisted exact child
                # bindings remain readable but cannot be confirmed or executed.
                connection.execute(
                    """
                    UPDATE bundle_records
                    SET state='EXPIRED', version=version+1
                    WHERE state='AWAITING_APPROVAL'
                      AND NOT EXISTS (
                          SELECT 1 FROM bundle_item_bindings b
                          WHERE b.bundle_id=bundle_records.bundle_id
                      )
                    """
                )
        except BundleError:
            raise
        except (OSError, sqlite3.Error):
            raise BundleUnavailable("Bundle database could not be initialized.") from None

    def _expire_pending(self, connection: sqlite3.Connection, *, now: datetime) -> None:
        now_text = _utc(now)
        connection.execute(
            """UPDATE bundle_records SET state='EXPIRED',version=version+1
            WHERE state='AWAITING_APPROVAL' AND expires_at<=?""",
            (now_text,),
        )

    def create_pending(
        self,
        *,
        bundle_id: str,
        owner_id: str,
        session_hash: str,
        bundle_digest: str,
        challenge_id: str,
        items: tuple[BundleItemBinding, ...],
        topological_order: tuple[str, ...],
        created_at: datetime,
        expires_at: datetime,
    ) -> BundleRecord:
        if not re_fullmatch(_ID, bundle_id) or not re_fullmatch(_ID, challenge_id):
            raise ValueError("invalid bundle or challenge identifier")
        if not re_fullmatch(_DIGEST, session_hash) or not re_fullmatch(_DIGEST, bundle_digest):
            raise ValueError("invalid bundle digest")
        if not items or len(items) > MAX_BUNDLE_ITEMS:
            raise ValueError("invalid bundle items")
        items_json = json.dumps([item.model_dump(mode="json", exclude={"binding_json"}) for item in items], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        order_json = json.dumps(list(topological_order), separators=(",", ":"))
        if len(items_json) > 65536 or len(order_json) > 2048:
            raise ValueError("bundle payload exceeds storage bounds")
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                self._expire_pending(connection, now=self._clock())
                active = connection.execute(
                    """SELECT COUNT(*) FROM bundle_records b
                    LEFT JOIN bundle_execution_runs r ON r.bundle_id=b.bundle_id
                    WHERE b.owner_id=? AND (
                        b.state='AWAITING_APPROVAL'
                        OR (b.state='APPROVED' AND (r.state IS NULL OR r.state IN ('APPROVED','RUNNING','PAUSED_REBOOT')))
                    )""",
                    (owner_id,),
                ).fetchone()[0]
                if active >= MAX_ACTIVE_BUNDLES:
                    raise BundleConflict("active bundle capacity reached")
                stored_count = connection.execute(
                    "SELECT COUNT(*) FROM bundle_records WHERE owner_id=?",
                    (owner_id,),
                ).fetchone()[0]
                if stored_count >= MAX_STORED_BUNDLES:
                    raise BundleConflict("bundle record capacity reached; retention policy must be configured")
                for item in items:
                    existing = connection.execute(
                        "SELECT 1 FROM bundle_item_claims WHERE owner_id=? AND plan_id=?",
                        (owner_id, item.plan_id),
                    ).fetchone()
                    if existing is not None:
                        raise BundleConflict("a child plan is already bound to another bundle")
                connection.execute(
                    """INSERT INTO bundle_records
                    (bundle_id,owner_id,session_digest,bundle_digest,challenge_id,state,items_json,
                     topological_order_json,created_at,expires_at)
                    VALUES (?,?,?,?,?,'AWAITING_APPROVAL',?,?,?,?)""",
                    (bundle_id, owner_id, session_hash, bundle_digest, challenge_id, items_json, order_json, _utc(created_at), _utc(expires_at)),
                )
                for item in items:
                    connection.execute(
                        "INSERT INTO bundle_item_claims(owner_id,plan_id,bundle_id) VALUES (?,?,?)",
                        (owner_id, item.plan_id, bundle_id),
                    )
                    connection.execute(
                        "INSERT INTO bundle_item_bindings(bundle_id,item_id,binding_json) VALUES (?,?,?)",
                        (bundle_id, item.item_id, item.binding_json),
                    )
                connection.commit()
                row = connection.execute("SELECT * FROM bundle_records WHERE bundle_id=?", (bundle_id,)).fetchone()
                return self._record(row, items_json=self._items_json(connection, row))
        except BundleError:
            raise
        except sqlite3.IntegrityError:
            raise BundleConflict("a child plan is already bound to another bundle") from None
        except sqlite3.Error:
            raise BundleUnavailable("Bundle approval could not be persisted.") from None

    def get(self, *, bundle_id: str, owner_id: str) -> BundleRecord:
        if not re_fullmatch(_ID, bundle_id):
            raise BundleNotFound("bundle not found")
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT * FROM bundle_records WHERE bundle_id=? AND owner_id=?",
                    (bundle_id, owner_id),
                ).fetchone()
                if row is None:
                    raise BundleNotFound("bundle not found")
                return self._record(row, items_json=self._items_json(connection, row))
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle status could not be read.") from None

    def approve(
        self,
        *,
        bundle_id: str,
        owner_id: str,
        session_hash: str,
        bundle_digest: str,
        challenge_id: str,
        now: datetime,
    ) -> BundleRecord:
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM bundle_records WHERE bundle_id=? AND owner_id=?",
                    (bundle_id, owner_id),
                ).fetchone()
                if row is None:
                    raise BundleNotFound("bundle not found")
                if (
                    row["state"] != "AWAITING_APPROVAL"
                    or row["challenge_id"] != challenge_id
                    or not secrets.compare_digest(row["session_digest"], session_hash)
                    or not secrets.compare_digest(row["bundle_digest"], bundle_digest)
                ):
                    raise BundleConflict("bundle approval binding is stale or already consumed")
                if now >= datetime.fromisoformat(row["expires_at"]):
                    connection.execute(
                        "UPDATE bundle_records SET state='EXPIRED',version=version+1 WHERE bundle_id=? AND state='AWAITING_APPROVAL'",
                        (bundle_id,),
                    )
                    connection.commit()
                    raise BundleConflict("bundle approval expired")
                timestamp = _utc(now)
                cursor = connection.execute(
                    """UPDATE bundle_records SET state='APPROVED',approved_at=?,version=version+1
                    WHERE bundle_id=? AND owner_id=? AND state='AWAITING_APPROVAL' AND version=?""",
                    (timestamp, bundle_id, owner_id, row["version"]),
                )
                if cursor.rowcount != 1:
                    raise BundleConflict("bundle approval was concurrently consumed")
                row = connection.execute("SELECT * FROM bundle_records WHERE bundle_id=?", (bundle_id,)).fetchone()
                items = json.loads(self._items_json(connection, row))
                connection.execute(
                    """INSERT INTO bundle_execution_runs(bundle_id,owner_id,state,updated_at)
                    VALUES (?,?,'APPROVED',?)""",
                    (bundle_id, owner_id, timestamp),
                )
                for ordinal, item in enumerate(items):
                    connection.execute(
                        """INSERT INTO bundle_execution_items(
                            bundle_id,item_id,ordinal,plan_id,plan_digest,action_digest,
                            depends_on_json,state,updated_at
                        ) VALUES (?,?,?,?,?,?,?,'NOT_STARTED',?)""",
                        (
                            bundle_id, item["item_id"], ordinal, item["plan_id"],
                            item["plan_digest"], item["approval_digest"],
                            json.dumps(item["depends_on"], separators=(",", ":")), timestamp,
                        ),
                    )
                connection.execute(
                    """INSERT INTO bundle_execution_events(
                        bundle_id,owner_id,event_code,previous_state,state,occurred_at
                    ) VALUES (?,?,'BUNDLE_APPROVED','AWAITING_APPROVAL','APPROVED',?)""",
                    (bundle_id, owner_id, timestamp),
                )
                connection.commit()
                return self._record(row, items_json=self._items_json(connection, row))
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle approval could not be committed.") from None

    def list_active_execution_bundles(self, *, owner_id: str, limit: int = 64) -> tuple[str, ...]:
        if type(limit) is not int or not 1 <= limit <= MAX_ACTIVE_BUNDLES:
            raise ValueError("bundle query limit is invalid")
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """SELECT bundle_id FROM bundle_execution_runs
                    WHERE owner_id=? AND state IN ('APPROVED','RUNNING')
                    ORDER BY updated_at,bundle_id LIMIT ?""",
                    (owner_id, limit),
                ).fetchall()
                return tuple(row["bundle_id"] for row in rows)
        except sqlite3.Error:
            raise BundleUnavailable("Active bundle runs could not be read.") from None

    def get_execution_snapshot(self, *, bundle_id: str, owner_id: str) -> dict:
        try:
            with self._connection() as connection:
                run = connection.execute(
                    "SELECT * FROM bundle_execution_runs WHERE bundle_id=? AND owner_id=?",
                    (bundle_id, owner_id),
                ).fetchone()
                if run is None:
                    raise BundleNotFound("bundle execution not found")
                parent = connection.execute(
                    "SELECT bundle_digest,session_digest,topological_order_json FROM bundle_records WHERE bundle_id=? AND owner_id=?",
                    (bundle_id, owner_id),
                ).fetchone()
                if parent is None:
                    raise BundleNotFound("bundle not found")
                items = connection.execute(
                    """SELECT i.*,b.binding_json FROM bundle_execution_items i JOIN bundle_item_bindings b ON b.bundle_id=i.bundle_id AND b.item_id=i.item_id WHERE i.bundle_id=?
                    ORDER BY i.ordinal,i.item_id""",
                    (bundle_id,),
                ).fetchall()
                return {
                    "bundle_id": bundle_id,
                    "owner_id": owner_id,
                    "bundle_digest": parent["bundle_digest"],
                    "session_binding_digest": parent["session_digest"],
                    "state": run["state"],
                    "current_item_id": run["current_item_id"],
                    "version": run["version"],
                    "topological_order": tuple(json.loads(parent["topological_order_json"])),
                    "items": tuple({
                        "item_id": row["item_id"],
                        "ordinal": row["ordinal"],
                        "plan_id": row["plan_id"],
                        "plan_digest": row["plan_digest"],
                        "action_digest": row["action_digest"],
                        "depends_on": tuple(json.loads(row["depends_on_json"])),
                        "state": row["state"],
                        "reservation_id": row["reservation_id"],
                        "result_code": row["result_code"],
                        "binding_json": row["binding_json"],
                        "version": row["version"],
                    } for row in items),
                }
        except BundleError:
            raise
        except (sqlite3.Error, ValueError, TypeError):
            raise BundleUnavailable("Bundle execution state could not be read.") from None

    def list_execution_events(
        self, *, bundle_id: str, owner_id: str, after_sequence: int = 0, limit: int = 50
    ) -> tuple[dict, ...]:
        if type(after_sequence) is not int or after_sequence < 0:
            raise ValueError("event cursor is invalid")
        if type(limit) is not int or not 1 <= limit <= 101:
            raise ValueError("event limit is invalid")
        try:
            with self._connection() as connection:
                exists = connection.execute(
                    "SELECT 1 FROM bundle_records WHERE bundle_id=? AND owner_id=?",
                    (bundle_id, owner_id),
                ).fetchone()
                if exists is None:
                    raise BundleNotFound("bundle not found")
                rows = connection.execute(
                    """SELECT sequence,item_id,event_code,previous_state,state,result_code,occurred_at
                    FROM bundle_execution_events
                    WHERE bundle_id=? AND owner_id=? AND sequence>?
                    ORDER BY sequence LIMIT ?""",
                    (bundle_id, owner_id, after_sequence, limit),
                ).fetchall()
                return tuple({
                    "sequence": row["sequence"],
                    "item_id": row["item_id"],
                    "event_code": row["event_code"],
                    "previous_state": row["previous_state"],
                    "state": row["state"],
                    "result_code": row["result_code"],
                    "occurred_at": row["occurred_at"],
                } for row in rows)
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle execution events could not be read.") from None

    def record_child_state(
        self,
        *,
        bundle_id: str,
        owner_id: str,
        item_id: str,
        state: str,
        result_code: str | None = None,
        now: datetime | None = None,
    ) -> None:
        allowed = {
            "QUEUED", "CLAIMED", "RUNNING", "VERIFYING", "SUCCEEDED",
            "FAILED", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY",
        }
        if state not in allowed:
            raise ValueError("invalid bundle child state")
        if result_code is not None and (
            not isinstance(result_code, str) or not 1 <= len(result_code) <= 96
            or not all(char.isalnum() or char in "_-" for char in result_code)
        ):
            raise ValueError("invalid bundle result code")
        timestamp = _utc(now or self._clock())
        terminal = {"SUCCEEDED", "FAILED", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY"}
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT i.state,i.result_code FROM bundle_execution_items i JOIN bundle_execution_runs r ON r.bundle_id=i.bundle_id WHERE i.bundle_id=? AND i.item_id=? AND r.owner_id=?",
                    (bundle_id, item_id, owner_id),
                ).fetchone()
                if row is None:
                    raise BundleNotFound("bundle child not found")
                if row["state"] in terminal:
                    if row["state"] != state or row["result_code"] != result_code:
                        raise BundleConflict("terminal bundle child outcome cannot be changed")
                    connection.commit()
                    return
                if row["state"] == state and row["result_code"] == result_code:
                    connection.commit()
                    return
                connection.execute(
                    """UPDATE bundle_execution_items SET state=?,result_code=?,version=version+1,updated_at=?
                    WHERE bundle_id=? AND item_id=?""",
                    (state, result_code, timestamp, bundle_id, item_id),
                )
                connection.execute(
                    """INSERT INTO bundle_execution_events(
                        bundle_id,owner_id,item_id,event_code,previous_state,state,result_code,occurred_at
                    ) VALUES (?,?,?,'CHILD_STATE_CHANGED',?,?,?,?)""",
                    (bundle_id, owner_id, item_id, row["state"], state, result_code, timestamp),
                )
                if state == "REBOOT_REQUIRED":
                    run = connection.execute(
                        "SELECT state FROM bundle_execution_runs WHERE bundle_id=? AND owner_id=?",
                        (bundle_id, owner_id),
                    ).fetchone()
                    if run is None:
                        raise BundleNotFound("bundle execution not found")
                    if run["state"] != "PAUSED_REBOOT":
                        connection.execute(
                            """UPDATE bundle_execution_runs SET state='PAUSED_REBOOT',current_item_id=?,
                            version=version+1,updated_at=? WHERE bundle_id=? AND owner_id=?""",
                            (item_id, timestamp, bundle_id, owner_id),
                        )
                        connection.execute(
                            """INSERT INTO bundle_execution_events(
                                bundle_id,owner_id,event_code,previous_state,state,occurred_at
                            ) VALUES (?,?,'BUNDLE_STATE_CHANGED',?,'PAUSED_REBOOT',?)""",
                            (bundle_id, owner_id, run["state"], timestamp),
                        )
                connection.commit()
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle child outcome could not be persisted.") from None

    def mark_child_blocked(self, *, bundle_id: str, owner_id: str, item_id: str, now: datetime | None = None) -> None:
        self.record_child_state(
            bundle_id=bundle_id,
            owner_id=owner_id,
            item_id=item_id,
            state="BLOCKED_DEPENDENCY",
            result_code="DEPENDENCY_NOT_SUCCEEDED",
            now=now,
        )

    def set_execution_state(
        self,
        *,
        bundle_id: str,
        owner_id: str,
        state: str,
        current_item_id: str | None = None,
        now: datetime | None = None,
    ) -> None:
        allowed = {
            "APPROVED", "RUNNING", "PAUSED_REBOOT", "SUCCEEDED",
            "COMPLETED_WITH_FAILURES", "COMPLETED_WITH_UNKNOWN", "FAILED", "BLOCKED",
        }
        if state not in allowed:
            raise ValueError("invalid bundle aggregate state")
        timestamp = _utc(now or self._clock())
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                current = connection.execute(
                    "SELECT state FROM bundle_execution_runs WHERE bundle_id=? AND owner_id=?",
                    (bundle_id, owner_id),
                ).fetchone()
                if current is None:
                    raise BundleNotFound("bundle execution not found")
                if current["state"] != state:
                    connection.execute(
                        """UPDATE bundle_execution_runs SET state=?,current_item_id=?,version=version+1,updated_at=?
                        WHERE bundle_id=? AND owner_id=?""",
                        (state, current_item_id, timestamp, bundle_id, owner_id),
                    )
                    connection.execute(
                        """INSERT INTO bundle_execution_events(
                            bundle_id,owner_id,event_code,previous_state,state,occurred_at
                        ) VALUES (?,?,'BUNDLE_STATE_CHANGED',?,?,?)""",
                        (bundle_id, owner_id, current["state"], state, timestamp),
                    )
                connection.commit()
        except BundleError:
            raise
        except sqlite3.Error:
            raise BundleUnavailable("Bundle aggregate state could not be persisted.") from None

    @staticmethod
    def _items_json(connection: sqlite3.Connection, row: sqlite3.Row) -> str:
        summaries = json.loads(row["items_json"])
        bindings = {
            value["item_id"]: value["binding_json"]
            for value in connection.execute(
                "SELECT item_id,binding_json FROM bundle_item_bindings WHERE bundle_id=?",
                (row["bundle_id"],),
            ).fetchall()
        }
        if not bindings:
            # Legacy rows remain readable from their immutable original summary.
            # They are never backfilled into executable binding rows.
            return row["items_json"]
        try:
            for item in summaries:
                item["binding_json"] = bindings[item["item_id"]]
        except (KeyError, TypeError):
            raise BundleUnavailable("Bundle child evidence binding is missing.") from None
        return json.dumps(summaries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _record(row: sqlite3.Row, *, items_json: str | None = None) -> BundleRecord:
        return BundleRecord(
            bundle_id=row["bundle_id"], owner_id=row["owner_id"],
            session_digest=row["session_digest"], bundle_digest=row["bundle_digest"],
            challenge_id=row["challenge_id"], state=row["state"], items_json=items_json if items_json is not None else row["items_json"],
            topological_order_json=row["topological_order_json"], created_at=row["created_at"],
            expires_at=row["expires_at"], approved_at=row["approved_at"], version=row["version"],
        )
