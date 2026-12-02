"""Authenticated, read-only installed WinGet package inventory for uninstall."""
from fastapi import APIRouter, HTTPException, Request

from agent_backend.runtime_diagnostics import emit_event
from agent_backend.winget_inventory import WinGetInventoryError, read_installed_packages

router = APIRouter()


@router.get("/api/software/uninstall/inventory")
def get_software_uninstall_inventory(request: Request) -> dict:
    """Return exact WinGet package IDs; never infer scope, publisher, or display name."""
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
