from dataclasses import dataclass

import pytest

from agent_backend.software_uninstall_approval import (
    SoftwareUninstallApprovalBinding,
    digest_software_uninstall_approval,
)
from agent_backend.software_uninstall_worker import (
    SoftwareUninstallWorker,
    verify_exact_package_presence,
)
from agent_backend.winget_inventory import InstalledPackage


@dataclass(frozen=True)
class FakeExecutionResult:
    exit_code: int | None
    timed_out: bool = False
    cancelled: bool = False


class FakeStore:
    def __init__(self, binding):
        self.job = {
            "reservation_id": "a" * 32,
            "binding_json": binding.model_dump_json(),
            "action_digest": binding.approval_digest,
        }
        self.state = "QUEUED"
        self.transitions = []

    def claim_next_job(self, *, worker_id, lease_seconds):
        if self.state != "QUEUED":
            return None
        self.state = "CLAIMED"
        self.worker_id = worker_id
        return self.job

    def transition_job(self, reservation_id, *, worker_id, target, result_code=None):
        assert reservation_id == self.job["reservation_id"]
        assert worker_id == self.worker_id
        self.state = target
        self.transitions.append((target, result_code))
        return {"reservation_id": reservation_id, "state": target, "result_code": result_code}


def make_binding():
    values = {
        "plan_digest": "b" * 64,
        "candidate_id": "c" * 32,
        "package_id": "Example.Editor",
        "version": "2.4.1",
        "source": "winget",
        "scope": None,
    }
    return SoftwareUninstallApprovalBinding(
        **values,
        approval_digest=digest_software_uninstall_approval(**values),
    )


def inventory_candidate(binding):
    return InstalledPackage(
        candidate_id=binding.candidate_id,
        package_id=binding.package_id,
        version=binding.version,
        source=binding.source,
        display_name=binding.package_id,
        scope=binding.scope,
    )


def test_worker_executes_only_exact_current_candidate_and_verifies_absence():
    binding = make_binding()
    store = FakeStore(binding)
    executed = []
    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: (
            executed.append(approved) or FakeExecutionResult(exit_code=0)
        ),
        package_presence_verifier=lambda approved: False,
    )

    result = worker.run_once()

    assert result["state"] == "SUCCEEDED"
    assert executed == [binding]
    assert [state for state, _ in store.transitions] == [
        "RUNNING", "VERIFYING", "SUCCEEDED"
    ]


def test_worker_never_executes_when_inventory_binding_changed():
    binding = make_binding()
    store = FakeStore(binding)
    executed = []
    changed = InstalledPackage(
        candidate_id=binding.candidate_id,
        package_id=binding.package_id,
        version="2.4.0",
        source=binding.source,
        display_name=binding.package_id,
        scope=binding.scope,
    )
    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (changed,),
        executor=lambda approved, **kwargs: executed.append(approved),
    )

    result = worker.run_once()

    assert result["state"] == "FAILED"
    assert result["result_code"] == "PRECHECK_PACKAGE_MISMATCH"
    assert executed == []


def test_worker_marks_ambiguous_postcheck_unknown_without_retry():
    binding = make_binding()
    store = FakeStore(binding)
    executions = []
    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: (
            executions.append(approved) or FakeExecutionResult(exit_code=0)
        ),
        package_presence_verifier=lambda approved: None,
        postcheck_interval_seconds=0,
    )

    result = worker.run_once()

    assert result["state"] == "UNKNOWN"
    assert result["result_code"] == "POSTCHECK_RESULT_AMBIGUOUS"
    assert len(executions) == 1
    assert worker.run_once() is None


def test_worker_does_not_claim_success_when_package_still_present():
    binding = make_binding()
    store = FakeStore(binding)
    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: FakeExecutionResult(exit_code=0),
        package_presence_verifier=lambda approved: True,
        postcheck_interval_seconds=0,
    )

    result = worker.run_once()

    assert result["state"] == "FAILED"
    assert result["result_code"] == "PACKAGE_STILL_PRESENT"



def test_postcheck_checks_the_approved_version_not_only_package_id():
    binding = make_binding()
    other_version = InstalledPackage(
        candidate_id="d" * 32,
        package_id=binding.package_id,
        version="2.5.0",
        source=binding.source,
        display_name=binding.package_id,
        scope=binding.scope,
    )

    assert verify_exact_package_presence(
        binding, inventory_reader=lambda: (other_version,)
    ) is False


def test_postcheck_reports_present_when_exact_version_remains():
    binding = make_binding()
    exact_version = inventory_candidate(binding)

    assert verify_exact_package_presence(
        binding, inventory_reader=lambda: (exact_version,)
    ) is True


def test_postcheck_is_ambiguous_when_remaining_package_version_is_unknown():
    binding = make_binding()
    unknown_version = InstalledPackage(
        candidate_id="e" * 32,
        package_id=binding.package_id,
        version=None,
        source=binding.source,
        display_name=binding.package_id,
        scope=binding.scope,
    )

    assert verify_exact_package_presence(
        binding, inventory_reader=lambda: (unknown_version,)
    ) is None


def test_worker_rechecks_read_only_inventory_until_exact_package_is_absent():
    binding = make_binding()
    store = FakeStore(binding)
    checks = []
    executions = []

    def verify(approved):
        assert approved == binding
        checks.append(len(checks) + 1)
        return len(checks) < 3

    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: (
            executions.append(approved) or FakeExecutionResult(exit_code=0)
        ),
        package_presence_verifier=verify,
        postcheck_attempts=5,
        postcheck_interval_seconds=0,
    )

    result = worker.run_once()

    assert result["state"] == "SUCCEEDED"
    assert len(checks) == 3
    assert executions == [binding]
    assert [state for state, _ in store.transitions] == [
        "RUNNING", "VERIFYING", "SUCCEEDED"
    ]


def test_worker_fails_after_bounded_read_only_checks_when_package_remains():
    binding = make_binding()
    store = FakeStore(binding)
    checks = []
    executions = []

    def verify(approved):
        assert approved == binding
        checks.append(approved)
        return True

    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: (
            executions.append(approved) or FakeExecutionResult(exit_code=0)
        ),
        package_presence_verifier=verify,
        postcheck_attempts=4,
        postcheck_interval_seconds=0,
    )

    result = worker.run_once()

    assert result["state"] == "FAILED"
    assert result["result_code"] == "PACKAGE_STILL_PRESENT"
    assert len(checks) == 4
    assert executions == [binding]
    assert worker.run_once() is None


def test_worker_stays_unknown_when_all_bounded_postchecks_are_ambiguous():
    binding = make_binding()
    store = FakeStore(binding)
    checks = []
    executions = []

    def verify(approved):
        checks.append(approved)

    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: (
            executions.append(approved) or FakeExecutionResult(exit_code=0)
        ),
        package_presence_verifier=verify,
        postcheck_attempts=3,
        postcheck_interval_seconds=0,
    )

    result = worker.run_once()

    assert result["state"] == "UNKNOWN"
    assert result["result_code"] == "POSTCHECK_RESULT_AMBIGUOUS"
    assert len(checks) == 3
    assert executions == [binding]


def test_worker_rejects_unbounded_postcheck_configuration():
    binding = make_binding()
    store = FakeStore(binding)

    try:
        SoftwareUninstallWorker(store, postcheck_attempts=11)
    except ValueError as exc:
        assert str(exc) == "postcheck_attempts must be between 1 and 10"
    else:
        raise AssertionError("unbounded postcheck attempts must be rejected")

def test_worker_records_nonzero_exit_code_and_bounded_postcheck_evidence(monkeypatch):
    from agent_backend import software_uninstall_worker as worker_module

    binding = make_binding()
    store = FakeStore(binding)
    events = []
    executions = []

    monkeypatch.setattr(
        worker_module,
        "emit_event",
        lambda **event: events.append(event),
    )
    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: (
            executions.append(approved) or FakeExecutionResult(exit_code=1603)
        ),
        package_presence_verifier=lambda approved: True,
        postcheck_attempts=3,
        postcheck_interval_seconds=0,
    )

    result = worker.run_once()

    assert result["state"] == "FAILED"
    assert result["result_code"] == "PACKAGE_STILL_PRESENT"
    assert executions == [binding]
    execution_event = next(
        event for event in events
        if event["event_code"] == "UNINSTALL_EXECUTION_COMPLETED"
    )
    assert execution_event["fields"] == {
        "package_id": binding.package_id,
        "execution_outcome": "EXITED_NONZERO",
        "exit_code": 1603,
        "timed_out": False,
        "cancelled": False,
    }
    postcheck_event = next(
        event for event in events
        if event["event_code"] == "UNINSTALL_POSTCHECK_COMPLETED"
    )
    assert postcheck_event["fields"] == {
        "package_id": binding.package_id,
        "verification_attempts": 3,
        "verification_result": "PRESENT",
    }


def test_worker_records_execution_exception_type_without_exception_text(monkeypatch):
    from agent_backend import software_uninstall_worker as worker_module
    from agent_backend.winget_uninstall_execution import WinGetUninstallExecutionError

    binding = make_binding()
    store = FakeStore(binding)
    events = []
    verification_calls = []

    monkeypatch.setattr(
        worker_module,
        "emit_event",
        lambda **event: events.append(event),
    )

    def fail_execution(approved, **kwargs):
        raise WinGetUninstallExecutionError("sensitive command output must not be logged")

    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=fail_execution,
        package_presence_verifier=lambda approved: verification_calls.append(approved),
    )

    result = worker.run_once()

    assert result["state"] == "UNKNOWN"
    assert result["result_code"] == "EXECUTION_OUTCOME_AMBIGUOUS"
    assert verification_calls == []
    execution_event = next(
        event for event in events
        if event["event_code"] == "UNINSTALL_EXECUTION_COMPLETED"
    )
    assert execution_event["fields"] == {
        "package_id": binding.package_id,
        "execution_outcome": "LAUNCH_OR_CONTAINMENT_ERROR",
        "error_type": "WinGetUninstallExecutionError",
    }
    assert "sensitive command output" not in str(events)




def test_worker_maps_known_winget_uninstall_hresult_without_capturing_process_output(monkeypatch):
    from agent_backend import software_uninstall_worker as worker_module

    binding = make_binding()
    store = FakeStore(binding)
    events = []
    monkeypatch.setattr(
        worker_module, "emit_event", lambda **event: events.append(event)
    )
    worker = SoftwareUninstallWorker(
        store,
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: FakeExecutionResult(exit_code=0x8A150030),
        package_presence_verifier=lambda approved: True,
        postcheck_attempts=2,
        postcheck_interval_seconds=0,
    )
    result = worker.run_once()
    assert result["state"] == "FAILED"
    event = next(e for e in events if e["event_code"] == "UNINSTALL_EXECUTION_COMPLETED")
    assert event["fields"] == {
        "package_id": binding.package_id,
        "execution_outcome": "EXITED_NONZERO",
        "exit_code": 0x8A150030,
        "timed_out": False,
        "cancelled": False,
        "winget_error_hresult": "0x8A150030",
        "winget_error_name": "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED",
        "winget_error_description": "WinGet failed while running the package uninstall command.",
    }


def test_worker_does_not_guess_unknown_winget_exit_code(monkeypatch):
    from agent_backend import software_uninstall_worker as worker_module

    binding = make_binding()
    events = []
    monkeypatch.setattr(
        worker_module, "emit_event", lambda **event: events.append(event)
    )
    worker = SoftwareUninstallWorker(
        FakeStore(binding),
        worker_id="test-uninstall-worker",
        inventory_reader=lambda: (inventory_candidate(binding),),
        executor=lambda approved, **kwargs: FakeExecutionResult(exit_code=1603),
        package_presence_verifier=lambda approved: True,
        postcheck_attempts=1,
        postcheck_interval_seconds=0,
    )
    worker.run_once()
    event = next(e for e in events if e["event_code"] == "UNINSTALL_EXECUTION_COMPLETED")
    assert event["fields"]["exit_code"] == 1603
    assert "winget_error_name" not in event["fields"]



def test_uninstall_worker_uses_approved_winget_adapter_by_default():
    from agent_backend.winget_execution_port import WindowsWinGetExecutionAdapter

    worker = SoftwareUninstallWorker(FakeStore(make_binding()))

    assert isinstance(worker._executor.__self__, WindowsWinGetExecutionAdapter)


def test_uninstall_worker_rejects_ambiguous_executor_configuration():
    with pytest.raises(ValueError, match="either executor or execution_port"):
        SoftwareUninstallWorker(
            FakeStore(make_binding()),
            executor=lambda *_args, **_kwargs: None,
            execution_port=object(),
        )
