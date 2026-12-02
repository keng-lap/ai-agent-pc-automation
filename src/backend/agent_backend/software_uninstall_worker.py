"""One-shot worker for exact, approved WinGet uninstall jobs."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import uuid

from pydantic import ValidationError

from agent_backend.runtime_diagnostics import emit_event
from agent_backend.software_uninstall_approval import SoftwareUninstallApprovalBinding
from agent_backend.software_uninstall_approval_store import (
    SQLiteSoftwareUninstallApprovalStore,
    UninstallApprovalConflict,
    UninstallApprovalStoreError,
)
from agent_backend.winget_execution import _winget_alias_path
from agent_backend.winget_inventory import WinGetInventoryError, read_installed_packages
from agent_backend.winget_uninstall_execution import (
    WinGetUninstallExecutionError,
    execute_approved_winget_uninstall,
)


def verify_exact_package_presence(binding: SoftwareUninstallApprovalBinding, *, timeout_seconds: int = 30) -> bool | None:
    """True=still present, False=WinGet's explicit no-match result, None=ambiguous."""
    try:
        executable = _winget_alias_path()
        arguments = [
            str(executable), "list", "--id", binding.package_id, "--exact",
            "--source", binding.source, "--disable-interactivity",
            "--accept-source-agreements",
        ]
        if binding.scope is not None:
            arguments.extend(["--scope", binding.scope])
        result = subprocess.run(
            arguments, shell=False, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout_seconds, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode in {0x8A150014, -1978335212}:
        return False
    if result.returncode != 0:
        return None
    exact_id = re.compile(rf"(?<!\S){re.escape(binding.package_id)}(?!\S)", re.IGNORECASE)
    return True if any(exact_id.search(line) for line in (result.stdout or "").splitlines()) else None


class SoftwareUninstallWorker:
    """Claims each job once; ambiguous execution outcomes are never retried."""

    def __init__(
        self,
        store: SQLiteSoftwareUninstallApprovalStore,
        *,
        worker_id: str | None = None,
        executor=execute_approved_winget_uninstall,
        inventory_reader=read_installed_packages,
        package_presence_verifier=None,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._store = store
        self._worker_id = worker_id or f"uninstall-{uuid.uuid4().hex}"
        self._executor = executor
        self._inventory_reader = inventory_reader
        self._package_presence_verifier = package_presence_verifier or verify_exact_package_presence
        self._stop = stop_event or threading.Event()

    def run_once(self) -> dict | None:
        job = self._store.claim_next_job(worker_id=self._worker_id, lease_seconds=120)
        if job is None:
            return None
        reservation_id = job["reservation_id"]
        heartbeat_stop = threading.Event()
        heartbeat_failed = threading.Event()

        def renew_lease() -> None:
            while not heartbeat_stop.wait(30):
                try:
                    self._store.heartbeat_job(
                        reservation_id, worker_id=self._worker_id, lease_seconds=120
                    )
                except (UninstallApprovalConflict, UninstallApprovalStoreError):
                    heartbeat_failed.set()
                    self._stop.set()
                    return

        heartbeat = threading.Thread(
            target=renew_lease, name="uninstall-lease-heartbeat", daemon=True,
        )
        heartbeat.start()
        try:
            return self._process_claimed_job(job, heartbeat_failed)
        finally:
            heartbeat_stop.set()
            heartbeat.join(timeout=2)

    def _process_claimed_job(self, job: dict, heartbeat_failed: threading.Event) -> dict:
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

        if heartbeat_failed.is_set() or self._stop.is_set():
            return {"reservation_id": reservation_id, "state": "UNKNOWN"}
        self._store.transition_job(
            reservation_id, worker_id=self._worker_id, target="RUNNING"
        )
        emit_event(
            event_code="UNINSTALL_JOB_STARTED",
            component="uninstall_worker",
            stage="execution",
            correlation=reservation_id,
            fields={"reservation_id": reservation_id, "package_id": binding.package_id},
        )
        try:
            result = self._executor(
                binding, timeout_seconds=600, cancel_event=self._stop
            )
        except (OSError, WinGetUninstallExecutionError):
            return self._transition(reservation_id, "UNKNOWN", "EXECUTION_OUTCOME_AMBIGUOUS")
        if heartbeat_failed.is_set():
            return {"reservation_id": reservation_id, "state": "UNKNOWN"}
        if result.timed_out or result.cancelled or result.exit_code is None:
            return self._transition(reservation_id, "UNKNOWN", "EXECUTION_INTERRUPTED")
        self._store.transition_job(
            reservation_id, worker_id=self._worker_id, target="VERIFYING"
        )
        present = self._package_presence_verifier(binding)
        if heartbeat_failed.is_set():
            return {"reservation_id": reservation_id, "state": "UNKNOWN"}
        if present is False and result.exit_code == 0:
            return self._transition(reservation_id, "SUCCEEDED", "PACKAGE_ABSENCE_CONFIRMED")
        if present is True:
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
            correlation=reservation_id,
            severity="WARNING" if state in {"FAILED", "UNKNOWN"} else "INFO",
            fields={"reservation_id": reservation_id, "state": state, "result_code": result_code},
        )
        return job
