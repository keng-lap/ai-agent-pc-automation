"""Authenticated inventory and immutable uninstall proposal API."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from agent_backend.authenticator import AuthenticatorNotEnrolled, SecretStoreError
from agent_backend.runtime_diagnostics import emit_event
from agent_backend.software_uninstall_approval import (
    SoftwareUninstallApprovalBinding,
    build_software_uninstall_approval_binding,
)
from agent_backend.software_uninstall_approval_store import (
    SQLiteSoftwareUninstallApprovalStore,
    UninstallApprovalConflict,
    UninstallApprovalExpired,
    UninstallApprovalStoreError,
)
from agent_backend.software_uninstall_plans import (
    UninstallPlanCapacityError,
    UninstallPlanNotFound,
    software_uninstall_plan_store,
)
from agent_backend.winget_inventory import WinGetInventoryError, read_installed_packages

router = APIRouter()
_approval_store_lock = threading.RLock()


def _authenticated_context(request: Request, *, require_enrolled: bool = True):
    services = getattr(request.app.state, "auth_services", None)
    principal = getattr(request.state, "principal", None)
    if services is None or principal is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if not require_enrolled:
        return services, principal
    try:
        secret = services.secret_store.load(owner_sub=principal.owner_sub)
    except SecretStoreError:
        raise HTTPException(status_code=503, detail="Authenticator storage unavailable.") from None
    if secret is None:
        raise HTTPException(status_code=403, detail="Authenticator enrollment required.")
    return services, principal


def _approval_store(request: Request) -> SQLiteSoftwareUninstallApprovalStore:
    store = getattr(request.app.state, "uninstall_approval_store", None)
    if store is not None:
        return store
    with _approval_store_lock:
        store = getattr(request.app.state, "uninstall_approval_store", None)
        if store is None:
            job_store_path = getattr(request.app.state, "job_store_path", None)
            if job_store_path is None:
                raise HTTPException(status_code=503, detail="Uninstall approval storage is unavailable.")
            path = Path(job_store_path).with_name("software-uninstall-approvals.sqlite3")
            try:
                store = SQLiteSoftwareUninstallApprovalStore(path)
            except UninstallApprovalStoreError:
                raise HTTPException(status_code=503, detail="Uninstall approval storage is unavailable.") from None
            request.app.state.uninstall_approval_store = store
    return store


class SoftwareUninstallProposalRequest(BaseModel):
    """The client may select only an opaque inventory candidate ID."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    candidate_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class SoftwareUninstallApprovalChallengeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    plan_id: str
    challenge_id: str
    expires_at: float
    package_id: str
    installed_version: str | None
    source: str | None
    scope: str | None
    approval_digest: str
    notice: str = "EXACT_ACTION_TOTP_REQUIRED"


class SoftwareUninstallApprovalProofRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    challenge_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    totp_code: str = Field(pattern=r"^[0-9]{6}$")


class SoftwareUninstallApprovalResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    plan_id: str
    approved: bool = True
    approval_digest: str
    package_id: str
    version: str | None
    reservation_id: str
    execution_state: str = "QUEUED"
    notice: str = "APPROVED_QUEUED_NOT_YET_EXECUTED"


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


@router.post(
    "/api/software/uninstall/proposals/{plan_id}/approval",
    response_model=SoftwareUninstallApprovalChallengeResponse,
)
def create_software_uninstall_approval(
    plan_id: str,
    request: Request,
) -> SoftwareUninstallApprovalChallengeResponse:
    """Create a session-bound TOTP challenge for this exact uninstall plan."""
    services, principal = _authenticated_context(request)
    try:
        plan = software_uninstall_plan_store.get(plan_id, owner_id=principal.owner_sub)
    except UninstallPlanNotFound:
        raise HTTPException(status_code=404, detail="Uninstall proposal not found or expired.") from None
    binding = build_software_uninstall_approval_binding(plan=plan)
    store = _approval_store(request)
    # Serialize the durable uniqueness check and challenge creation. The app
    # rejects multi-worker mode, so this lock covers every in-process caller.
    with _approval_store_lock:
        try:
            if store.has_active_approval(
                owner_id=principal.owner_sub,
                plan_id=plan.plan_id,
                plan_digest=plan.plan_digest,
                action_digest=binding.approval_digest,
            ):
                raise HTTPException(
                    status_code=409,
                    detail="This uninstall proposal already has an active approval challenge.",
                )
        except UninstallApprovalConflict:
            raise HTTPException(
                status_code=409,
                detail="This uninstall proposal already has an approval record.",
            ) from None
        except UninstallApprovalStoreError:
            raise HTTPException(status_code=503, detail="Uninstall approval storage is unavailable.") from None
        try:
            challenge = services.step_up.create(
                owner_sub=principal.owner_sub,
                session_id=principal.session_id,
                plan_id=plan.plan_id,
                action_digest=binding.approval_digest,
                risk_class="high",
            )
        except (ValueError, RuntimeError):
            raise HTTPException(status_code=503, detail="Uninstall approval challenge is unavailable.") from None
        try:
            store.create_approval(
                approval_id=challenge.challenge_id,
                owner_id=principal.owner_sub,
                session_id=principal.session_id,
                plan_id=plan.plan_id,
                plan_digest=plan.plan_digest,
                action_digest=binding.approval_digest,
                expires_at=datetime.fromtimestamp(challenge.expires_at, tz=UTC),
            )
        except UninstallApprovalConflict:
            services.step_up.invalidate_challenge(
                challenge_id=challenge.challenge_id,
                owner_sub=principal.owner_sub,
                session_id=principal.session_id,
            )
            raise HTTPException(status_code=409, detail="This uninstall proposal already has an approval challenge.") from None
        except UninstallApprovalStoreError:
            services.step_up.invalidate_challenge(
                challenge_id=challenge.challenge_id,
                owner_sub=principal.owner_sub,
                session_id=principal.session_id,
            )
            raise HTTPException(status_code=503, detail="Uninstall approval could not be persisted.") from None
    emit_event(
        event_code="UNINSTALL_APPROVAL_CHALLENGE_CREATED",
        component="uninstall",
        stage="approval_challenge",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={"package_id": plan.package_id},
    )
    return SoftwareUninstallApprovalChallengeResponse(
        plan_id=plan.plan_id,
        challenge_id=challenge.challenge_id,
        expires_at=challenge.expires_at,
        package_id=plan.package_id,
        installed_version=plan.version,
        source=plan.source,
        scope=plan.scope,
        approval_digest=binding.approval_digest,
    )


@router.post(
    "/api/software/uninstall/proposals/{plan_id}/approval/confirm",
    response_model=SoftwareUninstallApprovalResult,
)
def confirm_software_uninstall_approval(
    plan_id: str,
    payload: SoftwareUninstallApprovalProofRequest,
    request: Request,
) -> SoftwareUninstallApprovalResult:
    """Verify TOTP, then atomically consume approval and enqueue one uninstall job."""
    services, principal = _authenticated_context(request)
    try:
        plan = software_uninstall_plan_store.get(plan_id, owner_id=principal.owner_sub)
    except UninstallPlanNotFound:
        raise HTTPException(status_code=404, detail="Uninstall proposal not found or expired.") from None
    binding = build_software_uninstall_approval_binding(plan=plan)
    store = _approval_store(request)
    with _approval_store_lock:
        def load_current_secret() -> str:
            secret = services.secret_store.load(owner_sub=principal.owner_sub)
            if secret is None:
                raise AuthenticatorNotEnrolled
            return secret

        try:
            accepted = services.step_up.verify_and_consume(
                challenge_id=payload.challenge_id,
                owner_sub=principal.owner_sub,
                session_id=principal.session_id,
                plan_id=plan.plan_id,
                action_digest=binding.approval_digest,
                risk_class="high",
                secret_loader=load_current_secret,
                code=payload.totp_code,
            )
        except AuthenticatorNotEnrolled:
            raise HTTPException(status_code=403, detail="Authenticator enrollment required.") from None
        except SecretStoreError:
            raise HTTPException(status_code=503, detail="Authenticator storage unavailable.") from None
        if not accepted:
            challenge = services.step_up.get(payload.challenge_id)
            if challenge is None or challenge.status != "active":
                raise HTTPException(status_code=410, detail="Uninstall approval challenge expired or is no longer usable.")
            raise HTTPException(status_code=403, detail="Step-up verification failed.")
        try:
            reservation_id = store.consume_and_enqueue(
                approval_id=payload.challenge_id,
                owner_id=principal.owner_sub,
                session_id=principal.session_id,
                plan_id=plan.plan_id,
                plan_digest=plan.plan_digest,
                action_digest=binding.approval_digest,
                binding_json=binding.model_dump_json(),
            )
        except UninstallApprovalExpired:
            raise HTTPException(status_code=410, detail="Uninstall approval expired before it could be queued.") from None
        except UninstallApprovalConflict:
            raise HTTPException(status_code=409, detail="Uninstall approval was already consumed or conflicts with an existing job.") from None
        except UninstallApprovalStoreError:
            raise HTTPException(status_code=503, detail="Uninstall job could not be durably queued.") from None
    emit_event(
        event_code="UNINSTALL_APPROVAL_QUEUED",
        component="uninstall",
        stage="approval_queue",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={"package_id": plan.package_id, "reservation_id": reservation_id},
    )
    return SoftwareUninstallApprovalResult(
        plan_id=plan.plan_id,
        approval_digest=binding.approval_digest,
        package_id=plan.package_id,
        version=plan.version,
        reservation_id=reservation_id,
    )


@router.get("/api/software/uninstall/jobs")
def list_software_uninstall_jobs(request: Request, limit: int = 50) -> dict:
    """Return only the authenticated owner's bounded uninstall job history."""
    _services, principal = _authenticated_context(request, require_enrolled=False)
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="Job history limit must be between 1 and 100.")
    try:
        rows = _approval_store(request).list_jobs(
            owner_id=principal.owner_sub, limit=limit,
        )
        jobs = [store_job_summary(row) for row in rows]
    except UninstallApprovalStoreError:
        raise HTTPException(status_code=503, detail="Uninstall job history is temporarily unavailable.") from None
    return {"jobs": jobs}


@router.get("/api/software/uninstall/proposals/{plan_id}/job")
def get_software_uninstall_job_for_plan(plan_id: str, request: Request) -> dict:
    _services, principal = _authenticated_context(request, require_enrolled=False)
    if len(plan_id) != 32 or any(char not in "0123456789abcdef" for char in plan_id):
        raise HTTPException(status_code=404, detail="Uninstall job not found.")
    try:
        return store_job_summary(_approval_store(request).get_job_for_plan(
            plan_id=plan_id, owner_id=principal.owner_sub,
        ))
    except UninstallApprovalConflict:
        raise HTTPException(status_code=404, detail="Uninstall job not found.") from None
    except UninstallApprovalStoreError:
        raise HTTPException(status_code=503, detail="Uninstall job status is temporarily unavailable.") from None


def store_job_summary(row: dict) -> dict:
    try:
        binding = SoftwareUninstallApprovalBinding.model_validate_json(row["binding_json"])
    except (KeyError, TypeError, ValueError):
        raise UninstallApprovalStoreError("uninstall job binding is unavailable") from None
    return {
        "reservation_id": row["reservation_id"],
        "plan_id": row["plan_id"],
        "package_id": binding.package_id,
        "version": binding.version,
        "state": row["state"],
        "attempts": row["attempts"],
        "result_code": row["result_code"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
