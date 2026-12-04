from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_backend.software_bundles import (
    BundleConflict,
    BundleItemBinding,
    BundleItemRequest,
    BundleNotFound,
    SQLiteBundleStore,
    canonical_bundle_digest,
    owner_digest,
    session_digest,
    validate_dependency_order,
)


def _item(number: int, *, depends_on: tuple[str, ...] = ()) -> BundleItemBinding:
    identifier = f"{number:032x}"
    return BundleItemBinding(
        item_id=identifier,
        plan_id=identifier,
        plan_digest=f"{number:064x}",
        evidence_id=f"{number + 100:032x}",
        approval_digest=f"{number + 200:064x}",
        binding_json="{}",
        package_source="winget",
        package_id=f"Vendor.Package{number}",
        package_name=f"Package {number}",
        publisher="Vendor Ltd.",
        version="1.0.0",
        architecture="x64",
        scope="user",
        evidence_expires_at=datetime.now(UTC) + timedelta(minutes=10),
        depends_on=depends_on,
    )


def test_bundle_dependency_order_is_deterministic_and_dependency_first() -> None:
    first, second, third, fourth = (_item(index) for index in range(1, 5))
    items = (
        first,
        second.model_copy(update={"depends_on": (first.item_id,)}),
        third.model_copy(update={"depends_on": (first.item_id,)}),
        fourth.model_copy(update={"depends_on": (second.item_id, third.item_id)}),
    )
    order = validate_dependency_order(items)
    assert order == (first.item_id, second.item_id, third.item_id, fourth.item_id)
    assert validate_dependency_order(tuple(reversed(items))) == (
        first.item_id, third.item_id, second.item_id, fourth.item_id
    )


def test_bundle_dependency_cycle_and_missing_reference_are_rejected() -> None:
    first, second = _item(1), _item(2)
    cyclic = (
        first.model_copy(update={"depends_on": (second.item_id,)}),
        second.model_copy(update={"depends_on": (first.item_id,)}),
    )
    with pytest.raises(ValueError, match="cycle"):
        validate_dependency_order(cyclic)
    missing = (first.model_copy(update={"depends_on": ("f" * 32,)}), second)
    with pytest.raises(ValueError, match="missing"):
        validate_dependency_order(missing)


def test_bundle_rejects_duplicate_child_plan_ids() -> None:
    first, second = _item(1), _item(2).model_copy(update={"plan_id": _item(1).plan_id})
    with pytest.raises(ValueError, match="duplicate child plan"):
        validate_dependency_order((first, second))


def test_bundle_digest_changes_when_dependency_or_session_changes() -> None:
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=2)
    first, second = _item(1), _item(2)
    items = (first, second.model_copy(update={"depends_on": (first.item_id,)}))
    order = validate_dependency_order(items)
    base = canonical_bundle_digest(
        bundle_id="a" * 32,
        owner_hash=owner_digest("owner"),
        session_hash=session_digest("session"),
        created_at=now,
        expires_at=expires,
        items=items,
        topological_order=order,
    )
    changed_items = (first, second.model_copy(update={"depends_on": ()}))
    changed = canonical_bundle_digest(
        bundle_id="a" * 32,
        owner_hash=owner_digest("owner"),
        session_hash=session_digest("session"),
        created_at=now,
        expires_at=expires,
        items=changed_items,
        topological_order=validate_dependency_order(changed_items),
    )
    other_session = canonical_bundle_digest(
        bundle_id="a" * 32,
        owner_hash=owner_digest("owner"),
        session_hash=session_digest("other-session"),
        created_at=now,
        expires_at=expires,
        items=items,
        topological_order=order,
    )
    assert base != changed
    assert base != other_session


class _Lease:
    def verify(self) -> None:
        return None


class _SecureStorage:
    @contextmanager
    def protect_database(self, _path: Path):
        yield _Lease()


def test_bundle_execution_setting_defaults_off_and_persists_per_owner(tmp_path: Path) -> None:
    path = tmp_path / "bundle-settings.sqlite3"
    store = SQLiteBundleStore(path, secure_storage=_SecureStorage())

    assert store.get_execution_enabled(owner_id="owner-a") is False
    assert store.get_execution_enabled(owner_id="owner-b") is False

    assert store.set_execution_enabled(owner_id="owner-a", enabled=True) is True
    assert store.get_execution_enabled(owner_id="owner-a") is True
    assert store.get_execution_enabled(owner_id="owner-b") is False

    store.close()
    reopened = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    assert reopened.get_execution_enabled(owner_id="owner-a") is True
    assert reopened.set_execution_enabled(owner_id="owner-a", enabled=False) is False
    assert reopened.get_execution_enabled(owner_id="owner-a") is False
    reopened.close()


def test_bundle_toggle_digest_binds_target_owner_and_session() -> None:
    from agent_backend.software_bundle_api import _bundle_toggle_digest

    base = _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=False,
        owner_id="owner-a",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=False,
        expected_enabled=False,
        owner_id="owner-a",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=True,
        owner_id="owner-a",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=False,
        owner_id="owner-b",
        session_id="session-a",
    )
    assert base != _bundle_toggle_digest(
        action_id="a" * 32,
        enabled=True,
        expected_enabled=False,
        owner_id="owner-a",
        session_id="session-b",
    )


def test_bundle_store_persists_one_use_approval(tmp_path: Path) -> None:
    path = tmp_path / "operations.sqlite3"
    store = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    now = datetime.now(UTC)
    item_a, item_b = _item(1), _item(2)
    items = (item_a, item_b.model_copy(update={"depends_on": (item_a.item_id,)}))
    order = validate_dependency_order(items)
    bundle_id = "a" * 32
    challenge_id = "b" * 32
    digest = canonical_bundle_digest(
        bundle_id=bundle_id,
        owner_hash=owner_digest("owner"),
        session_hash=session_digest("session"),
        created_at=now,
        expires_at=now + timedelta(minutes=2),
        items=items,
        topological_order=order,
    )
    pending = store.create_pending(
        bundle_id=bundle_id,
        owner_id="owner",
        session_hash=session_digest("session"),
        bundle_digest=digest,
        challenge_id=challenge_id,
        items=items,
        topological_order=order,
        created_at=now,
        expires_at=now + timedelta(minutes=2),
    )
    assert pending.state == "AWAITING_APPROVAL"
    approved = store.approve(
        bundle_id=bundle_id,
        owner_id="owner",
        session_hash=session_digest("session"),
        bundle_digest=digest,
        challenge_id=challenge_id,
        now=now + timedelta(seconds=1),
    )
    assert approved.state == "APPROVED"
    assert store.get(bundle_id=bundle_id, owner_id="owner").approved_at == approved.approved_at
    with pytest.raises(BundleConflict):
        store.approve(
            bundle_id=bundle_id,
            owner_id="owner",
            session_hash=session_digest("session"),
            bundle_digest=digest,
            challenge_id=challenge_id,
            now=now + timedelta(seconds=2),
        )


def test_bundle_store_rejects_cross_session_and_duplicate_child_claims(tmp_path: Path) -> None:
    path = tmp_path / "operations.sqlite3"
    store = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    now = datetime.now(UTC)
    items = (_item(1), _item(2))
    order = validate_dependency_order(items)
    bundle_id = "c" * 32
    challenge_id = "d" * 32
    digest = canonical_bundle_digest(
        bundle_id=bundle_id,
        owner_hash=owner_digest("owner"),
        session_hash=session_digest("session"),
        created_at=now,
        expires_at=now + timedelta(minutes=2),
        items=items,
        topological_order=order,
    )
    store.create_pending(
        bundle_id=bundle_id,
        owner_id="owner",
        session_hash=session_digest("session"),
        bundle_digest=digest,
        challenge_id=challenge_id,
        items=items,
        topological_order=order,
        created_at=now,
        expires_at=now + timedelta(minutes=2),
    )
    with pytest.raises(BundleConflict):
        store.approve(
            bundle_id=bundle_id,
            owner_id="owner",
            session_hash=session_digest("different-session"),
            bundle_digest=digest,
            challenge_id=challenge_id,
            now=now + timedelta(seconds=1),
        )
    with pytest.raises(BundleConflict):
        store.create_pending(
            bundle_id="e" * 32,
            owner_id="owner",
            session_hash=session_digest("session"),
            bundle_digest="f" * 64,
            challenge_id="1" * 32,
            items=items,
            topological_order=order,
            created_at=now,
            expires_at=now + timedelta(minutes=2),
        )


def test_bundle_api_uses_one_digest_bound_totp_and_does_not_dispatch(monkeypatch) -> None:
    import json
    from dataclasses import replace
    from types import SimpleNamespace

    from agent_backend import software_bundle_api as api
    from agent_backend.software_approval import (
        VerifiedPackageEvidence,
        build_install_approval_binding,
    )
    from agent_backend.software_bundles import BundleRecord

    now = datetime.now(UTC)
    owner = "bundle-owner"
    session = "bundle-session"
    plans = {}
    bindings = {}
    for number in (11, 12):
        plan_id = f"{number:032x}"
        evidence_id = f"{number + 100:032x}"
        plan_digest = f"{number:064x}"
        evidence = VerifiedPackageEvidence(
            evidence_id=evidence_id,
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
        binding = build_install_approval_binding(plan_digest=plan_digest, evidence=evidence)
        plans[plan_id] = SimpleNamespace(
            plan_id=plan_id,
            plan_digest=plan_digest,
            evidence_id=evidence_id,
            owner_digest=owner_digest(owner),
            package_id=evidence.package_id,
            package_name=evidence.package_name,
            publisher=evidence.publisher,
            version=evidence.version,
            architecture=evidence.architecture,
            scope=evidence.scope,
        )
        bindings[evidence_id] = binding

    class StepUp:
        def __init__(self):
            self.created = []
            self.invalidated = []
            self.verified = []

        def create(self, **kwargs):
            self.created.append(kwargs)
            return SimpleNamespace(challenge_id="f" * 32, expires_at=(now + timedelta(minutes=2)).timestamp())

        def invalidate_challenge(self, **kwargs):
            self.invalidated.append(kwargs)
            return True

        def invalidate_owner_session(self, **kwargs):
            self.invalidated.append({"owner_session": kwargs})
            return 1

        def verify_and_consume(self, **kwargs):
            self.verified.append(kwargs)
            assert kwargs["secret_loader"]() == "totp-secret"
            return True

        def get(self, _challenge_id):
            return SimpleNamespace(status="active")

    step_up = StepUp()
    class BundleStore:
        def __init__(self):
            self.record = None
            self.approve_calls = []

        def create_pending(self, **kwargs):
            self.record = BundleRecord(
                bundle_id=kwargs["bundle_id"],
                owner_id=kwargs["owner_id"],
                session_digest=kwargs["session_hash"],
                bundle_digest=kwargs["bundle_digest"],
                challenge_id=kwargs["challenge_id"],
                state="AWAITING_APPROVAL",
                items_json=json.dumps([item.model_dump(mode="json") for item in kwargs["items"]]),
                topological_order_json=json.dumps(list(kwargs["topological_order"])),
                created_at=kwargs["created_at"].isoformat(),
                expires_at=kwargs["expires_at"].isoformat(),
                approved_at=None,
                version=0,
            )
            return self.record

        def get_execution_enabled(self, *, owner_id):
            assert owner_id == owner
            return True

        def get(self, **kwargs):
            assert kwargs["owner_id"] == owner
            assert self.record is not None
            return self.record

        def approve(self, **kwargs):
            self.approve_calls.append(kwargs)
            self.record = replace(
                self.record,
                state="APPROVED",
                approved_at=kwargs["now"].isoformat(),
                version=self.record.version + 1,
            )
            return self.record

        def get_execution_snapshot(self, **kwargs):
            assert kwargs["bundle_id"] == self.record.bundle_id
            assert kwargs["owner_id"] == owner
            stored = json.loads(self.record.items_json)
            return {
                "state": "APPROVED",
                "current_item_id": None,
                "items": tuple({
                    "item_id": item["item_id"],
                    "state": "NOT_STARTED",
                    "result_code": None,
                } for item in stored),
            }

    store = BundleStore()
    principal = SimpleNamespace(owner_sub=owner, session_id=session)
    services = SimpleNamespace(
        step_up=step_up,
        secret_store=SimpleNamespace(load=lambda owner_sub: "totp-secret"),
    )
    request = SimpleNamespace(
        state=SimpleNamespace(principal=principal, correlation_id="correlation"),
        app=SimpleNamespace(state=SimpleNamespace(auth_services=services, bundle_install_enabled=True, bundle_execution_available=True, bundle_coordinator_thread=SimpleNamespace(is_alive=lambda: True))),
    )
    monkeypatch.setattr(api, "_bundle_store", lambda _request: store)
    monkeypatch.setattr(api.software_install_plan_store, "get", lambda plan_id, **_kwargs: plans[plan_id])
    monkeypatch.setattr(api.software_evidence_registry, "bind_to_plan", lambda evidence_id, **_kwargs: bindings[evidence_id])

    challenge = api.create_bundle_approval(
        api.BundleCreateRequest(items=(
            BundleItemRequest(plan_id=f"{11:032x}"),
            BundleItemRequest(plan_id=f"{12:032x}", depends_on=(f"{11:032x}",)),
        )),
        request,
    )
    assert challenge.state == "AWAITING_APPROVAL"
    assert challenge.item_count == 2
    assert len(step_up.created) == 1
    assert step_up.created[0]["action_digest"] == challenge.bundle_digest
    assert step_up.invalidated == []
    assert store.record.state == "AWAITING_APPROVAL"

    approved = api.confirm_bundle_approval(
        challenge.bundle_id,
        api.BundleApprovalConfirmRequest(challenge_id=challenge.challenge_id, totp_code="123456"),
        request,
    )
    assert approved.state == "APPROVED"
    assert approved.notice == "APPROVAL_ACCEPTED"
    assert len(step_up.verified) == 1
    assert step_up.verified[0]["plan_id"] == challenge.bundle_id
    assert step_up.verified[0]["action_digest"] == challenge.bundle_digest
    assert len(store.approve_calls) == 1
    assert not hasattr(store, "dispatch")
    status = api.get_bundle_status(challenge.bundle_id, request)
    assert status.state == "APPROVED"
    assert len(status.items) == 2


def test_bundle_execution_switch_requires_exact_totp_and_persists_setting(monkeypatch) -> None:
    from threading import RLock
    from types import SimpleNamespace

    from fastapi import HTTPException

    from agent_backend import software_bundle_api as api

    owner = "switch-owner"
    session = "switch-session"

    class StepUp:
        def __init__(self):
            self.created = []
            self.verified = []
            self.invalidated = []

        def create(self, **kwargs):
            self.created.append(kwargs)
            return SimpleNamespace(
                challenge_id="c" * 32,
                expires_at=(datetime.now(UTC) + timedelta(minutes=2)).timestamp(),
            )

        def verify_and_consume(self, **kwargs):
            self.verified.append(kwargs)
            assert kwargs["secret_loader"]() == "totp-secret"
            return True

        def invalidate_challenge(self, **kwargs):
            self.invalidated.append(kwargs)
            return True

        def invalidate_owner_session(self, **kwargs):
            self.invalidated.append({"owner_session": kwargs})
            return 1

    class Store:
        def __init__(self):
            self.enabled = False

        def get_execution_enabled(self, *, owner_id):
            assert owner_id == owner
            return self.enabled

        def set_execution_enabled(self, *, owner_id, enabled, now):
            assert owner_id == owner
            self.enabled = enabled
            return enabled

    step_up = StepUp()
    store = Store()
    services = SimpleNamespace(
        step_up=step_up,
        secret_store=SimpleNamespace(load=lambda owner_sub: "totp-secret"),
    )
    app_state = SimpleNamespace(
        auth_services=services,
        bundle_install_enabled=False,
        bundle_execution_available=True,
        bundle_coordinator_thread=SimpleNamespace(is_alive=lambda: True),
        bundle_execution_lock=RLock(),
    )
    request = SimpleNamespace(
        state=SimpleNamespace(
            principal=SimpleNamespace(owner_sub=owner, session_id=session),
            correlation_id="switch-correlation",
        ),
        app=SimpleNamespace(state=app_state),
    )
    monkeypatch.setattr(api, "_bundle_store", lambda _request: store)

    challenge = api.create_bundle_execution_settings_challenge(
        api.BundleExecutionSettingsChallengeRequest(enabled=True),
        request,
    )
    assert challenge.enabled is True
    assert challenge.expected_enabled is False
    assert step_up.created[0]["plan_id"] == challenge.action_id
    assert step_up.created[0]["action_digest"] == api._bundle_toggle_digest(
        action_id=challenge.action_id,
        enabled=True,
        expected_enabled=False,
        owner_id=owner,
        session_id=session,
    )

    result = api.confirm_bundle_execution_settings(
        api.BundleExecutionSettingsConfirmRequest(
            action_id=challenge.action_id,
            challenge_id=challenge.challenge_id,
            enabled=True,
            expected_enabled=False,
            totp_code="123456",
        ),
        request,
    )
    assert result.enabled is True
    assert result.available is True
    assert store.enabled is True
    assert app_state.bundle_install_enabled is True
    assert step_up.verified[0]["action_digest"] == step_up.created[0]["action_digest"]
    assert step_up.invalidated[-1] == {"owner_session": {"owner_sub": owner, "session_id": session}}

    status = api.get_bundle_execution_settings(request)
    assert status.enabled is True
    assert status.available is True

    stale = api.create_bundle_execution_settings_challenge(
        api.BundleExecutionSettingsChallengeRequest(enabled=False),
        request,
    )
    assert stale.expected_enabled is True
    store.enabled = False
    with pytest.raises(HTTPException) as error:
        api.confirm_bundle_execution_settings(
            api.BundleExecutionSettingsConfirmRequest(
                action_id=stale.action_id,
                challenge_id=stale.challenge_id,
                enabled=False,
                expected_enabled=True,
                totp_code="654321",
            ),
            request,
        )
    assert error.value.status_code == 409
    assert step_up.invalidated[-1]["challenge_id"] == stale.challenge_id
    assert len(step_up.verified) == 1


def test_persisted_bundle_tampering_fails_closed_before_approval() -> None:
    import json
    from dataclasses import replace

    from fastapi import HTTPException

    from agent_backend.software_bundle_api import _validated_record_items
    from agent_backend.software_bundles import BundleRecord

    now = datetime.now(UTC)
    items = (_item(1), _item(2))
    order = validate_dependency_order(items)
    bundle_id = "9" * 32
    owner = "integrity-owner"
    session_hash = session_digest("integrity-session")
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
    record = BundleRecord(
        bundle_id=bundle_id,
        owner_id=owner,
        session_digest=session_hash,
        bundle_digest=digest,
        challenge_id="8" * 32,
        state="AWAITING_APPROVAL",
        items_json=json.dumps([item.model_dump(mode="json") for item in items]),
        topological_order_json=json.dumps(list(order)),
        created_at=now.isoformat(),
        expires_at=expires.isoformat(),
        approved_at=None,
        version=0,
    )
    validated, validated_order = _validated_record_items(record, owner_id=owner)
    assert validated == items
    assert validated_order == order

    changed = json.loads(record.items_json)
    changed[0]["package_id"] = "Attacker.Replacement"
    tampered = replace(record, items_json=json.dumps(changed))
    with pytest.raises(HTTPException) as captured:
        _validated_record_items(tampered, owner_id=owner)
    assert captured.value.status_code == 503


def test_bundle_approval_api_fails_closed_when_coordinator_is_disabled() -> None:
    from types import SimpleNamespace

    from fastapi import HTTPException

    from agent_backend import software_bundle_api as api
    from agent_backend.software_bundles import BundleItemRequest

    request = SimpleNamespace(
        state=SimpleNamespace(principal=SimpleNamespace(owner_sub="owner", session_id="session")),
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=SimpleNamespace(bundle_install_enabled=False),
                bundle_execution_available=False,
                bundle_coordinator_thread=None,
            )
        ),
    )
    payload = api.BundleCreateRequest(items=(
        BundleItemRequest(plan_id="1" * 32),
        BundleItemRequest(plan_id="2" * 32),
    ))
    with pytest.raises(HTTPException) as captured:
        api.create_bundle_approval(payload, request)
    assert captured.value.status_code == 409


def test_legacy_status_rejects_dependency_order_that_places_dependent_first() -> None:
    import json
    from types import SimpleNamespace

    from fastapi import HTTPException

    from agent_backend.software_bundle_api import _legacy_status_items

    prerequisite = _item(51)
    dependent = _item(52, depends_on=(prerequisite.item_id,))
    record = SimpleNamespace(
        items_json=json.dumps([
            prerequisite.model_dump(mode="json", exclude={"binding_json"}),
            dependent.model_dump(mode="json", exclude={"binding_json"}),
        ]),
        topological_order_json=json.dumps([dependent.item_id, prerequisite.item_id]),
    )

    with pytest.raises(HTTPException) as captured:
        _legacy_status_items(record)
    assert captured.value.status_code == 503


def test_legacy_bundle_without_separate_bindings_remains_readable_and_pending_challenge_expires(
    tmp_path: Path,
) -> None:
    import json
    import sqlite3

    path = tmp_path / "legacy-bundle.sqlite3"
    now = datetime.now(UTC)
    items = (_item(41), _item(42))
    order = validate_dependency_order(items)
    bundle_id = "a" * 32
    owner = "legacy-owner"
    session_hash = session_digest("legacy-session")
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
    store = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    store.create_pending(
        bundle_id=bundle_id,
        owner_id=owner,
        session_hash=session_hash,
        bundle_digest=digest,
        challenge_id="c" * 32,
        items=items,
        topological_order=order,
        created_at=now,
        expires_at=expires,
    )
    store.close()
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM bundle_item_bindings WHERE bundle_id=?", (bundle_id,))

    upgraded = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    legacy = upgraded.get(bundle_id=bundle_id, owner_id=owner)
    assert legacy.state == "EXPIRED"
    legacy_items = json.loads(legacy.items_json)
    assert tuple(item["item_id"] for item in legacy_items) == tuple(item.item_id for item in items)
    assert all("binding_json" not in item for item in legacy_items)

    from agent_backend.software_bundle_api import _legacy_status_items

    legacy_status = _legacy_status_items(legacy)
    assert legacy_status is not None
    status_items, status_order = legacy_status
    assert tuple(item.item_id for item in status_items) == tuple(item.item_id for item in items)
    assert status_order == order



def test_bundle_execution_events_are_owner_scoped_append_only_and_paginated(
    tmp_path: Path,
) -> None:
    path = tmp_path / "bundle-events.sqlite3"
    now = datetime.now(UTC)
    items = (_item(71), _item(72))
    order = validate_dependency_order(items)
    bundle_id = "b" * 32
    owner = "events-owner"
    session_hash = session_digest("events-session")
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
    store = SQLiteBundleStore(path, secure_storage=_SecureStorage())
    store.create_pending(
        bundle_id=bundle_id,
        owner_id=owner,
        session_hash=session_hash,
        bundle_digest=digest,
        challenge_id="d" * 32,
        items=items,
        topological_order=order,
        created_at=now,
        expires_at=expires,
    )
    store.approve(
        bundle_id=bundle_id,
        owner_id=owner,
        session_hash=session_hash,
        bundle_digest=digest,
        challenge_id="d" * 32,
        now=now + timedelta(seconds=1),
    )
    store.record_child_state(
        bundle_id=bundle_id,
        owner_id=owner,
        item_id=items[0].item_id,
        state="QUEUED",
        now=now + timedelta(seconds=2),
    )
    store.record_child_state(
        bundle_id=bundle_id,
        owner_id=owner,
        item_id=items[0].item_id,
        state="RUNNING",
        now=now + timedelta(seconds=3),
    )
    first_page = store.list_execution_events(
        bundle_id=bundle_id, owner_id=owner, after_sequence=0, limit=2
    )
    second_page = store.list_execution_events(
        bundle_id=bundle_id, owner_id=owner, after_sequence=first_page[-1]["sequence"], limit=2
    )
    assert [event["event_code"] for event in first_page] == [
        "BUNDLE_APPROVED", "CHILD_STATE_CHANGED"
    ]
    assert second_page[0]["state"] == "RUNNING"
    assert all("binding_json" not in event and "owner_id" not in event for event in first_page + second_page)

    with pytest.raises(BundleNotFound):
        store.list_execution_events(
            bundle_id=bundle_id, owner_id="another-owner", after_sequence=0, limit=10
        )
    with pytest.raises(ValueError):
        store.list_execution_events(bundle_id=bundle_id, owner_id=owner, after_sequence=-1)
    with pytest.raises(ValueError):
        store.list_execution_events(bundle_id=bundle_id, owner_id=owner, limit=102)
    store.close()
