"""Dedicated durable storage for versioned Workflow Definitions (AWF-C12-A).

This store persists validated immutable definitions and explicit lifecycle metadata.
It never executes workflow nodes, creates Jobs/Bundles, or dispatches processes.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import unicodedata
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .platform_storage import PlatformStorageUnavailable, create_platform_secure_storage
from .workflow_contract import (
    MAX_EVENTS_PER_RUN,
    NodeDefinition,
    NodeRunRecord,
    NodeRunState,
    WorkflowConflictError,
    WorkflowContractError,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowRunEvent,
    WorkflowRunSnapshot,
    WorkflowRunState,
    create_run_snapshot,
    transition_node_run,
    transition_workflow_run,
)
from .workflow_diagnostics import (
    WorkflowFailureDiagnostic,
    create_workflow_failure_diagnostic,
)

SCHEMA_VERSION = 5
MAX_WORKFLOWS_PER_QUERY = 25
MAX_WORKFLOWS_PER_OWNER = 100
MAX_VERSIONS_PER_DEFINITION = 100
MAX_EVENTS_PER_DEFINITION = 500
MAX_EVENTS_PER_RESPONSE = 50
MAX_DEFINITION_BYTES = 65_536
MAX_WORKFLOW_RUNS_PER_OWNER = 100
MAX_MONITOR_GROUPS_PER_OWNER = 50
MAX_MONITOR_GROUP_MEMBERS = 100
MAX_RUN_SNAPSHOT_BYTES = 131_072
_LIFECYCLE_STATES = frozenset({"DRAFT", "PUBLISHED", "ACTIVE"})


class WorkflowDefinitionStoreUnavailable(RuntimeError):
    """Workflow definition storage is unavailable or cannot be trusted."""


class WorkflowDefinitionNotFound(LookupError):
    """The requested workflow definition is unavailable to this owner."""


class WorkflowDefinitionConflict(RuntimeError):
    """An expected version, lifecycle transition or idempotency key conflicts."""


class WorkflowRunNotFound(LookupError):
    """The requested Workflow Run is unavailable to this owner."""


class WorkflowRunConflict(RuntimeError):
    """A Workflow Run precondition or idempotency key conflicts."""


class WorkflowMonitorGroupNotFound(LookupError):
    """A Workflow Monitor group is unavailable to this owner."""


class WorkflowMonitorGroupConflict(RuntimeError):
    """A Workflow Monitor group name, idempotency key or version conflicts."""


class WorkflowMonitorGroupCommittedButUnverified(RuntimeError):
    """A group mutation may have committed but storage verification failed."""

    def __init__(self, group_id: str) -> None:
        self.group_id = group_id
        super().__init__(
            "Workflow Monitor group write may have committed; read the group before retrying."
        )


class WorkflowRunCommittedButUnverified(RuntimeError):
    """A Workflow Run write committed but could not be verified afterward."""

    def __init__(self, workflow_run_id: str) -> None:
        self.workflow_run_id = workflow_run_id
        super().__init__(
            "Workflow Run write may have committed but could not be verified; "
            "read the owner-scoped run before retrying."
        )


class WorkflowDefinitionCommittedButUnverified(RuntimeError):
    """A write committed but the storage lease could not verify it afterward."""

    def __init__(self, definition_id: str) -> None:
        self.definition_id = definition_id
        super().__init__(
            "Workflow definition write may have committed but could not be verified; "
            "read the owner-scoped definition before retrying."
        )


def _utc_datetime(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _utc_text(value: datetime | None = None) -> str:
    return _utc_datetime(value).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _validate_owner(owner_id: str) -> str:
    if (
        not isinstance(owner_id, str)
        or not owner_id
        or len(owner_id) > 128
        or any(ord(character) < 0x20 or ord(character) == 0x7F for character in owner_id)
    ):
        raise ValueError("owner identity is invalid")
    return owner_id


def _validate_definition_id(value: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 32
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError("workflow definition ID is invalid")
    return value


def _validate_idempotency_key(value: str) -> str:
    if (
        not isinstance(value, str)
        or not 16 <= len(value) <= 128
        or any(
            not (
                character.isascii()
                and (character.isalnum() or character in "._:-")
            )
            for character in value
        )
    ):
        raise ValueError("idempotency key is invalid")
    return value


def _safe_name(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("workflow name must be a string")
    normalized = " ".join(value.split())
    if (
        not normalized
        or len(normalized) > 120
        or any(ord(character) < 0x20 or ord(character) == 0x7F for character in normalized)
    ):
        raise ValueError("workflow name is empty or exceeds its limit")
    return normalized


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _validate_monitor_group_name(value: str) -> tuple[str, str]:
    if not isinstance(value, str):
        raise TypeError("monitor group name must be a string")
    if any(unicodedata.category(character).startswith("C") for character in value):
        raise ValueError("monitor group name contains control or format characters")
    normalized = unicodedata.normalize("NFC", " ".join(value.split()))
    if not normalized or len(normalized) > 60:
        raise ValueError("monitor group name must contain 1 to 60 characters")
    normalized_key = unicodedata.normalize("NFC", normalized.casefold())
    if len(normalized_key) > 120:
        raise ValueError("normalized monitor group name exceeds its limit")
    return normalized, normalized_key


def _validate_monitor_group_fields(
    *,
    kind: str,
    run_ids: Sequence[str],
    state: str | None,
    allow_empty_manual: bool = False,
) -> tuple[str, list[str], str | None]:
    if kind not in {"manual", "state"}:
        raise ValueError("monitor group kind is invalid")
    if not isinstance(run_ids, (list, tuple)) or len(run_ids) > MAX_MONITOR_GROUP_MEMBERS:
        raise ValueError("monitor group membership exceeds its limit")
    normalized_ids: list[str] = []
    for run_id in run_ids:
        if (
            not isinstance(run_id, str)
            or len(run_id) != 32
            or any(character not in "0123456789abcdef" for character in run_id)
        ):
            raise ValueError("monitor group run ID is invalid")
        if run_id in normalized_ids:
            raise ValueError("monitor group contains duplicate run IDs")
        normalized_ids.append(run_id)
    allowed_states = {item.value for item in WorkflowRunState}
    if kind == "manual":
        if (not normalized_ids and not allow_empty_manual) or state is not None:
            raise ValueError("manual groups require run IDs and no state rule")
        return kind, normalized_ids, None
    if normalized_ids or not isinstance(state, str) or state not in allowed_states:
        raise ValueError("state groups require one allowed state and no run IDs")
    return kind, [], state


def _request_digest(
    name: str,
    nodes: Sequence[NodeDefinition],
    edges: Sequence[WorkflowEdge],
) -> str:
    payload = {
        "name": name,
        "nodes": [node.model_dump(mode="json") for node in nodes],
        "edges": [edge.model_dump(mode="json") for edge in edges],
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _serialize_definition(definition: WorkflowDefinition) -> str:
    serialized = _canonical_json(definition.model_dump(mode="json"))
    if len(serialized.encode("utf-8")) > MAX_DEFINITION_BYTES:
        raise ValueError("workflow definition exceeds the storage limit")
    return serialized


class SQLiteWorkflowDefinitionStore:
    """Owner-scoped immutable workflow versions in a dedicated protected SQLite DB."""

    def __init__(self, path: Path | str, *, clock=None, secure_storage=None) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_absolute():
            raise WorkflowDefinitionStoreUnavailable("Workflow-store path must be absolute.")
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._secure_storage = secure_storage or create_platform_secure_storage()
        self._initialize()

    @contextmanager
    def _connection(self, *, require_wal: bool = True) -> Iterator[sqlite3.Connection]:
        try:
            with self._secure_storage.protect_database(self.path) as lease:
                connection = sqlite3.connect(
                    self.path,
                    timeout=5.0,
                    isolation_level=None,
                    check_same_thread=False,
                )
                try:
                    connection.row_factory = sqlite3.Row
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute("PRAGMA busy_timeout = 5000")
                    connection.execute("PRAGMA synchronous = FULL")
                    if require_wal:
                        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()
                        if not journal_mode or str(journal_mode[0]).lower() != "wal":
                            raise WorkflowDefinitionStoreUnavailable(
                                "Workflow database is not in the required WAL mode."
                            )
                    lease.verify()
                    diagnostics_table = connection.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_run_diagnostics'"
                    ).fetchone()
                    if diagnostics_table is not None:
                        connection.execute(
                            "DELETE FROM workflow_run_diagnostics WHERE expires_at <= ?",
                            (_utc_text(self._clock()),),
                        )
                    yield connection
                    lease.verify()
                finally:
                    connection.close()
        except PlatformStorageUnavailable as exc:
            raise WorkflowDefinitionStoreUnavailable(str(exc)) from None

    @staticmethod
    def _run_migration(
        connection: sqlite3.Connection,
        statements: Sequence[str],
        *,
        target_version: int,
    ) -> None:
        connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in statements:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {target_version}")
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

    def _initialize(self) -> None:
        try:
            with self._lock, self._connection(require_wal=False) as connection:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version > SCHEMA_VERSION or version < 0:
                    raise WorkflowDefinitionStoreUnavailable(
                        "Workflow database schema version is unsupported."
                    )
                journal_mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
                if not journal_mode or str(journal_mode[0]).lower() != "wal":
                    raise WorkflowDefinitionStoreUnavailable(
                        "Workflow database could not enter required WAL mode."
                    )
                if version == 0:
                    self._run_migration(
                        connection,
                        (
                            """
                            CREATE TABLE workflow_heads (
                                owner_id TEXT NOT NULL,
                                definition_id TEXT NOT NULL,
                                name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
                                current_version INTEGER NOT NULL CHECK(current_version >= 1),
                                idempotency_key TEXT NOT NULL,
                                creation_digest TEXT NOT NULL CHECK(length(creation_digest) = 64),
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, definition_id),
                                UNIQUE(owner_id, idempotency_key)
                            )
                            """,
                            """
                            CREATE TABLE workflow_versions (
                                owner_id TEXT NOT NULL,
                                definition_id TEXT NOT NULL,
                                version INTEGER NOT NULL CHECK(version >= 1),
                                schema_version TEXT NOT NULL,
                                definition_json TEXT NOT NULL,
                                definition_digest TEXT NOT NULL
                                    CHECK(length(definition_digest) = 64),
                                idempotency_key TEXT NOT NULL,
                                request_digest TEXT NOT NULL CHECK(length(request_digest) = 64),
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, definition_id, version),
                                UNIQUE(owner_id, idempotency_key),
                                FOREIGN KEY(owner_id, definition_id)
                                    REFERENCES workflow_heads(owner_id, definition_id)
                                    ON DELETE RESTRICT
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_versions_owner_updated
                                ON workflow_versions(owner_id, updated_at DESC)
                            """,
                        ),
                        target_version=1,
                    )
                    version = 1
                if version == 1:
                    self._run_migration(
                        connection,
                        (
                            """
                            ALTER TABLE workflow_versions
                            ADD COLUMN lifecycle_status TEXT NOT NULL DEFAULT 'DRAFT'
                                CHECK(lifecycle_status IN ('DRAFT','PUBLISHED','ACTIVE'))
                            """,
                            """
                            ALTER TABLE workflow_versions
                            ADD COLUMN lifecycle_version INTEGER NOT NULL DEFAULT 0
                                CHECK(lifecycle_version >= 0)
                            """,
                            "ALTER TABLE workflow_versions ADD COLUMN published_at TEXT",
                            "ALTER TABLE workflow_versions ADD COLUMN activated_at TEXT",
                            """
                            CREATE TABLE workflow_definition_events (
                                owner_id TEXT NOT NULL,
                                definition_id TEXT NOT NULL,
                                sequence INTEGER NOT NULL CHECK(sequence >= 1),
                                event_id TEXT NOT NULL UNIQUE,
                                version INTEGER NOT NULL CHECK(version >= 1),
                                event_type TEXT NOT NULL CHECK(event_type IN (
                                    'CREATED','VERSION_CREATED','PUBLISHED',
                                    'ACTIVATED','DEACTIVATED'
                                )),
                                occurred_at TEXT NOT NULL,
                                actor_owner_id TEXT NOT NULL,
                                PRIMARY KEY(owner_id, definition_id, sequence),
                                FOREIGN KEY(owner_id, definition_id, version)
                                    REFERENCES workflow_versions(owner_id, definition_id, version)
                                    ON DELETE RESTRICT
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_events_owner_definition
                                ON workflow_definition_events(
                                    owner_id, definition_id, sequence DESC
                                )
                            """,
                            """
                            CREATE UNIQUE INDEX idx_workflow_one_active_version
                                ON workflow_versions(owner_id, definition_id)
                                WHERE lifecycle_status = 'ACTIVE'
                            """,
                        ),
                        target_version=2,
                    )
                    version = 2
                if version == 2:
                    self._run_migration(
                        connection,
                        (
                            """
                            CREATE TABLE workflow_runs (
                                owner_id TEXT NOT NULL,
                                workflow_run_id TEXT NOT NULL
                                    CHECK(length(workflow_run_id) = 32),
                                definition_id TEXT NOT NULL,
                                definition_version INTEGER NOT NULL
                                    CHECK(definition_version >= 1),
                                definition_digest TEXT NOT NULL
                                    CHECK(length(definition_digest) = 64),
                                definition_json TEXT NOT NULL,
                                snapshot_json TEXT NOT NULL,
                                state TEXT NOT NULL CHECK(state IN (
                                    'CREATED','QUEUED','RUNNING','SUCCEEDED',
                                    'FAILED','CANCELLED','UNKNOWN'
                                )),
                                version INTEGER NOT NULL CHECK(version >= 0),
                                idempotency_key TEXT NOT NULL,
                                request_digest TEXT NOT NULL
                                    CHECK(length(request_digest) = 64),
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, workflow_run_id),
                                UNIQUE(owner_id, idempotency_key),
                                FOREIGN KEY(owner_id, definition_id, definition_version)
                                    REFERENCES workflow_versions(owner_id, definition_id, version)
                                    ON DELETE RESTRICT
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_runs_owner_created
                                ON workflow_runs(owner_id, created_at DESC)
                            """,
                            """
                            CREATE TABLE workflow_node_runs (
                                owner_id TEXT NOT NULL,
                                workflow_run_id TEXT NOT NULL,
                                node_run_id TEXT NOT NULL
                                    CHECK(length(node_run_id) = 32),
                                node_id TEXT NOT NULL
                                    CHECK(length(node_id) BETWEEN 1 AND 64),
                                state TEXT NOT NULL CHECK(state IN (
                                    'PENDING','READY','RUNNING','SUCCEEDED',
                                    'FAILED','SKIPPED','UNKNOWN'
                                )),
                                version INTEGER NOT NULL CHECK(version >= 0),
                                correlated_job_id TEXT,
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, workflow_run_id, node_run_id),
                                UNIQUE(owner_id, workflow_run_id, node_id),
                                FOREIGN KEY(owner_id, workflow_run_id)
                                    REFERENCES workflow_runs(owner_id, workflow_run_id)
                                    ON DELETE RESTRICT
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_node_runs_owner_run
                                ON workflow_node_runs(owner_id, workflow_run_id, node_id)
                            """,
                            """
                            CREATE TABLE workflow_run_events (
                                owner_id TEXT NOT NULL,
                                workflow_run_id TEXT NOT NULL,
                                sequence INTEGER NOT NULL CHECK(sequence >= 1),
                                event_id TEXT NOT NULL UNIQUE,
                                node_run_id TEXT,
                                occurred_at TEXT NOT NULL,
                                event_type TEXT NOT NULL
                                    CHECK(length(event_type) BETWEEN 2 AND 64),
                                message TEXT NOT NULL
                                    CHECK(length(message) BETWEEN 1 AND 240),
                                PRIMARY KEY(owner_id, workflow_run_id, sequence),
                                FOREIGN KEY(owner_id, workflow_run_id)
                                    REFERENCES workflow_runs(owner_id, workflow_run_id)
                                    ON DELETE RESTRICT,
                                FOREIGN KEY(owner_id, workflow_run_id, node_run_id)
                                    REFERENCES workflow_node_runs(owner_id, workflow_run_id, node_run_id)
                                    ON DELETE RESTRICT
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_run_events_owner_run
                                ON workflow_run_events(owner_id, workflow_run_id, sequence)
                            """,
                        ),
                        target_version=3,
                    )
                    version = 3
                if version == 3:
                    self._run_migration(
                        connection,
                        (
                            """
                            CREATE TABLE workflow_run_diagnostics (
                                owner_id TEXT NOT NULL,
                                workflow_run_id TEXT NOT NULL
                                    CHECK(length(workflow_run_id) = 32),
                                node_id TEXT
                                    CHECK(node_id IS NULL OR length(node_id) BETWEEN 1 AND 64),
                                failure_code TEXT NOT NULL CHECK(failure_code IN (
                                    'EXECUTION_PLAN_INVALID','NODE_EXECUTION_REJECTED',
                                    'NODE_TIMEOUT','WORKFLOW_TIMEOUT',
                                    'WORKER_INTERRUPTED','WORKER_FAILURE'
                                )),
                                stage TEXT NOT NULL CHECK(stage IN (
                                    'WORKFLOW_VALIDATION','NODE_EXECUTION',
                                    'WORKFLOW_EXECUTION','RECOVERY'
                                )),
                                remediation_code TEXT NOT NULL CHECK(remediation_code IN (
                                    'REVIEW_WORKFLOW_DEFINITION','CHECK_NODE_CONFIGURATION',
                                    'REDUCE_NODE_WORK','INSPECT_WORKFLOW_DURATION',
                                    'REVIEW_UNKNOWN_RUN','RETRY_AFTER_INSPECTION'
                                )),
                                occurred_at TEXT NOT NULL,
                                expires_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, workflow_run_id),
                                FOREIGN KEY(owner_id, workflow_run_id)
                                    REFERENCES workflow_runs(owner_id, workflow_run_id)
                                    ON DELETE CASCADE
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_run_diagnostics_expiry
                                ON workflow_run_diagnostics(expires_at)
                            """,
                        ),
                        target_version=4,
                    )
                    version = 4
                if version == 4:
                    self._run_migration(
                        connection,
                        (
                            """
                            CREATE TABLE workflow_monitor_groups (
                                owner_id TEXT NOT NULL,
                                group_id TEXT NOT NULL CHECK(length(group_id) = 32),
                                name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 60),
                                normalized_name TEXT NOT NULL
                                    CHECK(length(normalized_name) BETWEEN 1 AND 120),
                                kind TEXT NOT NULL CHECK(kind IN ('manual','state')),
                                match_state TEXT CHECK(match_state IS NULL OR match_state IN (
                                    'CREATED','QUEUED','RUNNING','SUCCEEDED',
                                    'FAILED','CANCELLED','UNKNOWN'
                                )),
                                version INTEGER NOT NULL CHECK(version >= 1),
                                idempotency_key TEXT NOT NULL,
                                request_digest TEXT NOT NULL CHECK(length(request_digest) = 64),
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, group_id),
                                UNIQUE(owner_id, normalized_name),
                                UNIQUE(owner_id, idempotency_key),
                                CHECK(
                                    (kind='manual' AND match_state IS NULL)
                                    OR (kind='state' AND match_state IS NOT NULL)
                                )
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_monitor_groups_owner_created
                                ON workflow_monitor_groups(owner_id, created_at, group_id)
                            """,
                            """
                            CREATE TABLE workflow_monitor_group_runs (
                                owner_id TEXT NOT NULL,
                                group_id TEXT NOT NULL,
                                workflow_run_id TEXT NOT NULL
                                    CHECK(length(workflow_run_id) = 32),
                                ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 0 AND 99),
                                PRIMARY KEY(owner_id, group_id, workflow_run_id),
                                UNIQUE(owner_id, group_id, ordinal),
                                FOREIGN KEY(owner_id, group_id)
                                    REFERENCES workflow_monitor_groups(owner_id, group_id)
                                    ON DELETE CASCADE,
                                FOREIGN KEY(owner_id, workflow_run_id)
                                    REFERENCES workflow_runs(owner_id, workflow_run_id)
                                    ON DELETE CASCADE
                            )
                            """,
                            """
                            CREATE INDEX idx_workflow_monitor_group_runs_owner_run
                                ON workflow_monitor_group_runs(owner_id, workflow_run_id)
                            """,
                        ),
                        target_version=5,
                    )
                    version = 5
                if version != SCHEMA_VERSION:
                    raise WorkflowDefinitionStoreUnavailable(
                        "Workflow database migration did not reach the supported schema."
                    )
        except WorkflowDefinitionStoreUnavailable:
            raise
        except (OSError, sqlite3.Error):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow definition database could not be initialized safely."
            ) from None

    @staticmethod
    def _append_event(
        connection: sqlite3.Connection,
        *,
        owner_id: str,
        definition_id: str,
        version: int,
        event_type: str,
        occurred_at: str,
    ) -> None:
        count = connection.execute(
            """
            SELECT COUNT(*) FROM workflow_definition_events
            WHERE owner_id=? AND definition_id=?
            """,
            (owner_id, definition_id),
        ).fetchone()[0]
        if count >= MAX_EVENTS_PER_DEFINITION:
            raise WorkflowDefinitionConflict("workflow lifecycle event limit reached")
        sequence = connection.execute(
            """
            SELECT COALESCE(MAX(sequence), 0) + 1
            FROM workflow_definition_events
            WHERE owner_id=? AND definition_id=?
            """,
            (owner_id, definition_id),
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO workflow_definition_events (
                owner_id, definition_id, sequence, event_id, version,
                event_type, occurred_at, actor_owner_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_id,
                definition_id,
                sequence,
                uuid.uuid4().hex,
                version,
                event_type,
                occurred_at,
                owner_id,
            ),
        )

    @staticmethod
    def _get_record(
        connection: sqlite3.Connection,
        *,
        owner_id: str,
        definition_id: str,
        version: int,
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            SELECT v.*, h.current_version,
                (
                    SELECT MAX(active.version)
                    FROM workflow_versions AS active
                    WHERE active.owner_id=h.owner_id
                      AND active.definition_id=h.definition_id
                      AND active.lifecycle_status='ACTIVE'
                ) AS active_version
            FROM workflow_versions AS v
            JOIN workflow_heads AS h
              ON h.owner_id=v.owner_id AND h.definition_id=v.definition_id
            WHERE v.owner_id=? AND v.definition_id=? AND v.version=?
            """,
            (owner_id, definition_id, version),
        ).fetchone()
        if row is None:
            raise WorkflowDefinitionNotFound("workflow definition not found")
        try:
            if len(row["definition_json"].encode("utf-8")) > MAX_DEFINITION_BYTES:
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow definition exceeds its size limit."
                )
            definition = WorkflowDefinition.model_validate_json(row["definition_json"])
            digest = definition.definition_digest
        except (ValidationError, ValueError):
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow definition failed schema validation."
            ) from None
        if (
            definition.owner_id != owner_id
            or definition.definition_id != definition_id
            or definition.version != version
            or definition.schema_version != row["schema_version"]
            or digest != row["definition_digest"]
        ):
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow definition identity or digest does not match."
            )
        events = connection.execute(
            """
            SELECT sequence, event_id, version, event_type, occurred_at
            FROM workflow_definition_events
            WHERE owner_id=? AND definition_id=?
            ORDER BY sequence DESC
            LIMIT ?
            """,
            (owner_id, definition_id, MAX_EVENTS_PER_RESPONSE),
        ).fetchall()
        return {
            "definition": definition.model_dump(mode="json"),
            "lifecycle_status": row["lifecycle_status"],
            "lifecycle_version": int(row["lifecycle_version"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "published_at": row["published_at"],
            "activated_at": row["activated_at"],
            "current_version": int(row["current_version"]),
            "active_version": (
                int(row["active_version"]) if row["active_version"] is not None else None
            ),
            "events": [
                {
                    "sequence": int(event["sequence"]),
                    "event_id": event["event_id"],
                    "version": int(event["version"]),
                    "event_type": event["event_type"],
                    "occurred_at": event["occurred_at"],
                }
                for event in reversed(events)
            ],
        }

    @staticmethod
    def _append_run_event(
        connection: sqlite3.Connection,
        *,
        owner_id: str,
        workflow_run_id: str,
        event_type: str,
        message: str,
        occurred_at: str,
        node_run_id: str | None = None,
    ) -> None:
        count = connection.execute(
            """
            SELECT COUNT(*) FROM workflow_run_events
            WHERE owner_id=? AND workflow_run_id=?
            """,
            (owner_id, workflow_run_id),
        ).fetchone()[0]
        if count >= MAX_EVENTS_PER_RUN:
            raise WorkflowRunConflict("workflow run event limit reached")
        sequence = int(count) + 1
        event = WorkflowRunEvent(
            sequence=sequence,
            event_id=uuid.uuid4().hex,
            workflow_run_id=workflow_run_id,
            node_run_id=node_run_id,
            occurred_at=datetime.fromisoformat(occurred_at),
            event_type=event_type,
            message=message,
        )
        connection.execute(
            """
            INSERT INTO workflow_run_events (
                owner_id, workflow_run_id, sequence, event_id, node_run_id,
                occurred_at, event_type, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_id,
                workflow_run_id,
                event.sequence,
                event.event_id,
                event.node_run_id,
                _utc_text(event.occurred_at),
                event.event_type,
                event.message,
            ),
        )

    @staticmethod
    def _get_run_record(
        connection: sqlite3.Connection,
        *,
        owner_id: str,
        workflow_run_id: str,
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            SELECT * FROM workflow_runs
            WHERE owner_id=? AND workflow_run_id=?
            """,
            (owner_id, workflow_run_id),
        ).fetchone()
        if row is None:
            raise WorkflowRunNotFound("workflow run not found")
        try:
            if (
                len(row["definition_json"].encode("utf-8")) > MAX_DEFINITION_BYTES
                or len(row["snapshot_json"].encode("utf-8")) > MAX_RUN_SNAPSHOT_BYTES
            ):
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow run snapshot exceeds its size limit."
                )
            definition = WorkflowDefinition.model_validate_json(row["definition_json"])
            snapshot = WorkflowRunSnapshot.model_validate_json(row["snapshot_json"])
        except (ValidationError, ValueError):
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow run snapshot failed schema validation."
            ) from None
        if (
            definition.owner_id != owner_id
            or definition.definition_id != row["definition_id"]
            or definition.version != int(row["definition_version"])
            or definition.definition_digest != row["definition_digest"]
            or snapshot.owner_id != owner_id
            or snapshot.workflow_run_id != workflow_run_id
            or snapshot.definition_id != definition.definition_id
            or snapshot.definition_version != definition.version
            or snapshot.definition_digest != definition.definition_digest
            or snapshot.nodes != definition.nodes
            or snapshot.edges != definition.edges
            or snapshot.state.value != row["state"]
            or snapshot.version != int(row["version"])
        ):
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow run identity or digest does not match."
            )
        node_rows = connection.execute(
            """
            SELECT node_run_id, workflow_run_id, node_id, state, version,
                   correlated_job_id
            FROM workflow_node_runs
            WHERE owner_id=? AND workflow_run_id=?
            ORDER BY node_id
            """,
            (owner_id, workflow_run_id),
        ).fetchall()
        if len(node_rows) != len(definition.nodes):
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow node-run set does not match its definition."
            )
        node_runs: list[dict[str, Any]] = []
        for node_row in node_rows:
            try:
                node_run = NodeRunRecord(
                    node_run_id=node_row["node_run_id"],
                    workflow_run_id=node_row["workflow_run_id"],
                    node_id=node_row["node_id"],
                    state=NodeRunState(node_row["state"]),
                    version=int(node_row["version"]),
                    correlated_job_id=node_row["correlated_job_id"],
                )
            except (ValidationError, ValueError):
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow node-run record failed schema validation."
                ) from None
            node_runs.append(node_run.model_dump(mode="json"))
        if {item["node_id"] for item in node_runs} != {
            node.node_id for node in definition.nodes
        }:
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow node-run identities do not match the definition."
            )
        event_rows = connection.execute(
            """
            SELECT sequence, event_id, workflow_run_id, node_run_id,
                   occurred_at, event_type, message
            FROM workflow_run_events
            WHERE owner_id=? AND workflow_run_id=?
            ORDER BY sequence
            """,
            (owner_id, workflow_run_id),
        ).fetchall()
        if len(event_rows) > MAX_EVENTS_PER_RUN:
            raise WorkflowDefinitionStoreUnavailable(
                "Stored workflow run event history exceeds its limit."
            )
        events: list[dict[str, Any]] = []
        for expected_sequence, event_row in enumerate(event_rows, start=1):
            try:
                event = WorkflowRunEvent(
                    sequence=int(event_row["sequence"]),
                    event_id=event_row["event_id"],
                    workflow_run_id=event_row["workflow_run_id"],
                    node_run_id=event_row["node_run_id"],
                    occurred_at=datetime.fromisoformat(event_row["occurred_at"]),
                    event_type=event_row["event_type"],
                    message=event_row["message"],
                )
            except (ValidationError, ValueError):
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow run event failed schema validation."
                ) from None
            if event.sequence != expected_sequence:
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow run event sequence is not contiguous."
                )
            events.append(event.model_dump(mode="json"))
        diagnostic_row = connection.execute(
            """
            SELECT workflow_run_id, node_id, failure_code, stage,
                   remediation_code, occurred_at, expires_at
            FROM workflow_run_diagnostics
            WHERE owner_id=? AND workflow_run_id=?
            """,
            (owner_id, workflow_run_id),
        ).fetchone()
        failure_diagnostic = None
        if diagnostic_row is not None:
            try:
                failure_diagnostic = WorkflowFailureDiagnostic(
                    workflow_run_id=diagnostic_row["workflow_run_id"],
                    node_id=diagnostic_row["node_id"],
                    failure_code=diagnostic_row["failure_code"],
                    stage=diagnostic_row["stage"],
                    remediation_code=diagnostic_row["remediation_code"],
                    occurred_at=datetime.fromisoformat(diagnostic_row["occurred_at"]),
                    expires_at=datetime.fromisoformat(diagnostic_row["expires_at"]),
                )
            except (ValidationError, ValueError):
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow failure diagnostic failed schema validation."
                ) from None
            if (
                failure_diagnostic.workflow_run_id != workflow_run_id
                or (
                    failure_diagnostic.node_id is not None
                    and failure_diagnostic.node_id not in {node.node_id for node in definition.nodes}
                )
            ):
                raise WorkflowDefinitionStoreUnavailable(
                    "Stored workflow failure diagnostic identity does not match."
                )
        return {
            "workflow_run": {
                "workflow_run_id": row["workflow_run_id"],
                "owner_id": row["owner_id"],
                "definition_id": row["definition_id"],
                "definition_version": int(row["definition_version"]),
                "definition_digest": row["definition_digest"],
                "state": row["state"],
                "version": int(row["version"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            },
            "snapshot": snapshot.model_dump(mode="json"),
            "definition_snapshot": definition.model_dump(mode="json"),
            "node_runs": node_runs,
            "events": events,
            "failure_diagnostic": (
                failure_diagnostic.model_dump(mode="json")
                if failure_diagnostic is not None
                else None
            ),
        }

    def record_run_failure_diagnostic(
        self,
        workflow_run_id: str,
        *,
        owner_id: str,
        failure_code: str,
        stage: str,
        remediation_code: str,
        node_id: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Persist one fixed, owner-scoped diagnostic per run; never accepts free text."""
        owner_id = _validate_owner(owner_id)
        if (
            not isinstance(workflow_run_id, str)
            or len(workflow_run_id) != 32
            or any(character not in "0123456789abcdef" for character in workflow_run_id)
        ):
            raise ValueError("workflow run ID is invalid")
        timestamp = datetime.fromisoformat(_utc_text(_utc_datetime(now or self._clock())))
        try:
            diagnostic = create_workflow_failure_diagnostic(
                workflow_run_id=workflow_run_id,
                failure_code=failure_code,
                stage=stage,
                remediation_code=remediation_code,
                node_id=node_id,
                now=timestamp,
            )
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    record = self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                    if node_id is not None and node_id not in {
                        item["node_id"] for item in record["node_runs"]
                    }:
                        raise ValueError("diagnostic node ID does not belong to the workflow run")
                    existing = connection.execute(
                        """
                        SELECT workflow_run_id, node_id, failure_code, stage,
                               remediation_code, occurred_at, expires_at
                        FROM workflow_run_diagnostics
                        WHERE owner_id=? AND workflow_run_id=?
                        """,
                        (owner_id, workflow_run_id),
                    ).fetchone()
                    if existing is not None:
                        existing_model = WorkflowFailureDiagnostic(
                            workflow_run_id=existing["workflow_run_id"],
                            node_id=existing["node_id"],
                            failure_code=existing["failure_code"],
                            stage=existing["stage"],
                            remediation_code=existing["remediation_code"],
                            occurred_at=datetime.fromisoformat(existing["occurred_at"]),
                            expires_at=datetime.fromisoformat(existing["expires_at"]),
                        )
                        if (
                            existing_model.node_id != diagnostic.node_id
                            or existing_model.failure_code != diagnostic.failure_code
                            or existing_model.stage != diagnostic.stage
                            or existing_model.remediation_code != diagnostic.remediation_code
                        ):
                            raise WorkflowRunConflict(
                                "workflow run already has a different failure diagnostic"
                            )
                        connection.commit()
                        return existing_model.model_dump(mode="json")
                    connection.execute(
                        """
                        INSERT INTO workflow_run_diagnostics (
                            owner_id, workflow_run_id, node_id, failure_code,
                            stage, remediation_code, occurred_at, expires_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            owner_id,
                            workflow_run_id,
                            diagnostic.node_id,
                            diagnostic.failure_code,
                            diagnostic.stage,
                            diagnostic.remediation_code,
                            _utc_text(diagnostic.occurred_at),
                            _utc_text(diagnostic.expires_at),
                        ),
                    )
                    connection.commit()
                    return diagnostic.model_dump(mode="json")
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowRunNotFound, WorkflowRunConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable:
            raise
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow failure diagnostic could not be persisted."
            ) from None

    def create_run(
        self,
        definition_id: str,
        definition_version: int,
        *,
        owner_id: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        definition_id = _validate_definition_id(definition_id)
        idempotency_key = _validate_idempotency_key(idempotency_key)
        if type(definition_version) is not int or definition_version < 1:
            raise ValueError("definition_version must be a positive integer")
        request_digest = hashlib.sha256(
            _canonical_json(
                {
                    "definition_id": definition_id,
                    "definition_version": definition_version,
                }
            ).encode("utf-8")
        ).hexdigest()
        current_time = _utc_datetime(now or self._clock())
        timestamp = _utc_text(current_time)
        workflow_run_id = ""
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        """
                        SELECT workflow_run_id, request_digest
                        FROM workflow_runs
                        WHERE owner_id=? AND idempotency_key=?
                        """,
                        (owner_id, idempotency_key),
                    ).fetchone()
                    if existing is not None:
                        if existing["request_digest"] != request_digest:
                            raise WorkflowRunConflict(
                                "idempotency key was reused for another workflow run"
                            )
                        workflow_run_id = existing["workflow_run_id"]
                        connection.commit()
                        committed = True
                        return self._get_run_record(
                            connection,
                            owner_id=owner_id,
                            workflow_run_id=workflow_run_id,
                        )
                    definition_row = connection.execute(
                        """
                        SELECT definition_json, definition_digest, lifecycle_status
                        FROM workflow_versions
                        WHERE owner_id=? AND definition_id=? AND version=?
                        """,
                        (owner_id, definition_id, definition_version),
                    ).fetchone()
                    if definition_row is None:
                        raise WorkflowRunNotFound("workflow definition not found")
                    if definition_row["lifecycle_status"] != "ACTIVE":
                        raise WorkflowRunConflict(
                            "only an explicitly active workflow version can be run"
                        )
                    try:
                        definition = WorkflowDefinition.model_validate_json(
                            definition_row["definition_json"]
                        )
                    except (ValidationError, ValueError):
                        raise WorkflowDefinitionStoreUnavailable(
                            "Stored workflow definition failed schema validation."
                        ) from None
                    if (
                        definition.owner_id != owner_id
                        or definition.definition_id != definition_id
                        or definition.version != definition_version
                        or definition.definition_digest != definition_row["definition_digest"]
                    ):
                        raise WorkflowDefinitionStoreUnavailable(
                            "Stored workflow definition identity or digest does not match."
                        )
                    owner_count = connection.execute(
                        "SELECT COUNT(*) FROM workflow_runs WHERE owner_id=?",
                        (owner_id,),
                    ).fetchone()[0]
                    if owner_count >= MAX_WORKFLOW_RUNS_PER_OWNER:
                        raise WorkflowRunConflict("workflow run owner quota reached")
                    snapshot = create_run_snapshot(definition, now=current_time)
                    snapshot_json = _canonical_json(snapshot.model_dump(mode="json"))
                    definition_json = _canonical_json(definition.model_dump(mode="json"))
                    if (
                        len(snapshot_json.encode("utf-8")) > MAX_RUN_SNAPSHOT_BYTES
                        or len(definition_json.encode("utf-8")) > MAX_DEFINITION_BYTES
                    ):
                        raise WorkflowRunConflict("workflow run snapshot exceeds its size limit")
                    workflow_run_id = snapshot.workflow_run_id
                    connection.execute(
                        """
                        INSERT INTO workflow_runs (
                            owner_id, workflow_run_id, definition_id, definition_version,
                            definition_digest, definition_json, snapshot_json, state,
                            version, idempotency_key, request_digest, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'CREATED', 0, ?, ?, ?, ?)
                        """,
                        (
                            owner_id,
                            workflow_run_id,
                            definition_id,
                            definition_version,
                            definition.definition_digest,
                            definition_json,
                            snapshot_json,
                            idempotency_key,
                            request_digest,
                            timestamp,
                            timestamp,
                        ),
                    )
                    for node in definition.nodes:
                        node_run = NodeRunRecord(
                            node_run_id=uuid.uuid4().hex,
                            workflow_run_id=workflow_run_id,
                            node_id=node.node_id,
                        )
                        connection.execute(
                            """
                            INSERT INTO workflow_node_runs (
                                owner_id, workflow_run_id, node_run_id, node_id,
                                state, version, correlated_job_id, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, 0, NULL, ?, ?)
                            """,
                            (
                                owner_id,
                                workflow_run_id,
                                node_run.node_run_id,
                                node_run.node_id,
                                node_run.state.value,
                                timestamp,
                                timestamp,
                            ),
                        )
                    self._append_run_event(
                        connection,
                        owner_id=owner_id,
                        workflow_run_id=workflow_run_id,
                        event_type="workflow.created",
                        message="Workflow run created",
                        occurred_at=timestamp,
                    )
                    connection.commit()
                    committed = True
                    return self._get_run_record(
                        connection,
                        owner_id=owner_id,
                        workflow_run_id=workflow_run_id,
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowRunNotFound, WorkflowRunConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow run could not be persisted."
            ) from None

    def list_runs_for_owner(
        self,
        owner_id: str,
        *,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Return a bounded, stable, owner-scoped list of validated Workflow Runs."""
        owner_id = _validate_owner(owner_id)
        if type(limit) is not int or not 1 <= limit <= 25:
            raise ValueError("workflow run list limit must be between 1 and 25")
        try:
            with self._lock, self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT workflow_run_id
                    FROM workflow_runs
                    WHERE owner_id=?
                    ORDER BY updated_at DESC, workflow_run_id DESC
                    LIMIT ?
                    """,
                    (owner_id, limit),
                ).fetchall()
                return [
                    self._get_run_record(
                        connection,
                        owner_id=owner_id,
                        workflow_run_id=row["workflow_run_id"],
                    )
                    for row in rows
                ]
        except WorkflowRunNotFound:
            raise
        except WorkflowDefinitionStoreUnavailable:
            raise
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow run list could not be read."
            ) from None

    def get_run_for_owner(
        self,
        workflow_run_id: str,
        owner_id: str,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        if (
            not isinstance(workflow_run_id, str)
            or len(workflow_run_id) != 32
            or any(character not in "0123456789abcdef" for character in workflow_run_id)
        ):
            raise ValueError("workflow run ID is invalid")
        try:
            with self._connection() as connection:
                return self._get_run_record(
                    connection,
                    owner_id=owner_id,
                    workflow_run_id=workflow_run_id,
                )
        except WorkflowRunNotFound:
            raise
        except WorkflowDefinitionStoreUnavailable:
            raise
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow run could not be read."
            ) from None

    def list_node_runs_for_owner(
        self,
        workflow_run_id: str,
        owner_id: str,
    ) -> list[dict[str, Any]]:
        record = self.get_run_for_owner(workflow_run_id, owner_id)
        return record["node_runs"]

    def transition_run_state(
        self,
        workflow_run_id: str,
        next_state: WorkflowRunState,
        *,
        owner_id: str,
        expected_version: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        if (
            not isinstance(workflow_run_id, str)
            or len(workflow_run_id) != 32
            or any(character not in "0123456789abcdef" for character in workflow_run_id)
        ):
            raise ValueError("workflow run ID is invalid")
        if not isinstance(next_state, WorkflowRunState):
            raise TypeError("next_state must be a WorkflowRunState")
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version must be a non-negative integer")
        timestamp = _utc_text(_utc_datetime(now or self._clock()))
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    record = self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                    if next_state == WorkflowRunState.QUEUED:
                        active_version = connection.execute(
                            """
                            SELECT lifecycle_status FROM workflow_versions
                            WHERE owner_id=? AND definition_id=? AND version=?
                            """,
                            (
                                owner_id,
                                record["workflow_run"]["definition_id"],
                                record["workflow_run"]["definition_version"],
                            ),
                        ).fetchone()
                        if active_version is None or active_version["lifecycle_status"] != "ACTIVE":
                            raise WorkflowRunConflict(
                                "only a currently active workflow version can be queued"
                            )
                    snapshot = WorkflowRunSnapshot.model_validate_json(
                        _canonical_json(record["snapshot"])
                    )
                    node_states = {
                        NodeRunState(item["state"]) for item in record["node_runs"]
                    }
                    successful_node_states = {
                        NodeRunState.SUCCEEDED,
                        NodeRunState.SKIPPED,
                    }
                    terminal_node_states = {
                        NodeRunState.SUCCEEDED,
                        NodeRunState.FAILED,
                        NodeRunState.SKIPPED,
                    }
                    if (
                        next_state == WorkflowRunState.SUCCEEDED
                        and not node_states.issubset(successful_node_states)
                    ):
                        raise WorkflowRunConflict(
                            "all node runs must succeed or be skipped "
                            "before run success"
                        )
                    if (
                        next_state == WorkflowRunState.FAILED
                        and (
                            NodeRunState.FAILED not in node_states
                            or not node_states.issubset(terminal_node_states)
                        )
                    ):
                        raise WorkflowRunConflict(
                            "failed run requires a failed node and no unfinished nodes"
                        )
                    if (
                        next_state == WorkflowRunState.CANCELLED
                        and snapshot.state == WorkflowRunState.RUNNING
                        and (
                            not node_states.issubset(successful_node_states)
                            or NodeRunState.SKIPPED not in node_states
                        )
                    ):
                        raise WorkflowRunConflict(
                            "running workflow cancellation requires settled nodes "
                            "and at least one skipped node"
                        )
                    try:
                        updated = transition_workflow_run(
                            snapshot, next_state, expected_version=expected_version
                        )
                    except (WorkflowConflictError, WorkflowContractError):
                        raise WorkflowRunConflict(
                            "workflow run state or expected version conflicts"
                        ) from None
                    cursor = connection.execute(
                        """
                        UPDATE workflow_runs
                        SET state=?, version=?, snapshot_json=?, updated_at=?
                        WHERE owner_id=? AND workflow_run_id=? AND version=?
                        """,
                        (
                            next_state.value,
                            updated.version,
                            _canonical_json(updated.model_dump(mode="json")),
                            timestamp,
                            owner_id,
                            workflow_run_id,
                            expected_version,
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise WorkflowRunConflict(
                            "workflow run state or expected version conflicts"
                        )
                    event_messages = {
                        WorkflowRunState.QUEUED: "Workflow run queued",
                        WorkflowRunState.RUNNING: "Workflow run started",
                        WorkflowRunState.SUCCEEDED: "Workflow run succeeded",
                        WorkflowRunState.FAILED: "Workflow run failed",
                        WorkflowRunState.CANCELLED: "Workflow run cancelled",
                        WorkflowRunState.UNKNOWN: "Workflow run outcome unknown",
                    }
                    self._append_run_event(
                        connection,
                        owner_id=owner_id,
                        workflow_run_id=workflow_run_id,
                        event_type=f"workflow.{next_state.value.casefold()}",
                        message=event_messages[next_state],
                        occurred_at=timestamp,
                    )
                    connection.commit()
                    committed = True
                    return self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowRunNotFound, WorkflowRunConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow run state could not be persisted."
            ) from None

    def transition_node_run_state(
        self,
        workflow_run_id: str,
        node_run_id: str,
        next_state: NodeRunState,
        *,
        owner_id: str,
        expected_version: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        for value, label in (
            (workflow_run_id, "workflow run ID"),
            (node_run_id, "node run ID"),
        ):
            if (
                not isinstance(value, str)
                or len(value) != 32
                or any(character not in "0123456789abcdef" for character in value)
            ):
                raise ValueError(f"{label} is invalid")
        if not isinstance(next_state, NodeRunState):
            raise TypeError("next_state must be a NodeRunState")
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version must be a non-negative integer")
        timestamp = _utc_text(_utc_datetime(now or self._clock()))
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    record = self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                    if (
                        record["workflow_run"]["state"]
                        != WorkflowRunState.RUNNING.value
                    ):
                        raise WorkflowRunConflict(
                            "node runs may transition only while the workflow "
                            "run is RUNNING"
                        )
                    node_payload = next(
                        (
                            item
                            for item in record["node_runs"]
                            if item["node_run_id"] == node_run_id
                        ),
                        None,
                    )
                    if node_payload is None:
                        raise WorkflowRunNotFound("node run not found")
                    node_run = NodeRunRecord.model_validate_json(
                        _canonical_json(node_payload)
                    )
                    try:
                        updated = transition_node_run(
                            node_run, next_state, expected_version=expected_version
                        )
                    except (WorkflowConflictError, WorkflowContractError):
                        raise WorkflowRunConflict(
                            "node run state or expected version conflicts"
                        ) from None
                    cursor = connection.execute(
                        """
                        UPDATE workflow_node_runs
                        SET state=?, version=?, updated_at=?
                        WHERE owner_id=? AND workflow_run_id=?
                          AND node_run_id=? AND version=?
                        """,
                        (
                            next_state.value,
                            updated.version,
                            timestamp,
                            owner_id,
                            workflow_run_id,
                            node_run_id,
                            expected_version,
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise WorkflowRunConflict(
                            "node run state or expected version conflicts"
                        )
                    event_messages = {
                        NodeRunState.READY: "Workflow node ready",
                        NodeRunState.RUNNING: "Workflow node started",
                        NodeRunState.SUCCEEDED: "Workflow node succeeded",
                        NodeRunState.FAILED: "Workflow node failed",
                        NodeRunState.SKIPPED: "Workflow node skipped",
                        NodeRunState.UNKNOWN: "Workflow node outcome unknown",
                    }
                    self._append_run_event(
                        connection,
                        owner_id=owner_id,
                        workflow_run_id=workflow_run_id,
                        node_run_id=node_run_id,
                        event_type=f"node.{next_state.value.casefold()}",
                        message=event_messages[next_state],
                        occurred_at=timestamp,
                    )
                    connection.commit()
                    committed = True
                    return self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowRunNotFound, WorkflowRunConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow node state could not be persisted."
            ) from None

    def list_queued_runs(self, *, limit: int = 5) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("queued run limit must be between 1 and 10")
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT owner_id, workflow_run_id
                    FROM workflow_runs
                    WHERE state='QUEUED'
                    ORDER BY created_at, workflow_run_id
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                return [
                    {"owner_id": row["owner_id"], "workflow_run_id": row["workflow_run_id"]}
                    for row in rows
                ]
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Queued workflow runs could not be read."
            ) from None

    def is_run_cancellation_requested(
        self, workflow_run_id: str, owner_id: str
    ) -> bool:
        owner_id = _validate_owner(owner_id)
        if (
            not isinstance(workflow_run_id, str)
            or len(workflow_run_id) != 32
            or any(character not in "0123456789abcdef" for character in workflow_run_id)
        ):
            raise ValueError("workflow run ID is invalid")
        try:
            with self._connection() as connection:
                row = connection.execute(
                    """
                    SELECT 1 FROM workflow_run_events
                    WHERE owner_id=? AND workflow_run_id=?
                      AND event_type='workflow.cancel_requested'
                    LIMIT 1
                    """,
                    (owner_id, workflow_run_id),
                ).fetchone()
                return row is not None
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow cancellation state could not be read."
            ) from None

    def request_run_cancellation(
        self, workflow_run_id: str, *, owner_id: str, now: datetime | None = None
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        if (
            not isinstance(workflow_run_id, str)
            or len(workflow_run_id) != 32
            or any(character not in "0123456789abcdef" for character in workflow_run_id)
        ):
            raise ValueError("workflow run ID is invalid")
        timestamp = _utc_text(_utc_datetime(now or self._clock()))
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    record = self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                    current_state = WorkflowRunState(record["workflow_run"]["state"])
                    if current_state == WorkflowRunState.RUNNING:
                        existing = connection.execute(
                            """
                            SELECT 1 FROM workflow_run_events
                            WHERE owner_id=? AND workflow_run_id=?
                              AND event_type='workflow.cancel_requested'
                            LIMIT 1
                            """,
                            (owner_id, workflow_run_id),
                        ).fetchone()
                        if existing is not None:
                            connection.commit()
                            committed = True
                            return self._get_run_record(
                                connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                            )
                        node_states = {item["state"] for item in record["node_runs"]}
                        if node_states.issubset({
                            NodeRunState.SUCCEEDED.value,
                            NodeRunState.FAILED.value,
                            NodeRunState.SKIPPED.value,
                            NodeRunState.UNKNOWN.value,
                        }):
                            raise WorkflowRunConflict("workflow run has no cancellable work")
                        self._append_run_event(
                            connection,
                            owner_id=owner_id,
                            workflow_run_id=workflow_run_id,
                            event_type="workflow.cancel_requested",
                            message="Workflow cancellation requested",
                            occurred_at=timestamp,
                        )
                    elif current_state in {WorkflowRunState.CREATED, WorkflowRunState.QUEUED}:
                        for node_run in record["node_runs"]:
                            if node_run["state"] != NodeRunState.PENDING.value:
                                raise WorkflowRunConflict(
                                    "unstarted workflow contains an unexpected node state"
                                )
                            cursor = connection.execute(
                                """
                                UPDATE workflow_node_runs
                                SET state='SKIPPED', version=version+1, updated_at=?
                                WHERE owner_id=? AND workflow_run_id=?
                                  AND node_run_id=? AND version=?
                                """,
                                (
                                    timestamp,
                                    owner_id,
                                    workflow_run_id,
                                    node_run["node_run_id"],
                                    node_run["version"],
                                ),
                            )
                            if cursor.rowcount != 1:
                                raise WorkflowRunConflict("node run changed during cancellation")
                            self._append_run_event(
                                connection,
                                owner_id=owner_id,
                                workflow_run_id=workflow_run_id,
                                node_run_id=node_run["node_run_id"],
                                event_type="node.skipped",
                                message="Workflow node skipped",
                                occurred_at=timestamp,
                            )
                        snapshot = WorkflowRunSnapshot.model_validate_json(
                            _canonical_json(record["snapshot"])
                        )
                        updated = transition_workflow_run(
                            snapshot,
                            WorkflowRunState.CANCELLED,
                            expected_version=record["workflow_run"]["version"],
                        )
                        cursor = connection.execute(
                            """
                            UPDATE workflow_runs
                            SET state='CANCELLED', version=?, snapshot_json=?, updated_at=?
                            WHERE owner_id=? AND workflow_run_id=? AND version=?
                            """,
                            (
                                updated.version,
                                _canonical_json(updated.model_dump(mode="json")),
                                timestamp,
                                owner_id,
                                workflow_run_id,
                                record["workflow_run"]["version"],
                            ),
                        )
                        if cursor.rowcount != 1:
                            raise WorkflowRunConflict("workflow run changed during cancellation")
                        self._append_run_event(
                            connection,
                            owner_id=owner_id,
                            workflow_run_id=workflow_run_id,
                            event_type="workflow.cancelled",
                            message="Workflow run cancelled",
                            occurred_at=timestamp,
                        )
                    else:
                        raise WorkflowRunConflict("workflow run is already terminal")
                    connection.commit()
                    committed = True
                    return self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowRunNotFound, WorkflowRunConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow cancellation could not be persisted."
            ) from None

    def mark_run_unknown(
        self, workflow_run_id: str, *, owner_id: str, now: datetime | None = None
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        if (
            not isinstance(workflow_run_id, str)
            or len(workflow_run_id) != 32
            or any(character not in "0123456789abcdef" for character in workflow_run_id)
        ):
            raise ValueError("workflow run ID is invalid")
        timestamp = _utc_text(_utc_datetime(now or self._clock()))
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    record = self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                    if record["workflow_run"]["state"] == WorkflowRunState.UNKNOWN.value:
                        connection.commit()
                        committed = True
                        return record
                    if record["workflow_run"]["state"] != WorkflowRunState.RUNNING.value:
                        raise WorkflowRunConflict("only an interrupted running workflow can become unknown")
                    for node_run in record["node_runs"]:
                        if node_run["state"] not in {
                            NodeRunState.PENDING.value,
                            NodeRunState.READY.value,
                            NodeRunState.RUNNING.value,
                        }:
                            continue
                        parsed = NodeRunRecord.model_validate_json(_canonical_json(node_run))
                        updated_node = transition_node_run(
                            parsed, NodeRunState.UNKNOWN, expected_version=parsed.version
                        )
                        cursor = connection.execute(
                            """
                            UPDATE workflow_node_runs
                            SET state='UNKNOWN', version=?, updated_at=?
                            WHERE owner_id=? AND workflow_run_id=?
                              AND node_run_id=? AND version=?
                            """,
                            (
                                updated_node.version,
                                timestamp,
                                owner_id,
                                workflow_run_id,
                                parsed.node_run_id,
                                parsed.version,
                            ),
                        )
                        if cursor.rowcount != 1:
                            raise WorkflowRunConflict("node run changed during recovery")
                        self._append_run_event(
                            connection,
                            owner_id=owner_id,
                            workflow_run_id=workflow_run_id,
                            node_run_id=parsed.node_run_id,
                            event_type="node.unknown",
                            message="Workflow node outcome unknown",
                            occurred_at=timestamp,
                        )
                    snapshot = WorkflowRunSnapshot.model_validate_json(
                        _canonical_json(record["snapshot"])
                    )
                    updated_run = transition_workflow_run(
                        snapshot,
                        WorkflowRunState.UNKNOWN,
                        expected_version=record["workflow_run"]["version"],
                    )
                    cursor = connection.execute(
                        """
                        UPDATE workflow_runs
                        SET state='UNKNOWN', version=?, snapshot_json=?, updated_at=?
                        WHERE owner_id=? AND workflow_run_id=? AND version=?
                        """,
                        (
                            updated_run.version,
                            _canonical_json(updated_run.model_dump(mode="json")),
                            timestamp,
                            owner_id,
                            workflow_run_id,
                            record["workflow_run"]["version"],
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise WorkflowRunConflict("workflow run changed during recovery")
                    self._append_run_event(
                        connection,
                        owner_id=owner_id,
                        workflow_run_id=workflow_run_id,
                        event_type="workflow.unknown",
                        message="Workflow run outcome unknown",
                        occurred_at=timestamp,
                    )
                    connection.commit()
                    committed = True
                    return self._get_run_record(
                        connection, owner_id=owner_id, workflow_run_id=workflow_run_id
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowRunNotFound, WorkflowRunConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowRunCommittedButUnverified(workflow_run_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow run recovery could not be persisted."
            ) from None

    def recover_interrupted_runs(self) -> int:
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT owner_id, workflow_run_id
                    FROM workflow_runs WHERE state='RUNNING'
                    ORDER BY created_at, workflow_run_id
                    """
                ).fetchall()
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Interrupted workflow runs could not be listed."
            ) from None
        recovered = 0
        for row in rows:
            try:
                self.record_run_failure_diagnostic(
                    row["workflow_run_id"],
                    owner_id=row["owner_id"],
                    failure_code="WORKER_INTERRUPTED",
                    stage="RECOVERY",
                    remediation_code="REVIEW_UNKNOWN_RUN",
                )
            except WorkflowRunConflict:
                # Preserve the first fixed diagnostic if an earlier recovery
                # attempt recorded one before the state transition completed.
                pass
            self.mark_run_unknown(row["workflow_run_id"], owner_id=row["owner_id"])
            recovered += 1
        return recovered

    def create_draft(
        self,
        *,
        owner_id: str,
        name: str,
        nodes: Sequence[NodeDefinition],
        edges: Sequence[WorkflowEdge],
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        name = _safe_name(name)
        idempotency_key = _validate_idempotency_key(idempotency_key)
        request_digest = _request_digest(name, nodes, edges)
        current_time = _utc_datetime(now or self._clock())
        timestamp = _utc_text(current_time)
        definition_id = uuid.uuid4().hex
        definition = WorkflowDefinition(
            definition_id=definition_id,
            owner_id=owner_id,
            version=1,
            name=name,
            nodes=tuple(nodes),
            edges=tuple(edges),
            updated_at=current_time,
        )
        definition_json = _serialize_definition(definition)
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        """
                        SELECT definition_id, creation_digest
                        FROM workflow_heads WHERE owner_id=? AND idempotency_key=?
                        """,
                        (owner_id, idempotency_key),
                    ).fetchone()
                    if existing is not None:
                        if existing["creation_digest"] != request_digest:
                            raise WorkflowDefinitionConflict(
                                "idempotency key was reused for another workflow"
                            )
                        definition_id = existing["definition_id"]
                        connection.commit()
                        committed = True
                        return self._get_record(
                            connection,
                            owner_id=owner_id,
                            definition_id=definition_id,
                            version=1,
                        )
                    owner_count = connection.execute(
                        "SELECT COUNT(*) FROM workflow_heads WHERE owner_id=?",
                        (owner_id,),
                    ).fetchone()[0]
                    if owner_count >= MAX_WORKFLOWS_PER_OWNER:
                        raise WorkflowDefinitionConflict("workflow owner quota reached")
                    connection.execute(
                        """
                        INSERT INTO workflow_heads (
                            owner_id, definition_id, name, current_version,
                            idempotency_key, creation_digest, created_at, updated_at
                        ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                        """,
                        (
                            owner_id,
                            definition_id,
                            name,
                            idempotency_key,
                            request_digest,
                            timestamp,
                            timestamp,
                        ),
                    )
                    connection.execute(
                        """
                        INSERT INTO workflow_versions (
                            owner_id, definition_id, version, schema_version,
                            definition_json, definition_digest, idempotency_key,
                            request_digest, created_at, updated_at
                        ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            owner_id,
                            definition_id,
                            definition.schema_version,
                            definition_json,
                            definition.definition_digest,
                            idempotency_key,
                            request_digest,
                            timestamp,
                            timestamp,
                        ),
                    )
                    self._append_event(
                        connection,
                        owner_id=owner_id,
                        definition_id=definition_id,
                        version=1,
                        event_type="CREATED",
                        occurred_at=timestamp,
                    )
                    connection.commit()
                    committed = True
                    return self._get_record(
                        connection,
                        owner_id=owner_id,
                        definition_id=definition_id,
                        version=1,
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowDefinitionNotFound, WorkflowDefinitionConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowDefinitionCommittedButUnverified(definition_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowDefinitionCommittedButUnverified(definition_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow definition could not be persisted."
            ) from None

    def create_version(
        self,
        definition_id: str,
        *,
        owner_id: str,
        expected_version: int,
        name: str,
        nodes: Sequence[NodeDefinition],
        edges: Sequence[WorkflowEdge],
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        definition_id = _validate_definition_id(definition_id)
        idempotency_key = _validate_idempotency_key(idempotency_key)
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("expected_version must be a positive integer")
        request_name = _safe_name(name)
        request_digest = _request_digest(request_name, nodes, edges)
        current_time = _utc_datetime(now or self._clock())
        timestamp = _utc_text(current_time)
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        """
                        SELECT definition_id, version, request_digest
                        FROM workflow_versions
                        WHERE owner_id=? AND idempotency_key=?
                        """,
                        (owner_id, idempotency_key),
                    ).fetchone()
                    if existing is not None:
                        if (
                            existing["definition_id"] != definition_id
                            or existing["request_digest"] != request_digest
                        ):
                            raise WorkflowDefinitionConflict(
                                "idempotency key was reused for another workflow version"
                            )
                        version = int(existing["version"])
                        connection.commit()
                        committed = True
                        return self._get_record(
                            connection,
                            owner_id=owner_id,
                            definition_id=definition_id,
                            version=version,
                        )
                    head = connection.execute(
                        """
                        SELECT current_version, name FROM workflow_heads
                        WHERE owner_id=? AND definition_id=?
                        """,
                        (owner_id, definition_id),
                    ).fetchone()
                    if head is None:
                        raise WorkflowDefinitionNotFound("workflow definition not found")
                    if int(head["current_version"]) != expected_version:
                        raise WorkflowDefinitionConflict("workflow definition version is stale")
                    version_count = connection.execute(
                        """
                        SELECT COUNT(*) FROM workflow_versions
                        WHERE owner_id=? AND definition_id=?
                        """,
                        (owner_id, definition_id),
                    ).fetchone()[0]
                    if version_count >= MAX_VERSIONS_PER_DEFINITION:
                        raise WorkflowDefinitionConflict("workflow version quota reached")
                    version = expected_version + 1
                    version_name = request_name
                    definition = WorkflowDefinition(
                        definition_id=definition_id,
                        owner_id=owner_id,
                        version=version,
                        name=version_name,
                        nodes=tuple(nodes),
                        edges=tuple(edges),
                        updated_at=current_time,
                    )
                    definition_json = _serialize_definition(definition)
                    actual_request_digest = _request_digest(version_name, nodes, edges)
                    connection.execute(
                        """
                        INSERT INTO workflow_versions (
                            owner_id, definition_id, version, schema_version,
                            definition_json, definition_digest, idempotency_key,
                            request_digest, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            owner_id,
                            definition_id,
                            version,
                            definition.schema_version,
                            definition_json,
                            definition.definition_digest,
                            idempotency_key,
                            actual_request_digest,
                            timestamp,
                            timestamp,
                        ),
                    )
                    updated_head = connection.execute(
                        """
                        UPDATE workflow_heads
                        SET name=?, current_version=?, updated_at=?
                        WHERE owner_id=? AND definition_id=? AND current_version=?
                        """,
                        (
                            version_name,
                            version,
                            timestamp,
                            owner_id,
                            definition_id,
                            expected_version,
                        ),
                    )
                    if updated_head.rowcount != 1:
                        raise WorkflowDefinitionConflict("workflow definition version is stale")
                    self._append_event(
                        connection,
                        owner_id=owner_id,
                        definition_id=definition_id,
                        version=version,
                        event_type="VERSION_CREATED",
                        occurred_at=timestamp,
                    )
                    connection.commit()
                    committed = True
                    return self._get_record(
                        connection,
                        owner_id=owner_id,
                        definition_id=definition_id,
                        version=version,
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowDefinitionNotFound, WorkflowDefinitionConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowDefinitionCommittedButUnverified(definition_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowDefinitionCommittedButUnverified(definition_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow definition version could not be persisted."
            ) from None

    def publish(
        self,
        definition_id: str,
        version: int,
        *,
        owner_id: str,
        expected_lifecycle_version: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return self._transition_lifecycle(
            definition_id,
            version,
            owner_id=owner_id,
            expected_lifecycle_version=expected_lifecycle_version,
            target="PUBLISHED",
            now=now,
        )

    def activate(
        self,
        definition_id: str,
        version: int,
        *,
        owner_id: str,
        expected_lifecycle_version: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return self._transition_lifecycle(
            definition_id,
            version,
            owner_id=owner_id,
            expected_lifecycle_version=expected_lifecycle_version,
            target="ACTIVE",
            now=now,
        )

    def deactivate(
        self,
        definition_id: str,
        version: int,
        *,
        owner_id: str,
        expected_lifecycle_version: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return self._transition_lifecycle(
            definition_id,
            version,
            owner_id=owner_id,
            expected_lifecycle_version=expected_lifecycle_version,
            target="PUBLISHED",
            now=now,
            allow_active_only=True,
        )

    def _transition_lifecycle(
        self,
        definition_id: str,
        version: int,
        *,
        owner_id: str,
        expected_lifecycle_version: int,
        target: str,
        now: datetime | None,
        allow_active_only: bool = False,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        definition_id = _validate_definition_id(definition_id)
        if type(version) is not int or version < 1:
            raise ValueError("version must be a positive integer")
        if type(expected_lifecycle_version) is not int or expected_lifecycle_version < 0:
            raise ValueError("expected_lifecycle_version must be a non-negative integer")
        if target not in _LIFECYCLE_STATES:
            raise ValueError("lifecycle target is invalid")
        current_time = _utc_datetime(now or self._clock())
        timestamp = _utc_text(current_time)
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    row = connection.execute(
                        """
                        SELECT lifecycle_status, lifecycle_version
                        FROM workflow_versions
                        WHERE owner_id=? AND definition_id=? AND version=?
                        """,
                        (owner_id, definition_id, version),
                    ).fetchone()
                    if row is None:
                        raise WorkflowDefinitionNotFound("workflow definition not found")
                    if int(row["lifecycle_version"]) != expected_lifecycle_version:
                        raise WorkflowDefinitionConflict("workflow lifecycle version is stale")
                    current = row["lifecycle_status"]
                    allowed = (
                        current == "ACTIVE" and target == "PUBLISHED"
                        if allow_active_only
                        else (
                            (current == "DRAFT" and target == "PUBLISHED")
                            or (current == "PUBLISHED" and target == "ACTIVE")
                        )
                    )
                    if not allowed:
                        raise WorkflowDefinitionConflict(
                            "workflow lifecycle transition is not allowed"
                        )
                    if target == "ACTIVE":
                        active = connection.execute(
                            """
                            SELECT version, lifecycle_version
                            FROM workflow_versions
                            WHERE owner_id=? AND definition_id=? AND lifecycle_status='ACTIVE'
                            """,
                            (owner_id, definition_id),
                        ).fetchone()
                        if active is not None:
                            previous_version = int(active["version"])
                            connection.execute(
                                """
                                UPDATE workflow_versions
                                SET lifecycle_status='PUBLISHED',
                                    lifecycle_version=lifecycle_version+1,
                                    updated_at=?
                                WHERE owner_id=? AND definition_id=? AND version=?
                                """,
                                (timestamp, owner_id, definition_id, previous_version),
                            )
                            self._append_event(
                                connection,
                                owner_id=owner_id,
                                definition_id=definition_id,
                                version=previous_version,
                                event_type="DEACTIVATED",
                                occurred_at=timestamp,
                            )
                    published_at = timestamp if target == "PUBLISHED" else None
                    activated_at = timestamp if target == "ACTIVE" else None
                    connection.execute(
                        """
                        UPDATE workflow_versions
                        SET lifecycle_status=?, lifecycle_version=lifecycle_version+1,
                            published_at=COALESCE(?, published_at),
                            activated_at=COALESCE(?, activated_at),
                            updated_at=?
                        WHERE owner_id=? AND definition_id=? AND version=?
                          AND lifecycle_version=?
                        """,
                        (
                            target,
                            published_at,
                            activated_at,
                            timestamp,
                            owner_id,
                            definition_id,
                            version,
                            expected_lifecycle_version,
                        ),
                    )
                    event_type = {
                        "PUBLISHED": "PUBLISHED",
                        "ACTIVE": "ACTIVATED",
                    }[target]
                    self._append_event(
                        connection,
                        owner_id=owner_id,
                        definition_id=definition_id,
                        version=version,
                        event_type=event_type,
                        occurred_at=timestamp,
                    )
                    connection.execute(
                        """
                        UPDATE workflow_heads SET updated_at=?
                        WHERE owner_id=? AND definition_id=?
                        """,
                        (timestamp, owner_id, definition_id),
                    )
                    connection.commit()
                    committed = True
                    return self._get_record(
                        connection,
                        owner_id=owner_id,
                        definition_id=definition_id,
                        version=version,
                    )
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowDefinitionNotFound, WorkflowDefinitionConflict, ValueError):
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowDefinitionCommittedButUnverified(definition_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowDefinitionCommittedButUnverified(definition_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow lifecycle change could not be persisted."
            ) from None

    def get_for_owner(
        self,
        definition_id: str,
        owner_id: str,
        *,
        version: int | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        definition_id = _validate_definition_id(definition_id)
        try:
            with self._connection() as connection:
                if version is None:
                    head = connection.execute(
                        """
                        SELECT current_version FROM workflow_heads
                        WHERE owner_id=? AND definition_id=?
                        """,
                        (owner_id, definition_id),
                    ).fetchone()
                    if head is None:
                        raise WorkflowDefinitionNotFound("workflow definition not found")
                    version = int(head["current_version"])
                return self._get_record(
                    connection,
                    owner_id=owner_id,
                    definition_id=definition_id,
                    version=version,
                )
        except WorkflowDefinitionNotFound:
            raise
        except WorkflowDefinitionStoreUnavailable:
            raise
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow definition could not be read."
            ) from None

    def list_for_owner(self, owner_id: str, *, limit: int = 25) -> list[dict[str, Any]]:
        owner_id = _validate_owner(owner_id)
        if type(limit) is not int or not 1 <= limit <= MAX_WORKFLOWS_PER_QUERY:
            raise ValueError("limit must be between 1 and 25")
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT h.definition_id, h.name, h.current_version, h.updated_at,
                        v.lifecycle_status,
                        (
                            SELECT MAX(active.version)
                            FROM workflow_versions AS active
                            WHERE active.owner_id=h.owner_id
                              AND active.definition_id=h.definition_id
                              AND active.lifecycle_status='ACTIVE'
                        ) AS active_version
                    FROM workflow_heads AS h
                    JOIN workflow_versions AS v
                      ON v.owner_id=h.owner_id
                     AND v.definition_id=h.definition_id
                     AND v.version=h.current_version
                    WHERE h.owner_id=?
                    ORDER BY h.updated_at DESC, h.definition_id DESC
                    LIMIT ?
                    """,
                    (owner_id, limit),
                ).fetchall()
                return [
                    {
                        "definition_id": row["definition_id"],
                        "name": row["name"],
                        "current_version": int(row["current_version"]),
                        "lifecycle_status": row["lifecycle_status"],
                        "active_version": (
                            int(row["active_version"])
                            if row["active_version"] is not None
                            else None
                        ),
                        "updated_at": row["updated_at"],
                    }
                    for row in rows
                ]
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow definitions could not be listed."
            ) from None


    @staticmethod
    def _get_monitor_group(
        connection: sqlite3.Connection, *, owner_id: str, group_id: str
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            SELECT group_id, name, normalized_name, kind, match_state, version, created_at, updated_at
            FROM workflow_monitor_groups
            WHERE owner_id=? AND group_id=?
            """,
            (owner_id, group_id),
        ).fetchone()
        if row is None:
            raise WorkflowMonitorGroupNotFound("workflow monitor group not found")
        member_rows = connection.execute(
            """
            SELECT workflow_run_id
            FROM workflow_monitor_group_runs
            WHERE owner_id=? AND group_id=?
            ORDER BY ordinal ASC
            """,
            (owner_id, group_id),
        ).fetchall()
        try:
            kind, run_ids, state = _validate_monitor_group_fields(
                kind=row["kind"],
                run_ids=[item["workflow_run_id"] for item in member_rows],
                state=row["match_state"],
                allow_empty_manual=True,
            )
            name, normalized_name = _validate_monitor_group_name(row["name"])
            if normalized_name != row["normalized_name"]:
                raise ValueError("monitor group name normalization is inconsistent")
        except (TypeError, ValueError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow Monitor group data is invalid."
            ) from None
        return {
            "group_id": row["group_id"],
            "name": name,
            "kind": kind,
            "run_ids": run_ids,
            "state": state,
            "version": int(row["version"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_monitor_groups_for_owner(self, owner_id: str) -> list[dict[str, Any]]:
        owner_id = _validate_owner(owner_id)
        try:
            with self._lock, self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT group_id
                    FROM workflow_monitor_groups
                    WHERE owner_id=?
                    ORDER BY created_at ASC, group_id ASC
                    LIMIT ?
                    """,
                    (owner_id, MAX_MONITOR_GROUPS_PER_OWNER + 1),
                ).fetchall()
                if len(rows) > MAX_MONITOR_GROUPS_PER_OWNER:
                    raise WorkflowDefinitionStoreUnavailable(
                        "Workflow Monitor group quota is inconsistent."
                    )
                return [
                    self._get_monitor_group(
                        connection, owner_id=owner_id, group_id=row["group_id"]
                    )
                    for row in rows
                ]
        except WorkflowDefinitionStoreUnavailable:
            raise
        except (sqlite3.Error, OSError):
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow Monitor groups could not be listed."
            ) from None

    def create_monitor_group(
        self,
        *,
        owner_id: str,
        name: str,
        kind: str,
        run_ids: Sequence[str],
        state: str | None,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        idempotency_key = _validate_idempotency_key(idempotency_key)
        normalized_name, normalized_key = _validate_monitor_group_name(name)
        kind, normalized_ids, state = _validate_monitor_group_fields(
            kind=kind, run_ids=run_ids, state=state
        )
        digest = hashlib.sha256(
            _canonical_json(
                {
                    "name": normalized_name,
                    "kind": kind,
                    "run_ids": normalized_ids,
                    "state": state,
                }
            ).encode("utf-8")
        ).hexdigest()
        group_id = uuid.uuid4().hex
        timestamp = _utc_text(now or self._clock())
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        """
                        SELECT group_id, request_digest
                        FROM workflow_monitor_groups
                        WHERE owner_id=? AND idempotency_key=?
                        """,
                        (owner_id, idempotency_key),
                    ).fetchone()
                    if existing is not None:
                        if existing["request_digest"] != digest:
                            raise WorkflowMonitorGroupConflict(
                                "monitor group idempotency key was reused"
                            )
                        result = self._get_monitor_group(
                            connection, owner_id=owner_id, group_id=existing["group_id"]
                        )
                        connection.commit()
                        return result
                    count = connection.execute(
                        "SELECT COUNT(*) FROM workflow_monitor_groups WHERE owner_id=?",
                        (owner_id,),
                    ).fetchone()[0]
                    if count >= MAX_MONITOR_GROUPS_PER_OWNER:
                        raise WorkflowMonitorGroupConflict("monitor group quota reached")
                    if normalized_ids:
                        placeholders = ",".join("?" for _ in normalized_ids)
                        owned = connection.execute(
                            f"""
                            SELECT COUNT(*) FROM workflow_runs
                            WHERE owner_id=? AND workflow_run_id IN ({placeholders})
                            """,
                            (owner_id, *normalized_ids),
                        ).fetchone()[0]
                        if owned != len(normalized_ids):
                            raise WorkflowRunNotFound("workflow run not found")
                    connection.execute(
                        """
                        INSERT INTO workflow_monitor_groups (
                            owner_id, group_id, name, normalized_name, kind,
                            match_state, version, idempotency_key, request_digest,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                        """,
                        (
                            owner_id, group_id, normalized_name, normalized_key, kind,
                            state, idempotency_key, digest, timestamp, timestamp,
                        ),
                    )
                    for ordinal, run_id in enumerate(normalized_ids):
                        connection.execute(
                            """
                            INSERT INTO workflow_monitor_group_runs (
                                owner_id, group_id, workflow_run_id, ordinal
                            ) VALUES (?, ?, ?, ?)
                            """,
                            (owner_id, group_id, run_id, ordinal),
                        )
                    result = self._get_monitor_group(
                        connection, owner_id=owner_id, group_id=group_id
                    )
                    connection.commit()
                    committed = True
                    return result
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowMonitorGroupConflict, WorkflowRunNotFound, ValueError, TypeError):
            raise
        except sqlite3.IntegrityError:
            raise WorkflowMonitorGroupConflict(
                "monitor group name or identity conflicts"
            ) from None
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowMonitorGroupCommittedButUnverified(group_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowMonitorGroupCommittedButUnverified(group_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow Monitor group could not be created."
            ) from None

    def update_monitor_group(
        self,
        *,
        owner_id: str,
        group_id: str,
        expected_version: int,
        name: str,
        kind: str,
        run_ids: Sequence[str],
        state: str | None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner_id)
        group_id = _validate_definition_id(group_id)
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("expected monitor group version must be positive")
        normalized_name, normalized_key = _validate_monitor_group_name(name)
        kind, normalized_ids, state = _validate_monitor_group_fields(
            kind=kind, run_ids=run_ids, state=state
        )
        timestamp = _utc_text(now or self._clock())
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    current = connection.execute(
                        """
                        SELECT version FROM workflow_monitor_groups
                        WHERE owner_id=? AND group_id=?
                        """,
                        (owner_id, group_id),
                    ).fetchone()
                    if current is None:
                        raise WorkflowMonitorGroupNotFound("workflow monitor group not found")
                    if int(current["version"]) != expected_version:
                        raise WorkflowMonitorGroupConflict("monitor group version is stale")
                    if normalized_ids:
                        placeholders = ",".join("?" for _ in normalized_ids)
                        owned = connection.execute(
                            f"""
                            SELECT COUNT(*) FROM workflow_runs
                            WHERE owner_id=? AND workflow_run_id IN ({placeholders})
                            """,
                            (owner_id, *normalized_ids),
                        ).fetchone()[0]
                        if owned != len(normalized_ids):
                            raise WorkflowRunNotFound("workflow run not found")
                    connection.execute(
                        """
                        UPDATE workflow_monitor_groups
                        SET name=?, normalized_name=?, kind=?, match_state=?,
                            version=version+1, updated_at=?
                        WHERE owner_id=? AND group_id=? AND version=?
                        """,
                        (
                            normalized_name, normalized_key, kind, state, timestamp,
                            owner_id, group_id, expected_version,
                        ),
                    )
                    connection.execute(
                        """
                        DELETE FROM workflow_monitor_group_runs
                        WHERE owner_id=? AND group_id=?
                        """,
                        (owner_id, group_id),
                    )
                    for ordinal, run_id in enumerate(normalized_ids):
                        connection.execute(
                            """
                            INSERT INTO workflow_monitor_group_runs (
                                owner_id, group_id, workflow_run_id, ordinal
                            ) VALUES (?, ?, ?, ?)
                            """,
                            (owner_id, group_id, run_id, ordinal),
                        )
                    result = self._get_monitor_group(
                        connection, owner_id=owner_id, group_id=group_id
                    )
                    connection.commit()
                    committed = True
                    return result
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except (WorkflowMonitorGroupNotFound, WorkflowMonitorGroupConflict, WorkflowRunNotFound, ValueError, TypeError):
            raise
        except sqlite3.IntegrityError:
            raise WorkflowMonitorGroupConflict(
                "monitor group name or identity conflicts"
            ) from None
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowMonitorGroupCommittedButUnverified(group_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowMonitorGroupCommittedButUnverified(group_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow Monitor group could not be updated."
            ) from None

    def delete_monitor_group(self, *, owner_id: str, group_id: str) -> None:
        owner_id = _validate_owner(owner_id)
        group_id = _validate_definition_id(group_id)
        committed = False
        try:
            with self._lock, self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    cursor = connection.execute(
                        """
                        DELETE FROM workflow_monitor_groups
                        WHERE owner_id=? AND group_id=?
                        """,
                        (owner_id, group_id),
                    )
                    if cursor.rowcount != 1:
                        raise WorkflowMonitorGroupNotFound("workflow monitor group not found")
                    connection.commit()
                    committed = True
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
        except WorkflowMonitorGroupNotFound:
            raise
        except WorkflowDefinitionStoreUnavailable as exc:
            if committed:
                raise WorkflowMonitorGroupCommittedButUnverified(group_id) from exc
            raise
        except (sqlite3.Error, OSError) as exc:
            if committed:
                raise WorkflowMonitorGroupCommittedButUnverified(group_id) from exc
            raise WorkflowDefinitionStoreUnavailable(
                "Workflow Monitor group could not be deleted."
            ) from None
