import pytest
from pydantic import ValidationError

from agent_backend.software_uninstall_approval import (
    SoftwareUninstallApprovalBinding,
    build_software_uninstall_approval_binding,
)
from agent_backend.software_uninstall_plans import SoftwareUninstallPlanStore
from agent_backend.winget_inventory import InstalledPackage


def make_plan():
    candidate = InstalledPackage(
        candidate_id="a" * 32,
        package_id="Example.Editor",
        version="2.4.1",
        source="winget",
        display_name="Example.Editor",
    )
    return SoftwareUninstallPlanStore().create(candidate, owner_id="owner-1")


def test_uninstall_approval_binding_is_action_and_identity_specific():
    plan = make_plan()
    binding = build_software_uninstall_approval_binding(plan=plan)

    assert binding.action == "software.uninstall"
    assert binding.plan_digest == plan.plan_digest
    assert binding.candidate_id == plan.candidate_id
    assert binding.package_id == plan.package_id
    assert binding.version == plan.version
    assert binding.source == plan.source
    assert binding.scope is None
    assert len(binding.approval_digest) == 64


def test_uninstall_approval_binding_rejects_digest_or_action_substitution():
    plan = make_plan()
    binding = build_software_uninstall_approval_binding(plan=plan)

    with pytest.raises(ValidationError):
        SoftwareUninstallApprovalBinding.model_validate(
            {
                **binding.model_dump(),
                "approval_digest": "f" * 64,
            }
        )

    with pytest.raises(ValidationError):
        SoftwareUninstallApprovalBinding.model_validate(
            {
                **binding.model_dump(),
                "action": "software.install",
            }
        )
