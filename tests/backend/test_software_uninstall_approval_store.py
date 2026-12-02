import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from agent_backend.software_uninstall_approval_store import (
    SQLiteSoftwareUninstallApprovalStore,
    UninstallApprovalConflict,
    UninstallApprovalExpired,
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
