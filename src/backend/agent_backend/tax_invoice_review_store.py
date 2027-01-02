"""Protected, append-only local persistence for invoice human review.

The intake ledger remains metadata-only. Extracted values and reviewer events
live in this separate database under the same platform protection lease.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .platform_storage import PlatformStorageUnavailable, create_platform_secure_storage


class TaxInvoiceReviewUnavailable(RuntimeError):
    """Review persistence is unavailable; callers must fail closed."""

class TaxInvoiceReviewNotFound(RuntimeError):
    """The requested review snapshot does not belong to this owner."""

class TaxInvoiceReviewConflict(RuntimeError):
    """The requested review action is invalid for the current state."""

_ACTIONS = {"accept", "correct", "reject", "defer"}
_REASON_CODES = {
    "verified_against_source", "ocr_transcription_error", "wrong_field",
    "unsupported_document", "duplicate_document", "need_more_evidence", "other",
}
_ID = re.compile(r"^[0-9a-f]{32}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

def _timestamp() -> str:
    return datetime.now(UTC).isoformat()

def _owner(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError("review owner is invalid")
    return value

class SQLiteTaxInvoiceReviewStore:
    """Immutable OCR snapshots plus append-only, owner-scoped review events."""

    def __init__(self, path: Path | str, *, secure_storage=None) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_absolute():
            raise TaxInvoiceReviewUnavailable("Review database path must be absolute.")
        try:
            self._storage = secure_storage or create_platform_secure_storage()
        except PlatformStorageUnavailable:
            raise TaxInvoiceReviewUnavailable("Review database protection is unavailable.") from None
        self._lock = threading.RLock()
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with ExitStack() as stack:
            db = None
            try:
                lease = stack.enter_context(self._storage.protect_database(self.path))
                db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA busy_timeout=5000")
                db.execute("PRAGMA synchronous=FULL")
                if str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                    raise TaxInvoiceReviewUnavailable("Review database is not in WAL mode.")
                lease.verify()
            except TaxInvoiceReviewUnavailable:
                if db is not None:
                    db.close()
                raise
            except PlatformStorageUnavailable:
                if db is not None:
                    db.close()
                raise TaxInvoiceReviewUnavailable(
                    "Review database protection is unavailable."
                ) from None
            except (OSError, sqlite3.Error):
                if db is not None:
                    db.close()
                raise TaxInvoiceReviewUnavailable("Review database is unavailable.") from None
            try:
                # Exceptions from the caller must retain their original type;
                # only connection setup failures are translated above.
                yield db
            finally:
                try:
                    lease.verify()
                finally:
                    db.close()

    def _initialize(self) -> None:
        try:
            with self._lock, self._storage.protect_database(self.path) as lease:
                db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
                db.row_factory = sqlite3.Row
                try:
                    db.execute("PRAGMA journal_mode=WAL")
                    db.execute("PRAGMA foreign_keys=ON")
                    db.execute("PRAGMA busy_timeout=5000")
                    db.execute("PRAGMA synchronous=FULL")
                    integrity = db.execute("PRAGMA integrity_check").fetchone()
                    if not integrity or integrity[0] != "ok":
                        raise TaxInvoiceReviewUnavailable("Review database integrity check failed.")
                    version = int(db.execute("PRAGMA user_version").fetchone()[0])
                    if version not in (0, 1):
                        raise TaxInvoiceReviewUnavailable("Review database schema is unsupported.")
                    if version == 0:
                        db.executescript("""
                            CREATE TABLE review_snapshots (
                                source_id TEXT NOT NULL,
                                attempt_id TEXT NOT NULL,
                                owner_id TEXT NOT NULL,
                                filename TEXT NOT NULL,
                                content_sha256 TEXT NOT NULL,
                                payload_json TEXT NOT NULL,
                                created_at TEXT NOT NULL,
                                PRIMARY KEY(owner_id, attempt_id)
                            );
                            CREATE INDEX review_snapshots_owner_created
                                ON review_snapshots(owner_id, created_at DESC);
                            CREATE TABLE review_events (
                                event_id TEXT PRIMARY KEY,
                                owner_id TEXT NOT NULL,
                                source_id TEXT NOT NULL,
                                attempt_id TEXT NOT NULL,
                                action TEXT NOT NULL,
                                field_name TEXT,
                                corrected_value TEXT,
                                reason_code TEXT NOT NULL,
                                reviewer_id TEXT NOT NULL,
                                created_at TEXT NOT NULL,
                                FOREIGN KEY(owner_id, attempt_id)
                                    REFERENCES review_snapshots(owner_id, attempt_id)
                            );
                            CREATE INDEX review_events_snapshot
                                ON review_events(owner_id, attempt_id, created_at);
                            CREATE TRIGGER review_events_no_update
                                BEFORE UPDATE ON review_events
                                BEGIN SELECT RAISE(ABORT, 'review events are append-only'); END;
                            CREATE TRIGGER review_events_no_delete
                                BEFORE DELETE ON review_events
                                BEGIN SELECT RAISE(ABORT, 'review events are append-only'); END;
                            CREATE TRIGGER review_snapshots_no_update
                                BEFORE UPDATE ON review_snapshots
                                BEGIN SELECT RAISE(ABORT, 'review snapshots are immutable'); END;
                            CREATE TRIGGER review_snapshots_no_delete
                                BEFORE DELETE ON review_snapshots
                                BEGIN SELECT RAISE(ABORT, 'review snapshots are immutable'); END;
                            PRAGMA user_version=1;
                        """)
                    required_columns = {
                        "review_snapshots": {
                            "source_id", "attempt_id", "owner_id", "filename",
                            "content_sha256", "payload_json", "created_at",
                        },
                        "review_events": {
                            "event_id", "owner_id", "source_id", "attempt_id", "action",
                            "field_name", "corrected_value", "reason_code", "reviewer_id",
                            "created_at",
                        },
                    }
                    for table_name, expected in required_columns.items():
                        actual = {
                            str(row["name"])
                            for row in db.execute(f"PRAGMA table_info({table_name})")
                        }
                        if not expected.issubset(actual):
                            raise TaxInvoiceReviewUnavailable(
                                "Review database schema is incomplete."
                            )
                    triggers = {
                        str(row["name"])
                        for row in db.execute(
                            "SELECT name FROM sqlite_master WHERE type='trigger'"
                        )
                    }
                    if not {
                        "review_events_no_update", "review_events_no_delete",
                        "review_snapshots_no_update", "review_snapshots_no_delete",
                    }.issubset(triggers):
                        raise TaxInvoiceReviewUnavailable(
                            "Review database append-only protections are unavailable."
                        )
                    lease.verify()
                finally:
                    db.close()
        except TaxInvoiceReviewUnavailable:
            raise
        except (PlatformStorageUnavailable, OSError, sqlite3.Error):
            raise TaxInvoiceReviewUnavailable("Review database could not be initialized safely.") from None

    def save_snapshot(
        self, *, owner_id: str, source_id: str, attempt_id: str,
        filename: str, content_sha256: str, payload: dict[str, Any],
    ) -> None:
        owner = _owner(owner_id)
        if not _ID.fullmatch(source_id or "") or not _ID.fullmatch(attempt_id or ""):
            raise ValueError("review source or attempt identity is invalid")
        if not _SHA256.fullmatch(content_sha256 or ""):
            raise ValueError("review content digest is invalid")
        if not isinstance(filename, str) or not filename or len(filename) > 1024:
            raise ValueError("review filename is invalid")
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 2_000_000:
            raise ValueError("review snapshot exceeds the size limit")
        try:
            with self._lock, self._connection() as db:
                db.execute(
                    """INSERT INTO review_snapshots
                       (source_id,attempt_id,owner_id,filename,content_sha256,payload_json,created_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (source_id, attempt_id, owner, filename, content_sha256, encoded, _timestamp()),
                )
        except sqlite3.IntegrityError:
            # Idempotent retries are allowed only when the immutable snapshot matches.
            existing = self.get_snapshot(owner_id=owner, attempt_id=attempt_id)
            if existing is None or existing["payload"] != payload:
                raise TaxInvoiceReviewConflict("review snapshot already exists with different content.") from None

    def _read_one(self, db: sqlite3.Connection, owner: str, attempt: str):
        row = db.execute(
            """SELECT source_id,attempt_id,filename,content_sha256,payload_json,created_at
               FROM review_snapshots WHERE owner_id=? AND attempt_id=?""", (owner, attempt)
        ).fetchone()
        if row is None:
            return None
        events = db.execute(
            """SELECT event_id,action,field_name,corrected_value,reason_code,reviewer_id,created_at
               FROM review_events WHERE owner_id=? AND attempt_id=? ORDER BY rowid""",
            (owner, attempt),
        ).fetchall()
        event_list = [dict(item) for item in events]
        payload = json.loads(row["payload_json"])
        status = payload.get("triage_status", "PENDING_REVIEW")
        if status not in {"NEEDS_REVIEW", "SAMPLE_PENDING", "AUTO_CHECKED", "PENDING_REVIEW"}:
            status = "PENDING_REVIEW"
        for event in event_list:
            if event["action"] == "accept":
                status = "HUMAN_VERIFIED"
            elif event["action"] == "reject":
                status = "REJECTED"
            elif event["action"] == "defer":
                status = "DEFERRED"
        return {
            "source_file_id": row["source_id"], "attempt_id": row["attempt_id"],
            "filename": row["filename"], "content_sha256": row["content_sha256"],
            "created_at": row["created_at"], "payload": payload,
            "status": status, "events": event_list,
        }

    def get_snapshot(self, *, owner_id: str, attempt_id: str) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        if not _ID.fullmatch(attempt_id or ""):
            raise ValueError("review attempt identity is invalid")
        with self._connection() as db:
            return self._read_one(db, owner, attempt_id)

    def list_snapshots(self, *, owner_id: str, limit: int = 5000) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("review list limit is invalid")
        with self._connection() as db:
            rows = db.execute(
                """SELECT attempt_id FROM review_snapshots
                   WHERE owner_id=? ORDER BY created_at DESC LIMIT ?""", (owner, limit)
            ).fetchall()
            snapshots = [
                item for row in rows
                if (item := self._read_one(db, owner, str(row["attempt_id"]))) is not None
            ]
        priority = {
            "NEEDS_REVIEW": 0, "PENDING_REVIEW": 0, "DEFERRED": 1,
            "SAMPLE_PENDING": 2, "AUTO_CHECKED": 3,
            "HUMAN_VERIFIED": 4, "REJECTED": 5,
        }
        return sorted(
            snapshots,
            key=lambda item: (priority.get(item["status"], 6), item["created_at"]),
            reverse=False,
        )

    def record_duplicate_candidate(
        self, *, owner_id: str, source_id: str, candidate_path: str
    ) -> dict[str, Any] | None:
        """Append a scanner-discovered duplicate path to the original review item."""
        owner = _owner(owner_id)
        if not _ID.fullmatch(source_id or ""):
            raise ValueError("duplicate source identity is invalid")
        if not isinstance(candidate_path, str) or not candidate_path or len(candidate_path) > 1024:
            raise ValueError("duplicate candidate path is invalid")
        with self._lock, self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT attempt_id FROM review_snapshots
                   WHERE owner_id=? AND source_id=?
                   ORDER BY created_at DESC LIMIT 1""",
                (owner, source_id),
            ).fetchone()
            if row is None:
                return None
            attempt_id = str(row["attempt_id"])
            duplicate = db.execute(
                """SELECT 1 FROM review_events
                   WHERE owner_id=? AND attempt_id=? AND action='duplicate_candidate'
                     AND corrected_value=?""",
                (owner, attempt_id, candidate_path),
            ).fetchone()
            if duplicate is None:
                db.execute(
                    """INSERT INTO review_events
                       (event_id,owner_id,source_id,attempt_id,action,field_name,corrected_value,
                        reason_code,reviewer_id,created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        uuid.uuid4().hex, owner, source_id, attempt_id,
                        "duplicate_candidate", "duplicate_candidate_path", candidate_path,
                        "duplicate_document", "system:folder-scan", _timestamp(),
                    ),
                )
            db.commit()
            return self._read_one(db, owner, attempt_id)

    def append_action(
        self, *, owner_id: str, reviewer_id: str, attempt_id: str,
        action: str, reason_code: str, field_name: str | None = None,
        corrected_value: str | None = None,
    ) -> dict[str, Any]:
        owner = _owner(owner_id)
        reviewer = _owner(reviewer_id)
        if not _ID.fullmatch(attempt_id or ""):
            raise ValueError("review attempt identity is invalid")
        if action not in _ACTIONS or reason_code not in _REASON_CODES:
            raise ValueError("review action or reason code is invalid")
        if action == "correct":
            if not isinstance(field_name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", field_name):
                raise ValueError("corrected field name is invalid")
            if not isinstance(corrected_value, str) or len(corrected_value) > 4096:
                raise ValueError("corrected value is invalid")
        elif field_name is not None or corrected_value is not None:
            raise ValueError("field and value are only valid for corrections")
        with self._lock, self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            snapshot = self._read_one(db, owner, attempt_id)
            if snapshot is None:
                raise TaxInvoiceReviewNotFound("review snapshot not found")
            if snapshot["status"] in {"HUMAN_VERIFIED", "REJECTED"}:
                raise TaxInvoiceReviewConflict("review is already finalized")
            if action == "correct":
                names = {str(item.get("field_name")) for item in snapshot["payload"].get("fields", [])}
                if field_name not in names:
                    raise ValueError("corrected field is not present in the source snapshot")
            db.execute(
                """INSERT INTO review_events
                   (event_id,owner_id,source_id,attempt_id,action,field_name,corrected_value,
                    reason_code,reviewer_id,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, owner, snapshot["source_file_id"], attempt_id,
                 action, field_name, corrected_value, reason_code, reviewer, _timestamp()),
            )
            db.commit()
            return self._read_one(db, owner, attempt_id)



    def delete_attempt_history(self, *, owner_id: str, attempt_ids: list[str]) -> dict[str, int]:
        owner = _owner(owner_id)
        ids = list(dict.fromkeys(attempt_ids))
        if any(not _ID.fullmatch(item or "") for item in ids):
            raise ValueError("review attempt identity is invalid")
        if not ids:
            return {"snapshots": 0, "review_events": 0}
        marks = ",".join("?" for _ in ids)
        trigger_sql = {
            "review_events_no_delete": "CREATE TRIGGER review_events_no_delete BEFORE DELETE ON review_events BEGIN SELECT RAISE(ABORT, 'review events are append-only'); END",
            "review_snapshots_no_delete": "CREATE TRIGGER review_snapshots_no_delete BEFORE DELETE ON review_snapshots BEGIN SELECT RAISE(ABORT, 'review snapshots are immutable'); END",
        }
        try:
            with self._lock, self._connection() as db:
                db.execute("BEGIN IMMEDIATE")
                snapshots = int(db.execute(
                    f"SELECT COUNT(*) FROM review_snapshots WHERE owner_id=? AND attempt_id IN ({marks})",
                    [owner, *ids],
                ).fetchone()[0])
                events = int(db.execute(
                    f"SELECT COUNT(*) FROM review_events WHERE owner_id=? AND attempt_id IN ({marks})",
                    [owner, *ids],
                ).fetchone()[0])
                for name in trigger_sql:
                    db.execute(f"DROP TRIGGER {name}")
                db.execute(
                    f"DELETE FROM review_events WHERE owner_id=? AND attempt_id IN ({marks})",
                    [owner, *ids],
                )
                db.execute(
                    f"DELETE FROM review_snapshots WHERE owner_id=? AND attempt_id IN ({marks})",
                    [owner, *ids],
                )
                for statement in trigger_sql.values():
                    db.execute(statement)
                db.commit()
                return {"snapshots": snapshots, "review_events": events}
        except (sqlite3.Error, OSError):
            raise TaxInvoiceReviewUnavailable("Selected review history could not be deleted safely.") from None


    def count_attempt_history(self, *, owner_id: str, attempt_ids: list[str]) -> dict[str, int]:
        owner = _owner(owner_id)
        ids = list(dict.fromkeys(attempt_ids))
        if any(not _ID.fullmatch(item or "") for item in ids):
            raise ValueError("review attempt identity is invalid")
        if not ids:
            return {"snapshots": 0, "review_events": 0}
        marks = ",".join("?" for _ in ids)
        try:
            with self._connection() as db:
                snapshots = int(db.execute(
                    f"SELECT COUNT(*) FROM review_snapshots WHERE owner_id=? AND attempt_id IN ({marks})",
                    [owner, *ids],
                ).fetchone()[0])
                events = int(db.execute(
                    f"SELECT COUNT(*) FROM review_events WHERE owner_id=? AND attempt_id IN ({marks})",
                    [owner, *ids],
                ).fetchone()[0])
            return {"snapshots": snapshots, "review_events": events}
        except (sqlite3.Error, OSError):
            raise TaxInvoiceReviewUnavailable("Selected review history could not be counted.") from None

    def clear_owner_history(self, *, owner_id: str) -> dict[str, int]:
        """Explicit owner-scoped purge; ordinary review operations remain append-only."""
        owner = _owner(owner_id)
        trigger_sql = {
            "review_events_no_update": "CREATE TRIGGER review_events_no_update BEFORE UPDATE ON review_events BEGIN SELECT RAISE(ABORT, 'review events are append-only'); END",
            "review_events_no_delete": "CREATE TRIGGER review_events_no_delete BEFORE DELETE ON review_events BEGIN SELECT RAISE(ABORT, 'review events are append-only'); END",
            "review_snapshots_no_update": "CREATE TRIGGER review_snapshots_no_update BEFORE UPDATE ON review_snapshots BEGIN SELECT RAISE(ABORT, 'review snapshots are immutable'); END",
            "review_snapshots_no_delete": "CREATE TRIGGER review_snapshots_no_delete BEFORE DELETE ON review_snapshots BEGIN SELECT RAISE(ABORT, 'review snapshots are immutable'); END",
        }
        try:
            with self._lock, self._connection() as db:
                db.execute("BEGIN IMMEDIATE")
                snapshots = int(db.execute("SELECT COUNT(*) FROM review_snapshots WHERE owner_id=?", (owner,)).fetchone()[0])
                events = int(db.execute("SELECT COUNT(*) FROM review_events WHERE owner_id=?", (owner,)).fetchone()[0])
                for name in trigger_sql:
                    db.execute(f"DROP TRIGGER {name}")
                db.execute("DELETE FROM review_events WHERE owner_id=?", (owner,))
                db.execute("DELETE FROM review_snapshots WHERE owner_id=?", (owner,))
                for statement in trigger_sql.values():
                    db.execute(statement)
                db.commit()
                return {"snapshots": snapshots, "review_events": events}
        except (sqlite3.Error, OSError):
            raise TaxInvoiceReviewUnavailable("Imported review history could not be cleared safely.") from None
