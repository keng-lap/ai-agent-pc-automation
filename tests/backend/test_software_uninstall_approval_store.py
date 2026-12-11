import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from agent_backend.software_uninstall_approval_store import (
    SQLiteSoftwareUninstallApprovalStore,
    UninstallApprovalConflict,
    UninstallApprovalExpired,
    _sqlite_error_context,
)


class FakeSecureStorage:
    @contextmanager
    def protect_database(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)

        class Lease:
            def verify(self):
                if not path.is_file():
                    raise AssertionError("approval database was not created")

        yield Lease()


def make_store(tmp_path, *, clock):
    return SQLiteSoftwareUninstallApprovalStore(
        tmp_path / "private" / "uninstall.sqlite3",
        clock=clock,
        secure_storage=FakeSecureStorage(),
    )


def create_approval(store, *, now, approval_id="a" * 32):
    store.create_approval(
        approval_id=approval_id,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        expires_at=now + timedelta(seconds=120),
    )


def consume(store, *, approval_id="a" * 32, action_digest="d" * 64):
    store.consume_approval(
        approval_id=approval_id,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest=action_digest,
    )


def test_uninstall_approval_is_durable_and_consumed_once(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)

    consume(store)

    with pytest.raises(UninstallApprovalConflict):
        consume(store)


def test_uninstall_approval_rejects_changed_action_binding(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)

    with pytest.raises(UninstallApprovalConflict):
        consume(store, action_digest="e" * 64)


def test_uninstall_approval_expires_and_cannot_be_consumed(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    clock = [now]
    store = make_store(tmp_path, clock=lambda: clock[0])
    create_approval(store, now=now)
    clock[0] += timedelta(seconds=120)

    with pytest.raises(UninstallApprovalExpired):
        consume(store)


def test_uninstall_approval_rejects_duplicate_plan(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now, approval_id="a" * 32)

    with pytest.raises(UninstallApprovalConflict):
        create_approval(store, now=now, approval_id="e" * 32)


def test_uninstall_approval_payload_cannot_be_updated_or_deleted(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)

    with sqlite3.connect(store.path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE software_uninstall_approvals SET action_digest = ? WHERE approval_id = ?",
                ("e" * 64, "a" * 32),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "DELETE FROM software_uninstall_approvals WHERE approval_id = ?",
                ("a" * 32,),
            )


def test_approval_consumption_and_job_enqueue_are_atomic_and_single_use(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)

    reservation_id = store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall","package_id":"Example.Editor"}',
    )

    assert len(reservation_id) == 32
    job = store.get_job_for_plan(plan_id="b" * 32, owner_id="owner-1")
    assert job["reservation_id"] == reservation_id
    assert job["state"] == "QUEUED"
    assert job["attempts"] == 0
    assert job["binding_json"] == '{"action":"software.uninstall","package_id":"Example.Editor"}'
    history = store.list_jobs(owner_id="owner-1", limit=10)
    assert len(history) == 1
    assert history[0]["binding_json"] == job["binding_json"]
    with pytest.raises(UninstallApprovalConflict):
        store.consume_and_enqueue(
            approval_id="a" * 32,
            owner_id="owner-1",
            session_id="session-1",
            plan_id="b" * 32,
            plan_digest="c" * 64,
            action_digest="d" * 64,
            binding_json='{"action":"software.uninstall"}',
        )


def test_uninstall_job_payload_is_immutable_and_append_only(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)
    store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall"}',
    )

    with sqlite3.connect(store.path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE software_uninstall_jobs SET binding_json = ? WHERE plan_id = ?",
                ('{"action":"software.install"}', "b" * 32),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "DELETE FROM software_uninstall_jobs WHERE plan_id = ?",
                ("b" * 32,),
            )


def test_uninstall_job_is_claimed_once_and_transitions_to_terminal_state(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)
    store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall","package_id":"Example.Editor"}',
    )

    claimed = store.claim_next_job(worker_id="uninstall-worker-1", lease_seconds=60)

    assert claimed["state"] == "CLAIMED"
    assert claimed["attempts"] == 1
    assert claimed["worker_id"] == "uninstall-worker-1"
    assert store.claim_next_job(worker_id="uninstall-worker-2") is None

    running = store.transition_job(
        claimed["reservation_id"], worker_id="uninstall-worker-1", target="RUNNING"
    )
    assert running["state"] == "RUNNING"
    completed = store.transition_job(
        claimed["reservation_id"],
        worker_id="uninstall-worker-1",
        target="FAILED",
        result_code="PRECHECK_MISMATCH",
    )
    assert completed["state"] == "FAILED"
    assert completed["worker_id"] is None


def test_uninstall_job_rejects_stale_worker_and_marks_expired_lease_unknown(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    clock = [now]
    store = make_store(tmp_path, clock=lambda: clock[0])
    create_approval(store, now=now)
    store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall","package_id":"Example.Editor"}',
    )
    claimed = store.claim_next_job(worker_id="uninstall-worker-1", lease_seconds=30)

    with pytest.raises(UninstallApprovalConflict):
        store.transition_job(
            claimed["reservation_id"], worker_id="uninstall-worker-2", target="RUNNING"
        )

    clock[0] += timedelta(seconds=31)
    assert store.claim_next_job(worker_id="uninstall-worker-2") is None
    job = store.get_job_for_plan(plan_id="b" * 32, owner_id="owner-1")
    assert job["state"] == "UNKNOWN"
    assert job["result_code"] == "WORKER_LEASE_EXPIRED"


def test_uninstall_job_heartbeat_renews_only_a_live_matching_lease(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    clock = [now]
    store = make_store(tmp_path, clock=lambda: clock[0])
    create_approval(store, now=now)
    store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall"}',
    )
    claimed = store.claim_next_job(worker_id="worker-1", lease_seconds=30)
    clock[0] += timedelta(seconds=10)

    renewed = store.heartbeat_job(
        claimed["reservation_id"], worker_id="worker-1", lease_seconds=60
    )

    assert renewed["version"] == claimed["version"] + 1
    assert renewed["lease_expires_at"] > claimed["lease_expires_at"]
    with pytest.raises(UninstallApprovalConflict):
        store.heartbeat_job(claimed["reservation_id"], worker_id="worker-2")

    clock[0] += timedelta(seconds=61)
    with pytest.raises(UninstallApprovalConflict):
        store.heartbeat_job(claimed["reservation_id"], worker_id="worker-1")


def test_uninstall_job_history_is_bounded_and_owner_scoped(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)
    store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall"}',
    )

    assert len(store.list_jobs(owner_id="owner-1", limit=1)) == 1
    assert store.list_jobs(owner_id="owner-2") == []
    with pytest.raises(ValueError):
        store.list_jobs(owner_id="owner-1", limit=101)


def test_uninstall_job_rejects_invalid_state_transition(tmp_path):
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = make_store(tmp_path, clock=lambda: now)
    create_approval(store, now=now)
    store.consume_and_enqueue(
        approval_id="a" * 32,
        owner_id="owner-1",
        session_id="session-1",
        plan_id="b" * 32,
        plan_digest="c" * 64,
        action_digest="d" * 64,
        binding_json='{"action":"software.uninstall"}',
    )
    claimed = store.claim_next_job(worker_id="uninstall-worker-1", lease_seconds=60)

    with pytest.raises(UninstallApprovalConflict):
        store.transition_job(
            claimed["reservation_id"], worker_id="uninstall-worker-1", target="SUCCEEDED"
        )


def test_sqlite_claim_diagnostics_preserve_safe_error_code_without_raw_message():
    error = sqlite3.OperationalError("database is locked at C:/private/user/path")
    error.sqlite_errorcode = sqlite3.SQLITE_LOCKED
    error.sqlite_errorname = "SQLITE_LOCKED"

    diagnostic = _sqlite_error_context(error)

    assert diagnostic == f"sqlite_error=SQLITE_LOCKED; sqlite_errorcode={sqlite3.SQLITE_LOCKED}"
    assert "private" not in diagnostic
    assert "database is locked" not in diagnostic

