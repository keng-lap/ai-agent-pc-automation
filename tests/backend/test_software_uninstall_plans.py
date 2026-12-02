from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from agent_backend.software_uninstall_plans import (
    UNINSTALL_PLAN_TTL,
    SoftwareUninstallPlanStore,
    UninstallPlanNotFound,
)
from agent_backend.winget_inventory import InstalledPackage


def candidate(**changes):
    values = {
        "candidate_id": "a" * 32,
        "package_id": "Example.Editor",
        "version": "2.4.1",
        "source": "winget",
        "display_name": "Example.Editor",
    }
    values.update(changes)
    return InstalledPackage(**values)


def test_uninstall_plan_binds_exact_candidate_and_is_immutable():
    now = datetime(2026, 12, 2, tzinfo=UTC)
    store = SoftwareUninstallPlanStore(clock=lambda: now)

    plan = store.create(candidate(), owner_id="owner-1")

    assert plan.action == "software.uninstall"
    assert plan.candidate_id == "a" * 32
    assert plan.package_id == "Example.Editor"
    assert plan.version == "2.4.1"
    assert plan.source == "winget"
    assert plan.scope is None
    assert plan.owner_digest
    assert plan.plan_digest
    assert plan.expires_at == now + UNINSTALL_PLAN_TTL
    assert store.get(plan.plan_id, owner_id="owner-1") == plan
    with pytest.raises(ValidationError):
        plan.package_id = "Other.Package"


def test_uninstall_plan_is_owner_scoped_and_expires():
    now = datetime(2026, 12, 2, tzinfo=UTC)
    clock = [now]
    store = SoftwareUninstallPlanStore(clock=lambda: clock[0])
    plan = store.create(candidate(), owner_id="owner-1")

    with pytest.raises(UninstallPlanNotFound):
        store.get(plan.plan_id, owner_id="owner-2")

    clock[0] = plan.expires_at
    with pytest.raises(UninstallPlanNotFound):
        store.get(plan.plan_id, owner_id="owner-1")


@pytest.mark.parametrize(
    "changes",
    [
        {"evidence_status": "VERIFIED"},
        {"uninstall_capable": False},
    ],
)
def test_uninstall_plan_rejects_ineligible_inventory_candidate(changes):
    store = SoftwareUninstallPlanStore()
    with pytest.raises(ValueError):
        store.create(candidate(**changes), owner_id="owner-1")


def test_uninstall_plan_rejects_invalid_owner():
    store = SoftwareUninstallPlanStore()
    with pytest.raises(ValueError):
        store.create(candidate(), owner_id=" ")


@pytest.mark.parametrize(
    "changes",
    [
        {"version": None},
        {"source": None},
    ],
)
def test_uninstall_plan_rejects_candidates_without_exact_version_or_source(changes):
    store = SoftwareUninstallPlanStore()
    with pytest.raises(ValueError):
        store.create(candidate(**changes), owner_id="owner-1")
