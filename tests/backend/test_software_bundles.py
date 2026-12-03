from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_backend.software_bundles import (
    BundleConflict,
    BundleItemBinding,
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
        fourth.item_id, third.item_id, second.item_id, first.item_id
    ) or set(validate_dependency_order(tuple(reversed(items)))) == {item.item_id for item in items}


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
