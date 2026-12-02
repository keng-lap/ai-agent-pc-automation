"""Authenticated inventory and immutable uninstall proposal API."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from agent_backend.runtime_diagnostics import emit_event
from agent_backend.software_uninstall_plans import (
    SoftwareUninstallPlan,
    UninstallPlanCapacityError,
    software_uninstall_plan_store,
)
from agent_backend.winget_inventory import WinGetInventoryError, read_installed_packages

router = APIRouter()


class SoftwareUninstallProposalRequest(BaseModel):
    """The client may select only an opaque inventory candidate ID."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    candidate_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class SoftwareUninstallProposalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    plan_id: str
    plan_digest: str
    action: str
    candidate_id: str
    package_id: str
    installed_version: str | None
    source: str | None
    scope: str | None
    expires_at: str
    notice: str = "PROPOSAL_ONLY_REQUIRES_SEPARATE_APPROVAL"


def _owner_id(request: Request) -> str:
    principal = getattr(request.state, "principal", None)
    owner_id = getattr(principal, "owner_sub", None)
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise HTTPException(status_code=401, detail="Authenticated owner is required.")
    return owner_id


@router.get("/api/software/uninstall/inventory")
def get_software_uninstall_inventory(request: Request) -> dict:
    """Return exact package IDs; never infer scope, publisher, or display name."""
    correlation = getattr(request.state, "correlation_id", "unknown")
    emit_event(
        event_code="UNINSTALL_INVENTORY_STARTED",
        component="uninstall",
        stage="inventory",
        correlation=correlation,
    )
    try:
        packages = read_installed_packages()
    except WinGetInventoryError:
        emit_event(
            event_code="UNINSTALL_INVENTORY_FAILED",
            component="uninstall",
            stage="inventory",
            correlation=correlation,
            severity="WARNING",
            fields={"failure_code": "inventory_unavailable"},
        )
        raise HTTPException(
            status_code=503,
            detail="Installed software inventory is unavailable or could not be verified.",
        ) from None
    emit_event(
        event_code="UNINSTALL_INVENTORY_COMPLETED",
        component="uninstall",
        stage="inventory",
        correlation=correlation,
        fields={"candidate_count": len(packages)},
    )
    return {
        "candidates": [
            {
                "candidate_id": item.candidate_id,
                "display_name": item.display_name,
                "package_id": item.package_id,
                "installed_version": item.version,
                "publisher": item.publisher,
                "source": item.source,
                "scope": item.scope,
                "uninstall_capable": item.uninstall_capable,
                "evidence_status": item.evidence_status,
                "limitations": [
                    "WinGet export does not establish publisher or installation scope.",
                    "Display name is represented by the exact package ID.",
                    "A candidate is not an uninstall authorization.",
                ],
            }
            for item in packages
        ],
        "read_only": True,
        "completeness": "WINGET_EXPORT_SOURCE_MATCHED_ONLY",
        "limitations": [
            "WinGet export may omit installed applications that cannot be matched to a configured source.",
            "An absent candidate does not prove that an application is not installed.",
        ],
        "notice": "INVENTORY_ONLY_NO_UNINSTALL_EXECUTED",
    }


@router.post(
    "/api/software/uninstall/proposals",
    response_model=SoftwareUninstallProposalResponse,
)
def create_software_uninstall_proposal(
    payload: SoftwareUninstallProposalRequest,
    request: Request,
) -> SoftwareUninstallProposalResponse:
    """Re-read inventory and mint a short-lived immutable proposal, never an approval."""
    correlation = getattr(request.state, "correlation_id", "unknown")
    owner_id = _owner_id(request)
    try:
        packages = read_installed_packages()
    except WinGetInventoryError:
        emit_event(
            event_code="UNINSTALL_PROPOSAL_REJECTED",
            component="uninstall",
            stage="proposal_inventory",
            correlation=correlation,
            severity="WARNING",
            fields={"failure_code": "inventory_unavailable"},
        )
        raise HTTPException(
            status_code=503,
            detail="Installed software inventory is unavailable or could not be verified.",
        ) from None
    matches = [item for item in packages if item.candidate_id == payload.candidate_id]
    if len(matches) != 1:
        emit_event(
            event_code="UNINSTALL_PROPOSAL_REJECTED",
            component="uninstall",
            stage="proposal_inventory",
            correlation=correlation,
            severity="WARNING",
            fields={"failure_code": "candidate_not_current"},
        )
        raise HTTPException(
            status_code=409,
            detail="The selected installed-software candidate is no longer current.",
        )
    try:
        plan = software_uninstall_plan_store.create(matches[0], owner_id=owner_id)
    except UninstallPlanCapacityError:
        raise HTTPException(
            status_code=503,
            detail="Uninstall proposal capacity is temporarily unavailable.",
        ) from None
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=409,
            detail="The selected candidate cannot be proposed for uninstall.",
        ) from None
    emit_event(
        event_code="UNINSTALL_PROPOSAL_CREATED",
        component="uninstall",
        stage="proposal_created",
        correlation=correlation,
        fields={"package_id": plan.package_id},
    )
    return SoftwareUninstallProposalResponse(
        plan_id=plan.plan_id,
        plan_digest=plan.plan_digest,
        action=plan.action,
        candidate_id=plan.candidate_id,
        package_id=plan.package_id,
        installed_version=plan.version,
        source=plan.source,
        scope=plan.scope,
        expires_at=plan.expires_at.isoformat(),
    )
