"""Serial, dependency-aware bundle coordinator (P6-612-F5).

The coordinator only enqueues one child at a time through the existing
backend-owned install worker queue. It never launches a process itself.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from .approval_reservation_store import (
    ApprovalReservationBusy,
    ApprovalReservationError,
    ApprovalReservationExpired,
    ApprovalReservationNotFound,
    ApprovalReservationUnavailable,
    SQLiteApprovalReservationStore,
)
from .software_approval import InstallApprovalBinding
from .software_bundles import (
    BundleError,
    BundleItemBinding,
    BundleUnavailable,
    SQLiteBundleStore,
    canonical_bundle_digest,
    owner_digest,
    validate_dependency_order,
)

_LOGGER = logging.getLogger(__name__)
_ACTIVE_JOB_STATES = frozenset({"QUEUED", "CLAIMED", "STARTING", "RUNNING", "VERIFYING", "REBOOT_REQUIRED"})
_TERMINAL_CHILD_STATES = frozenset({
    "SUCCEEDED", "FAILED", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY",
})
_DEPENDENCY_FAILURE_STATES = frozenset({
    "FAILED", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY",
})


class BundleCoordinator:
    """Coordinates one child reservation at a time; worker owns execution."""

    def __init__(
        self,
        *,
        bundle_store: SQLiteBundleStore,
        approval_store: SQLiteApprovalReservationStore,
        owner_id: str,
        clock=None,
        execution_enabled: Callable[[], bool] | None = None,
        execution_lock: threading.RLock | None = None,
    ) -> None:
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("bundle coordinator owner is required")
        self._bundle_store = bundle_store
        self._approval_store = approval_store
        self._owner_id = owner_id
        self._clock = clock or (lambda: datetime.now(UTC))
        self._execution_enabled = execution_enabled or (lambda: False)
        self._execution_lock = execution_lock or threading.RLock()
        self._lock = threading.RLock()

    def run_once(self) -> bool:
        """Reconcile active child outcomes and enqueue at most one new child."""
        with self._lock:
            bundle_ids = self._bundle_store.list_active_execution_bundles(owner_id=self._owner_id)
            snapshots = []
            for bundle_id in bundle_ids:
                snapshot = self._bundle_store.get_execution_snapshot(
                    bundle_id=bundle_id,
                    owner_id=self._owner_id,
                )
                if not self._verify_bundle_snapshot(snapshot):
                    self._bundle_store.set_execution_state(
                        bundle_id=bundle_id,
                        owner_id=self._owner_id,
                        state="BLOCKED",
                    )
                    continue
                snapshots.append(snapshot)

            active_bundle_child = False
            for snapshot in snapshots:
                for item in snapshot["items"]:
                    if item["state"] not in _ACTIVE_JOB_STATES:
                        continue
                    active_bundle_child = True
                    self._reconcile_child(snapshot, item)
            if active_bundle_child:
                return False

            # Do not enqueue a bundle child while a standalone install or another
            # queue item is still active. The existing worker remains single-consumer.
            jobs = self._approval_store.list_install_jobs(owner_id=self._owner_id, limit=25)
            if any(job.get("state") in _ACTIVE_JOB_STATES for job in jobs):
                return False

            # Serialize the switch check with worker claims and settings writes.
            # A child already claimed before OFF is not force-cancelled.
            with self._execution_lock:
                allow_dispatch = self._execution_enabled()
                for bundle_id in bundle_ids:
                    snapshot = self._bundle_store.get_execution_snapshot(
                        bundle_id=bundle_id,
                        owner_id=self._owner_id,
                    )
                    if snapshot["state"] not in {"APPROVED", "RUNNING"}:
                        continue
                    if self._dispatch_next(snapshot, allow_dispatch=allow_dispatch):
                        return True
                return False

    def _verify_bundle_snapshot(self, snapshot: dict) -> bool:
        try:
            record = self._bundle_store.get(
                bundle_id=snapshot["bundle_id"],
                owner_id=self._owner_id,
            )
            items = tuple(
                BundleItemBinding.model_validate_json(json.dumps(item))
                for item in json.loads(record.items_json)
            )
            order = validate_dependency_order(items)
            stored_order = tuple(json.loads(record.topological_order_json))
            digest = canonical_bundle_digest(
                bundle_id=record.bundle_id,
                owner_hash=owner_digest(self._owner_id),
                session_hash=record.session_digest,
                created_at=datetime.fromisoformat(record.created_at),
                expires_at=datetime.fromisoformat(record.expires_at),
                items=items,
                topological_order=order,
            )
            if (
                record.state != "APPROVED"
                or order != stored_order
                or not secrets.compare_digest(digest, record.bundle_digest)
                or not secrets.compare_digest(snapshot["bundle_digest"], record.bundle_digest)
                or not secrets.compare_digest(snapshot["session_binding_digest"], record.session_digest)
            ):
                return False
            rows = {item["item_id"]: item for item in snapshot["items"]}
            if len(rows) != len(items):
                return False
            for item in items:
                row = rows.get(item.item_id)
                if row is None or (
                    row["plan_id"] != item.plan_id
                    or row["plan_digest"] != item.plan_digest
                    or row["action_digest"] != item.approval_digest
                    or row["depends_on"] != item.depends_on
                    or row["binding_json"] != item.binding_json
                ):
                    return False
            return True
        except BundleUnavailable:
            raise
        except (BundleError, TypeError, ValueError, KeyError):
            return False

    def _reconcile_child(self, snapshot: dict, item: dict) -> None:
        reservation_id = item["reservation_id"]
        if not reservation_id:
            self._bundle_store.record_child_state(
                bundle_id=snapshot["bundle_id"],
                owner_id=self._owner_id,
                item_id=item["item_id"],
                state="UNKNOWN",
                result_code="RESERVATION_ID_MISSING",
                now=self._clock(),
            )
            return
        try:
            job = self._approval_store.get_install_job(
                reservation_id=reservation_id,
                owner_id=self._owner_id,
            )
        except ApprovalReservationNotFound:
            state, result = "UNKNOWN", "INSTALL_JOB_MISSING"
        except ApprovalReservationUnavailable:
            # A temporary protected-store read failure is not a worker outcome.
            # Leave the child active so the next poll can reconcile it.
            raise
        except ApprovalReservationError:
            state, result = "UNKNOWN", "INSTALL_JOB_STATUS_UNAVAILABLE"
        else:
            state = {
                "QUEUED": "QUEUED",
                "CLAIMED": "CLAIMED",
                "STARTING": "RUNNING",
                "RUNNING": "RUNNING",
                "VERIFYING": "VERIFYING",
                "SUCCEEDED": "SUCCEEDED",
                "FAILED": "FAILED",
                "UNKNOWN": "UNKNOWN",
                "REBOOT_REQUIRED": "REBOOT_REQUIRED",
            }.get(job.state, "UNKNOWN")
            result = job.result_code
        self._bundle_store.record_child_state(
            bundle_id=snapshot["bundle_id"],
            owner_id=self._owner_id,
            item_id=item["item_id"],
            state=state,
            result_code=result,
            now=self._clock(),
        )

    def _dispatch_next(self, snapshot: dict, *, allow_dispatch: bool = True) -> bool:
        states = {item["item_id"]: item["state"] for item in snapshot["items"]}
        items = {item["item_id"]: item for item in snapshot["items"]}
        for item_id in snapshot["topological_order"]:
            item = items.get(item_id)
            if item is None:
                self._bundle_store.set_execution_state(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                    state="BLOCKED",
                )
                return False
            if item["state"] != "NOT_STARTED":
                continue
            dependency_states = [states.get(value, "UNKNOWN") for value in item["depends_on"]]
            if any(value in _DEPENDENCY_FAILURE_STATES for value in dependency_states):
                self._bundle_store.mark_child_blocked(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                    item_id=item_id,
                    now=self._clock(),
                )
                states[item_id] = "BLOCKED_DEPENDENCY"
                continue
            if any(value != "SUCCEEDED" for value in dependency_states):
                return False
            try:
                binding = InstallApprovalBinding.model_validate_json(item["binding_json"])
                if (
                    binding.plan_digest != item["plan_digest"]
                    or binding.approval_digest != item["action_digest"]
                ):
                    raise ValueError("bundle child digest mismatch")
            except (TypeError, ValueError):
                self._bundle_store.set_execution_state(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                    state="BLOCKED",
                )
                return False
            current_time = self._clock()
            try:
                binding.ensure_fresh(now=current_time)
            except ValueError:
                if current_time >= binding.evidence.expires_at:
                    self._bundle_store.record_child_state(
                        bundle_id=snapshot["bundle_id"],
                        owner_id=self._owner_id,
                        item_id=item_id,
                        state="FAILED",
                        result_code="CHILD_EVIDENCE_EXPIRED",
                        now=current_time,
                    )
                    states[item_id] = "FAILED"
                    continue
                self._bundle_store.set_execution_state(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                    state="BLOCKED",
                )
                return False
            if not allow_dispatch:
                return False
            try:
                self._approval_store.reserve_bundle_child(
                    bundle_id=snapshot["bundle_id"],
                    bundle_digest=snapshot["bundle_digest"],
                    session_binding_digest=snapshot["session_binding_digest"],
                    item_id=item_id,
                    owner_id=self._owner_id,
                    workflow_id="P6-612",
                    correlation_id=snapshot["bundle_id"],
                )
            except ApprovalReservationBusy:
                return False
            except ApprovalReservationExpired:
                # Evidence can expire between preflight and the atomic reservation.
                # Record a terminal child failure and keep unrelated branches eligible.
                self._bundle_store.record_child_state(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                    item_id=item_id,
                    state="FAILED",
                    result_code="CHILD_EVIDENCE_EXPIRED",
                    now=self._clock(),
                )
                states[item_id] = "FAILED"
                continue
            except ApprovalReservationError:
                # Re-read after an ambiguous result. A committed queue row is
                # observed and monitored; it is never inserted a second time.
                refreshed = self._bundle_store.get_execution_snapshot(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                )
                refreshed_item = next(
                    (value for value in refreshed["items"] if value["item_id"] == item_id),
                    None,
                )
                if refreshed_item and refreshed_item["state"] == "QUEUED" and refreshed_item["reservation_id"]:
                    return True
                self._bundle_store.set_execution_state(
                    bundle_id=snapshot["bundle_id"],
                    owner_id=self._owner_id,
                    state="BLOCKED",
                )
                return False
            return True

        terminal = list(states.values())
        if not terminal or any(state not in _TERMINAL_CHILD_STATES for state in terminal):
            return False
        if "UNKNOWN" in terminal:
            aggregate = "COMPLETED_WITH_UNKNOWN"
        elif "SUCCEEDED" not in terminal and "FAILED" in terminal:
            aggregate = "FAILED"
        elif "FAILED" in terminal or "BLOCKED_DEPENDENCY" in terminal:
            aggregate = "COMPLETED_WITH_FAILURES"
        else:
            aggregate = "SUCCEEDED"
        self._bundle_store.set_execution_state(
            bundle_id=snapshot["bundle_id"],
            owner_id=self._owner_id,
            state=aggregate,
        )
        return True

    def run_forever(self, stop_event: threading.Event, *, interval_seconds: float = 1.0) -> None:
        """Run bounded polling; errors fail closed and never trigger a second dispatch."""
        while not stop_event.is_set():
            try:
                self.run_once()
            except (BundleError, ApprovalReservationError, ValueError, TypeError):
                _LOGGER.warning("Bundle coordinator cycle failed closed; inspect redacted diagnostics.")
            stop_event.wait(interval_seconds)
