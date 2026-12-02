"""One-shot worker for exact, approved WinGet uninstall jobs."""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path

from pydantic import ValidationError

from agent_backend.runtime_diagnostics import emit_event
from agent_backend.software_uninstall_approval import SoftwareUninstallApprovalBinding
from agent_backend.software_uninstall_approval_store import (
    SQLiteSoftwareUninstallApprovalStore,
    UninstallApprovalConflict,
    UninstallApprovalStoreError,
)
from agent_backend.winget_inventory import WinGetInventoryError, read_installed_packages
from agent_backend.winget_uninstall_execution import (
    WinGetUninstallExecutionError,
    execute_approved_winget_uninstall,
)


class SoftwareUninstallWorker:
    """Claims each job once; ambiguous execution outcomes are never retried."""

    def __init__(
        self,
        store: SQLiteSoftwareUninstallApprovalStore,
        *,
        worker_id: str | None = None,
        executor=execute_approved_winget_uninstall,
        inventory_reader=read_installed_packages,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._store = store
        self._worker_id = worker_id or f"uninstall-{uuid.uuid4().hex}"
        self._executor = executor
        self._inventory_reader = inventory_reader
        self._stop = stop_event or threading.Event()

    def run_once(self) -> dict | None:
        try:
            job = self._store.claim_next_job(worker_id=self._worker_id, lease_seconds=900)
        except UninstallApprovalStoreError:
            raise
        if job is None:
            return None
        reservation_id = job["reservation_id"]
        try:
            binding_data = json.loads(job["binding_json"])
            binding = SoftwareUninstallApprovalBinding.model_validate(binding_data)
            if binding.approval_digest != job["action_digest"]:
                return self._transition(reservation_id, "FAILED", "APPROVAL_BINDING_MISMATCH")
            if not binding.version or not binding.source:
                return self._transition(reservation_id, "FAILED", "EXACT_VERSION_SOURCE_REQUIRED")
            packages = self._inventory_reader()
            matches = [
                item for item in packages
                if item.candidate_id == binding.candidate_id
                and item.package_id == binding.package_id
                and item.version == binding.version
                and item.source == binding.source
                and item.scope == binding.scope
            ]
            if len(matches) != 1:
                return self._transition(reservation_id, "FAILED", "PRECHECK_PACKAGE_MISMATCH")
        except (ValueError, TypeError, ValidationError):
            return self._transition(reservation_id, "FAILED", "INVALID_APPROVED_PAYLOAD")
        except WinGetInventoryError:
            return self._transition(reservation_id, "UNKNOWN", "PRECHECK_INVENTORY_UNAVAILABLE")

        self._store.transition_job(
            reservation_id, worker_id=self._worker_id, target="RUNNING"
        )
        emit_event(
            event_code="UNINSTALL_JOB_STARTED",
            component="uninstall_worker",
            stage="execution",
            fields={"reservation_id": reservation_id, "package_id": binding.package_id},
        )
        try:
            result = self._executor(
                binding, timeout_seconds=600, cancel_event=self._stop
            )
        except (OSError, WinGetUninstallExecutionError):
            return self._transition(reservation_id, "UNKNOWN", "EXECUTION_OUTCOME_AMBIGUOUS")
        if result.timed_out or result.cancelled or result.exit_code is None:
            return self._transition(reservation_id, "UNKNOWN", "EXECUTION_INTERRUPTED")
        self._store.transition_job(
            reservation_id, worker_id=self._worker_id, target="VERIFYING"
        )
        try:
            remaining = self._inventory_reader()
        except WinGetInventoryError:
            return self._transition(reservation_id, "UNKNOWN", "POSTCHECK_INVENTORY_UNAVAILABLE")
        still_present = [
            item for item in remaining
            if item.package_id.casefold() == binding.package_id.casefold()
            and item.version == binding.version
            and item.source == binding.source
        ]
        if not still_present and result.exit_code == 0:
            return self._transition(reservation_id, "SUCCEEDED", "PACKAGE_ABSENCE_CONFIRMED")
        if still_present:
            return self._transition(reservation_id, "FAILED", "PACKAGE_STILL_PRESENT")
        return self._transition(reservation_id, "UNKNOWN", "POSTCHECK_RESULT_AMBIGUOUS")

    def _transition(self, reservation_id: str, state: str, result_code: str) -> dict:
        try:
            job = self._store.transition_job(
                reservation_id, worker_id=self._worker_id,
                target=state, result_code=result_code,
            )
        except (UninstallApprovalConflict, UninstallApprovalStoreError):
            return {"reservation_id": reservation_id, "state": "UNKNOWN"}
        emit_event(
            event_code="UNINSTALL_JOB_STATE_CHANGED",
            component="uninstall_worker",
            stage="job_lifecycle",
            severity="WARNING" if state in {"FAILED", "UNKNOWN"} else "INFO",
            fields={"reservation_id": reservation_id, "state": state, "result_code": result_code},
        )
        return job
