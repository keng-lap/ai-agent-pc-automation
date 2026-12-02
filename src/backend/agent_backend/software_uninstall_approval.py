"""Separate exact-action approval binding for software uninstall."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SoftwareUninstallApprovalBinding(BaseModel):
    """Binds one uninstall plan digest to its exact inventory identity."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    schema_version: Literal["p6-611-uninstall-approval-v1"] = "p6-611-uninstall-approval-v1"
    action: Literal["software.uninstall"] = "software.uninstall"
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    package_id: str = Field(min_length=2, max_length=160)
    version: str | None = Field(default=None, max_length=80)
    source: str | None = Field(default=None, max_length=80)
    scope: Literal["user", "machine"] | None = None
    approval_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_digest(self) -> SoftwareUninstallApprovalBinding:
        expected = digest_software_uninstall_approval(
            plan_digest=self.plan_digest,
            candidate_id=self.candidate_id,
            package_id=self.package_id,
            version=self.version,
            source=self.source,
            scope=self.scope,
        )
        if self.approval_digest != expected:
            raise ValueError("uninstall approval digest does not match the exact proposal")
        return self


def digest_software_uninstall_approval(
    *,
    plan_digest: str,
    candidate_id: str,
    package_id: str,
    version: str | None,
    source: str | None,
    scope: str | None,
) -> str:
    payload = {
        "schema_version": "p6-611-uninstall-approval-v1",
        "action": "software.uninstall",
        "plan_digest": plan_digest,
        "candidate_id": candidate_id,
        "package_id": package_id,
        "version": version,
        "source": source,
        "scope": scope,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_software_uninstall_approval_binding(*, plan) -> SoftwareUninstallApprovalBinding:
    """Create the separate uninstall binding from a validated immutable plan."""
    from agent_backend.software_uninstall_plans import SoftwareUninstallPlan

    if not isinstance(plan, SoftwareUninstallPlan):
        raise TypeError("uninstall approval requires a validated uninstall plan")
    values = {
        "plan_digest": plan.plan_digest,
        "candidate_id": plan.candidate_id,
        "package_id": plan.package_id,
        "version": plan.version,
        "source": plan.source,
        "scope": plan.scope,
    }
    return SoftwareUninstallApprovalBinding(
        **values,
        approval_digest=digest_software_uninstall_approval(**values),
    )
