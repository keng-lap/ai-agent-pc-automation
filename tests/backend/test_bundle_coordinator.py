from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_backend.approval_reservation_store import (
    ApprovalReservationBusy,
    ApprovalReservationConflict,
    ApprovalReservationUnavailable,
    SQLiteApprovalReservationStore,
)
from agent_backend.bundle_coordinator import BundleCoordinator
from agent_backend.software_approval import (
    InstallApprovalBinding,
    VerifiedPackageEvidence,
    build_install_approval_binding,
)
from agent_backend.software_bundles import (
    BundleItemBinding,
    SQLiteBundleStore,
    canonical_bundle_digest,
    owner_digest,
    session_digest,
    validate_dependency_order,
)


class _Lease:
    def verify(self) -> None:
        return None


class _SecureStorage:
    @contextmanager
    def protect_database(self, _path: Path):
        yield _Lease()


def _binding(number: int, now: datetime):
    plan_id = f"{number:032x}"
    evidence = VerifiedPackageEvidence(
        evidence_id=f"{number + 100:032x}",
        package_id=f"Vendor.Package{number}",
        package_name=f"Package {number}",
        publisher="Vendor Ltd.",
        version="1.0.0",
        source="winget",
        installer_type="exe",
        installer_silent_switch="/S",
        installer_url=f"https://vendor.example/{number}.exe",
        official_release_url=f"https://vendor.example/releases/{number}",
        manifest_source_url=f"https://vendor.example/manifests/{number}",
        repository_commit="c" * 40,
        installer_sha256=f"{number:064x}",
        manifest_sha256="d" * 64,
        signer_subject="CN=Vendor, O=Vendor Ltd.",
        signer_certificate_sha256="e" * 64,
        architecture="x64",
        scope="user",
        verified_at=now,
        expires_at=now + timedelta(minutes=10),
    )
    plan_digest = f"{number + 200:064x}"
    binding = build_install_approval_binding(plan_digest=plan_digest, evidence=evidence)
    item = BundleItemBinding(
        item_id=plan_id,
        plan_id=plan_id,
        plan_digest=plan_digest,
        evidence_id=evidence.evidence_id,
        approval_digest=binding.approval_digest,
        binding_json=binding.model_dump_json(),
        package_source="winget",
        package_id=evidence.package_id,
        package_name=evidence.package_name,
        publisher=evidence.publisher,
        version=evidence.version,
        architecture="x64",
        scope="user",
        evidence_expires_at=evidence.expires_at,
    )
    return item


def _approved_bundle(path: Path, items: tuple[BundleItemBinding, ...]):
    secure_storage = _SecureStorage()
    bundle_store = SQLiteBundleStore(path, secure_storage=secure_storage)
    approval_store = SQLiteApprovalReservationStore(path, secure_storage=secure_storage)
    owner = "bundle-owner"
    session_hash = session_digest("bundle-session")
    now = datetime.now(UTC)
    bundle_id = "a" * 32
    challenge_id = "b" * 32
    order = validate_dependency_order(items)
    expires = now + timedelta(minutes=2)
    digest = canonical_bundle_digest(
        bundle_id=bundle_id,
        owner_hash=owner_digest(owner),
        session_hash=session_hash,
        created_at=now,
        expires_at=expires,
        items=items,
        topological_order=order,
    )
    bundle_store.create_pending(
        bundle_id=bundle_id,
        owner_id=owner,
        session_hash=session_hash,
        bundle_digest=digest,
        challenge_id=challenge_id,
        items=items,
        topological_order=order,
        created_at=now,
        expires_at=expires,
    )
    bundle_store.approve(
        bundle_id=bundle_id,
        owner_id=owner,
        session_hash=session_hash,
        bundle_digest=digest,
        challenge_id=challenge_id,
        now=now + timedelta(seconds=1),
    )
    return bundle_store, approval_store, owner, bundle_id, digest, session_hash


def test_bundle_child_reservation_is_atomic_and_dependency_gated(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    first = _binding(1, now)
    second = _binding(2, now).model_copy(update={"depends_on": (first.item_id,)})
    bundle_store, approval_store, owner, bundle_id, digest, session_hash = _approved_bundle(
        tmp_path / "bundle.sqlite3",
        (first, second),
    )
    with pytest.raises(ApprovalReservationConflict):
        approval_store.reserve_bundle_child(
            bundle_id=bundle_id,
            bundle_digest=digest,
            session_binding_digest=session_hash,
            item_id=second.item_id,
            owner_id=owner,
            now=now + timedelta(seconds=2),
        )

    first_receipt = approval_store.reserve_bundle_child(
        bundle_id=bundle_id,
        bundle_digest=digest,
        session_binding_digest=session_hash,
        item_id=first.item_id,
        owner_id=owner,
        now=now + timedelta(seconds=2),
    )
    assert first_receipt.state == "RESERVED"
    assert approval_store.get_install_job(
        reservation_id=first_receipt.reservation_id,
        owner_id=owner,
    ).state == "QUEUED"
    reservation_events = bundle_store.list_execution_events(
        bundle_id=bundle_id, owner_id=owner, after_sequence=0, limit=10
    )
    assert any(
        event["event_code"] == "CHILD_STATE_CHANGED"
        and event["previous_state"] == "NOT_STARTED"
        and event["state"] == "QUEUED"
        for event in reservation_events
    )
    assert any(
        event["event_code"] == "BUNDLE_STATE_CHANGED"
        and event["previous_state"] == "APPROVED"
        and event["state"] == "RUNNING"
        for event in reservation_events
    )
    with pytest.raises(ApprovalReservationConflict):
        approval_store.reserve_bundle_child(
            bundle_id=bundle_id,
            bundle_digest=digest,
            session_binding_digest=session_hash,
            item_id=first.item_id,
            owner_id=owner,
            now=now + timedelta(seconds=3),
        )

    assert approval_store.claim_next_install(
        worker_id="synthetic-bundle-disabled-test",
        now=now + timedelta(seconds=4),
        lease_seconds=60,
        allow_bundle_jobs=False,
    ) is None
    claimed = approval_store.claim_next_install(
        worker_id="synthetic-bundle-test",
        now=now + timedelta(seconds=4),
        lease_seconds=60,
    )
    assert claimed is not None
    running = approval_store.transition_install(
        claimed.reservation_id,
        worker_id="synthetic-bundle-test",
        lease_token=claimed.lease_token,
        expected_version=claimed.version,
        target="RUNNING",
        now=now + timedelta(seconds=5),
    )
    verifying = approval_store.transition_install(
        running.reservation_id,
        worker_id="synthetic-bundle-test",
        lease_token=running.lease_token,
        expected_version=running.version,
        target="VERIFYING",
        now=now + timedelta(seconds=6),
    )
    approval_store.transition_install(
        verifying.reservation_id,
        worker_id="synthetic-bundle-test",
        lease_token=verifying.lease_token,
        expected_version=verifying.version,
        target="SUCCEEDED",
        result_code="PACKAGE_ABSENCE_CONFIRMED",
        now=now + timedelta(seconds=7),
    )
    bundle_store.record_child_state(
        bundle_id=bundle_id,
        owner_id=owner,
        item_id=first.item_id,
        state="SUCCEEDED",
        result_code="PACKAGE_ABSENCE_CONFIRMED",
        now=now + timedelta(seconds=8),
    )
    second_receipt = approval_store.reserve_bundle_child(
        bundle_id=bundle_id,
        bundle_digest=digest,
        session_binding_digest=session_hash,
        item_id=second.item_id,
        owner_id=owner,
        now=now + timedelta(seconds=5),
    )
    assert second_receipt.state == "RESERVED"


@pytest.mark.parametrize(
    ("failure_state", "result_code"),
    [("FAILED", "PACKAGE_STILL_PRESENT"), ("UNKNOWN", "INSTALL_OUTCOME_UNKNOWN")],
)
def test_coordinator_blocks_failed_dependencies_but_continues_independent_items(
    tmp_path: Path, failure_state: str, result_code: str
) -> None:
    now = datetime.now(UTC)
    first = _binding(11, now)
    dependent = _binding(12, now).model_copy(update={"depends_on": (first.item_id,)})
    independent = _binding(13, now)
    downstream = _binding(14, now).model_copy(update={"depends_on": (independent.item_id,)})
    bundle_store, real_approval_store, owner, bundle_id, _digest, _session_hash = _approved_bundle(
        tmp_path / "coordinator.sqlite3",
        (first, dependent, independent, downstream),
    )
    bundle_store.record_child_state(
        bundle_id=bundle_id,
        owner_id=owner,
        item_id=first.item_id,
        state=failure_state,
        result_code=result_code,
        now=now + timedelta(seconds=2),
    )

    class FakeApprovalStore:
        def __init__(self):
            self.reservations = []

        def list_install_jobs(self, **kwargs):
            return real_approval_store.list_install_jobs(**kwargs)

        def get_install_job(self, **kwargs):
            current = real_approval_store.get_install_job(**kwargs)
            if current.state == "QUEUED":
                claimed = real_approval_store.claim_next_install(
                    worker_id="synthetic-coordinator-test",
                    now=now + timedelta(seconds=11),
                    lease_seconds=60,
                )
                running = real_approval_store.transition_install(
                    claimed.reservation_id,
                    worker_id="synthetic-coordinator-test",
                    lease_token=claimed.lease_token,
                    expected_version=claimed.version,
                    target="RUNNING",
                    now=now + timedelta(seconds=12),
                )
                verifying = real_approval_store.transition_install(
                    running.reservation_id,
                    worker_id="synthetic-coordinator-test",
                    lease_token=running.lease_token,
                    expected_version=running.version,
                    target="VERIFYING",
                    now=now + timedelta(seconds=13),
                )
                real_approval_store.transition_install(
                    verifying.reservation_id,
                    worker_id="synthetic-coordinator-test",
                    lease_token=verifying.lease_token,
                    expected_version=verifying.version,
                    target="SUCCEEDED",
                    result_code="PACKAGE_ABSENCE_CONFIRMED",
                    now=now + timedelta(seconds=14),
                )
            return real_approval_store.get_install_job(**kwargs)

        def reserve_bundle_child(self, **kwargs):
            receipt = real_approval_store.reserve_bundle_child(**kwargs)
            self.reservations.append(receipt)
            return receipt

    approval = FakeApprovalStore()
    coordinator = BundleCoordinator(
        bundle_store=bundle_store,
        approval_store=approval,
        owner_id=owner,
        clock=lambda: now + timedelta(seconds=10),
        execution_enabled=lambda: True,
    )
    assert coordinator.run_once() is True
    after_first = bundle_store.get_execution_snapshot(bundle_id=bundle_id, owner_id=owner)
    states = {item["item_id"]: item["state"] for item in after_first["items"]}
    assert states[first.item_id] == failure_state
    assert states[dependent.item_id] == "BLOCKED_DEPENDENCY"
    assert states[independent.item_id] == "QUEUED"
    assert states[downstream.item_id] == "NOT_STARTED"

    assert coordinator.run_once() is False
    assert coordinator.run_once() is True
    after_third = bundle_store.get_execution_snapshot(bundle_id=bundle_id, owner_id=owner)
    states = {item["item_id"]: item["state"] for item in after_third["items"]}
    assert states[first.item_id] == failure_state
    assert states[dependent.item_id] == "BLOCKED_DEPENDENCY"
    assert states[independent.item_id] == "SUCCEEDED"
    assert states[downstream.item_id] == "QUEUED"
    assert len(approval.reservations) == 2


def test_expired_child_evidence_fails_only_that_item_and_keeps_independent_items_eligible(
    tmp_path: Path,
) -> None:
    now = datetime.now(UTC)
    stale = _binding(21, now)
    stale_binding = build_install_approval_binding(
        plan_digest=stale.plan_digest,
        evidence=InstallApprovalBinding.model_validate_json(stale.binding_json).evidence.model_copy(
            update={"expires_at": now + timedelta(minutes=5)}
        ),
    )
    stale = stale.model_copy(update={
        "binding_json": stale_binding.model_dump_json(),
        "approval_digest": stale_binding.approval_digest,
        "evidence_expires_at": stale_binding.evidence.expires_at,
    })
    independent = _binding(22, now)
    bundle_store, approval_store, owner, bundle_id, _digest, _session_hash = _approved_bundle(
        tmp_path / "expired-evidence.sqlite3",
        (stale, independent),
    )
    snapshot = bundle_store.get_execution_snapshot(bundle_id=bundle_id, owner_id=owner)
    coordinator = BundleCoordinator(
        bundle_store=bundle_store,
        approval_store=approval_store,
        owner_id=owner,
        clock=lambda: now + timedelta(minutes=6),
    )

    assert coordinator._dispatch_next(snapshot) is True
    after = bundle_store.get_execution_snapshot(bundle_id=bundle_id, owner_id=owner)
    states = {item["item_id"]: item["state"] for item in after["items"]}
    assert states[stale.item_id] == "FAILED"
    assert states[independent.item_id] == "QUEUED"


def test_reboot_required_install_holds_global_bundle_dispatch_slot(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    first = _binding(31, now)
    second = _binding(32, now)
    _bundle_store, approval_store, owner, bundle_id, digest, session_hash = _approved_bundle(
        tmp_path / "reboot-lock.sqlite3",
        (first, second),
    )
    approval_store.reserve_bundle_child(
        bundle_id=bundle_id,
        bundle_digest=digest,
        session_binding_digest=session_hash,
        item_id=first.item_id,
        owner_id=owner,
        now=now + timedelta(seconds=2),
    )
    claimed = approval_store.claim_next_install(
        worker_id="synthetic-reboot-test",
        now=now + timedelta(seconds=3),
        lease_seconds=60,
    )
    assert claimed is not None
    running = approval_store.transition_install(
        claimed.reservation_id,
        worker_id="synthetic-reboot-test",
        lease_token=claimed.lease_token,
        expected_version=claimed.version,
        target="RUNNING",
        now=now + timedelta(seconds=4),
    )
    approval_store.transition_install(
        running.reservation_id,
        worker_id="synthetic-reboot-test",
        lease_token=running.lease_token,
        expected_version=running.version,
        target="REBOOT_REQUIRED",
        result_code="REBOOT_REQUIRED",
        now=now + timedelta(seconds=5),
    )

    # A reboot hold survives lease expiry and blocks any subsequent queue claim.
    assert approval_store.reconcile_expired_install_leases(
        now=now + timedelta(minutes=3)
    ) == 0
    held = approval_store.get_install_job(
        reservation_id=running.reservation_id,
        owner_id=owner,
    )
    assert held.state == "REBOOT_REQUIRED"
    assert approval_store.claim_next_install(
        worker_id="synthetic-after-reboot-test",
        now=now + timedelta(minutes=3),
    ) is None

    with pytest.raises(ApprovalReservationBusy):
        approval_store.reserve_bundle_child(
            bundle_id=bundle_id,
            bundle_digest=digest,
            session_binding_digest=session_hash,
            item_id=second.item_id,
            owner_id=owner,
            now=now + timedelta(seconds=6),
        )


def test_disabled_bundle_execution_reconciles_but_does_not_dispatch(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    first, second = _binding(41, now), _binding(42, now)
    bundle_store, approval_store, owner, bundle_id, _digest, _session_hash = _approved_bundle(
        tmp_path / "disabled-switch.sqlite3",
        (first, second),
    )
    coordinator = BundleCoordinator(
        bundle_store=bundle_store,
        approval_store=approval_store,
        owner_id=owner,
        execution_enabled=lambda: False,
    )

    assert coordinator.run_once() is False
    snapshot = bundle_store.get_execution_snapshot(bundle_id=bundle_id, owner_id=owner)
    assert {item["state"] for item in snapshot["items"]} == {"NOT_STARTED"}
    assert approval_store.list_install_jobs(owner_id=owner, limit=25) == []


def test_disabled_execution_still_finalizes_failed_dependency_bundle(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    first = _binding(51, now)
    second = _binding(52, now).model_copy(update={"depends_on": (first.item_id,)})
    bundle_store, approval_store, owner, bundle_id, _digest, _session_hash = _approved_bundle(
        tmp_path / "disabled-finalize.sqlite3",
        (first, second),
    )
    bundle_store.record_child_state(
        bundle_id=bundle_id,
        owner_id=owner,
        item_id=first.item_id,
        state="FAILED",
        result_code="INSTALL_FAILED",
        now=now + timedelta(seconds=2),
    )
    coordinator = BundleCoordinator(
        bundle_store=bundle_store,
        approval_store=approval_store,
        owner_id=owner,
        execution_enabled=lambda: False,
    )

    assert coordinator.run_once() is False
    snapshot = bundle_store.get_execution_snapshot(bundle_id=bundle_id, owner_id=owner)
    states = {item["item_id"]: item["state"] for item in snapshot["items"]}
    assert states[first.item_id] == "FAILED"
    assert states[second.item_id] == "BLOCKED_DEPENDENCY"
    assert snapshot["state"] == "FAILED"
    assert approval_store.list_install_jobs(owner_id=owner, limit=25) == []


def test_temporary_job_status_store_failure_does_not_terminalize_bundle_child() -> None:
    class _BundleStore:
        def __init__(self):
            self.recorded = []

        def record_child_state(self, **kwargs):
            self.recorded.append(kwargs)

    class _ApprovalStore:
        def get_install_job(self, **_kwargs):
            raise ApprovalReservationUnavailable("temporary protected storage read failure")

    bundle_store = _BundleStore()
    coordinator = BundleCoordinator(
        bundle_store=bundle_store,
        approval_store=_ApprovalStore(),
        owner_id="bundle-owner",
    )
    snapshot = {"bundle_id": "a" * 32}
    item = {"item_id": "b" * 32, "reservation_id": "reservation-1"}

    with pytest.raises(ApprovalReservationUnavailable):
        coordinator._reconcile_child(snapshot, item)

    assert bundle_store.recorded == []
