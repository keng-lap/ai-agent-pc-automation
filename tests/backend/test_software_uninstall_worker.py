from dataclasses import dataclass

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
        return True if len(checks) < 3 else False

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
        return None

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

