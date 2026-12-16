"""One-shot worker for exact, approved WinGet uninstall jobs."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable

from pydantic import ValidationError

from agent_backend.runtime_diagnostics import emit_event
from agent_backend.software_uninstall_approval import SoftwareUninstallApprovalBinding
from agent_backend.software_uninstall_approval_store import (
    SQLiteSoftwareUninstallApprovalStore,
    UninstallApprovalConflict,
    UninstallApprovalStoreError,
)
from agent_backend.winget_execution_port import (
    ApprovedWinGetExecutionPort,
    WindowsWinGetExecutionAdapter,
)
from agent_backend.winget_error_codes import describe_winget_exit_code
from agent_backend.winget_inventory import (
    InstalledPackage,
    WinGetInventoryError,
    read_installed_packages,
)
from agent_backend.winget_uninstall_execution import WinGetUninstallExecutionError


def verify_exact_package_presence(
    binding: SoftwareUninstallApprovalBinding,
    *,
    inventory_reader: Callable[[], tuple[InstalledPackage, ...]] = read_installed_packages,
) -> bool | None:
    """Return whether the approved ID+version remains in read-only inventory.

    True means the exact version is still present, False means it is absent,
    and None means the inventory cannot establish the result. Other versions
    of the same package ID do not make the approved version present.
    """
    try:
        packages = inventory_reader()
    except (WinGetInventoryError, OSError):
        return None

    same_id = [
        item for item in packages
        if item.package_id.casefold() == binding.package_id.casefold()
    ]
    if any(item.version == binding.version for item in same_id):
        return True
    if any(item.version is None for item in same_id):
        return None
    return False


class SoftwareUninstallWorker:
    """Claims each job once; ambiguous execution outcomes are never retried."""

    def __init__(
        self,
        store: SQLiteSoftwareUninstallApprovalStore,
        *,
        worker_id: str | None = None,
        executor: Callable | None = None,
        execution_port: ApprovedWinGetExecutionPort | None = None,
        inventory_reader=read_installed_packages,
        package_presence_verifier=None,
        stop_event: threading.Event | None = None,
        postcheck_attempts: int = 5,
        postcheck_interval_seconds: float = 2.0,
    ) -> None:
        self._store = store
        self._worker_id = worker_id or f"uninstall-{uuid.uuid4().hex}"
        if executor is not None and execution_port is not None:
            raise ValueError("provide either executor or execution_port, not both")
        if execution_port is not None and not isinstance(
            execution_port, ApprovedWinGetExecutionPort
        ):
            raise TypeError("execution_port does not satisfy the approved WinGet contract")
        provider = (\n            execution_port\n            if execution_port is not None\n            else WindowsWinGetExecutionAdapter()\n        )
        self._executor = executor if executor is not None else provider.uninstall
        self._inventory_reader = inventory_reader
        self._package_presence_verifier = package_presence_verifier or (
            lambda binding: verify_exact_package_presence(
                binding, inventory_reader=self._inventory_reader
            )
        )
        self._stop = stop_event or threading.Event()
        if type(postcheck_attempts) is not int or not 1 <= postcheck_attempts <= 10:
            raise ValueError("postcheck_attempts must be between 1 and 10")
        if (
            isinstance(postcheck_interval_seconds, bool)
            or not isinstance(postcheck_interval_seconds, (int, float))
            or not 0 <= postcheck_interval_seconds <= 30
        ):
            raise ValueError("postcheck_interval_seconds must be between 0 and 30")
        self._postcheck_attempts = postcheck_attempts
        self._postcheck_interval_seconds = float(postcheck_interval_seconds)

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
        except (OSError, WinGetUninstallExecutionError) as exc:
            emit_event(
                event_code="UNINSTALL_EXECUTION_COMPLETED",
                component="uninstall_worker",
                stage="execution",
                correlation=reservation_id,
                severity="ERROR",
                fields={
                    "package_id": binding.package_id,
                    "execution_outcome": "LAUNCH_OR_CONTAINMENT_ERROR",
                    "error_type": type(exc).__name__,
                },
            )
            return self._transition(reservation_id, "UNKNOWN", "EXECUTION_OUTCOME_AMBIGUOUS")

        if result.timed_out:
            execution_outcome = "TIMED_OUT"
        elif result.cancelled:
            execution_outcome = "CANCELLED"
        elif result.exit_code is None:
            execution_outcome = "EXIT_CODE_UNAVAILABLE"
        elif result.exit_code == 0:
            execution_outcome = "EXITED_ZERO"
        else:
            execution_outcome = "EXITED_NONZERO"
        execution_fields = {
            "package_id": binding.package_id,
            "execution_outcome": execution_outcome,
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "cancelled": result.cancelled,
        }
        winget_error = describe_winget_exit_code(result.exit_code)
        if winget_error is not None:
            execution_fields.update(winget_error)
        emit_event(
            event_code="UNINSTALL_EXECUTION_COMPLETED",
            component="uninstall_worker",
            stage="execution",
            correlation=reservation_id,
            severity="WARNING" if execution_outcome != "EXITED_ZERO" else "INFO",
            fields=execution_fields,
        )

        if heartbeat_failed.is_set():
            return {"reservation_id": reservation_id, "state": "UNKNOWN"}
        if result.timed_out or result.cancelled or result.exit_code is None:
            return self._transition(reservation_id, "UNKNOWN", "EXECUTION_INTERRUPTED")
        self._store.transition_job(
            reservation_id, worker_id=self._worker_id, target="VERIFYING"
        )
        present = None
        verification_attempts = 0
        for attempt in range(self._postcheck_attempts):
            if heartbeat_failed.is_set() or self._stop.is_set():
                return self._transition(reservation_id, "UNKNOWN", "POSTCHECK_INTERRUPTED")
            verification_attempts = attempt + 1
            present = self._package_presence_verifier(binding)
            if present is False:
                break
            if attempt + 1 < self._postcheck_attempts and self._postcheck_interval_seconds:
                time.sleep(self._postcheck_interval_seconds)
        verification_result = (
            "PRESENT" if present is True else "ABSENT" if present is False else "UNKNOWN"
        )
        emit_event(
            event_code="UNINSTALL_POSTCHECK_COMPLETED",
            component="uninstall_worker",
            stage="verification",
            correlation=reservation_id,
            severity="WARNING" if present is not False else "INFO",
            fields={
                "package_id": binding.package_id,
                "verification_attempts": verification_attempts,
                "verification_result": verification_result,
            },
        )
        if heartbeat_failed.is_set() or self._stop.is_set():
            return self._transition(reservation_id, "UNKNOWN", "POSTCHECK_INTERRUPTED")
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
