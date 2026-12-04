"""Bundle-wide exact-digest TOTP approval API (P6-612-F4).

This API creates and approves an immutable bundle. It does not queue or execute
installers; dispatch belongs to the separately bounded F5 coordinator.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .auth_audit import record_auth_audit_event
from .authenticator import AuthenticatorNotEnrolled, SecretStoreError
from .runtime_diagnostics import emit_event
from .software_bundles import (
    BUNDLE_APPROVAL_TTL,
    BundleConflict,
    BundleCreateRequest,
    BundleError,
    BundleItemBinding,
    BundleNotFound,
    SQLiteBundleStore,
    canonical_bundle_digest,
    owner_digest,
    session_digest,
    validate_dependency_order,
)
from .software_evidence import EvidenceNotFound, EvidenceRejected, software_evidence_registry
from .software_install_plans import InstallPlanNotFound, software_install_plan_store

router = APIRouter()
_lock = threading.RLock()


class BundleApprovalChallengeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    bundle_id: str
    challenge_id: str
    bundle_digest: str
    expires_at: str
    state: Literal["AWAITING_APPROVAL"] = "AWAITING_APPROVAL"
    item_count: int
    topological_order: tuple[str, ...]


class BundleApprovalConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    challenge_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    totp_code: str = Field(pattern=r"^[0-9]{6,8}$")


class BundleApprovalResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    bundle_id: str
    bundle_digest: str
    state: Literal["APPROVED"] = "APPROVED"
    approved_at: str
    item_count: int
    notice: Literal["APPROVAL_ACCEPTED"] = "APPROVAL_ACCEPTED"


class BundleStatusItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    item_id: str
    package_source: Literal["winget"]
    package_id: str
    package_name: str
    version: str
    architecture: Literal["x86", "x64", "arm64"]
    scope: Literal["user", "machine"]
    depends_on: tuple[str, ...]
    state: Literal[
        "NOT_STARTED", "QUEUED", "CLAIMED", "RUNNING", "VERIFYING",
        "SUCCEEDED", "FAILED", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY",
    ] = "NOT_STARTED"
    result_code: str | None = None


class BundleExecutionEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    sequence: int
    item_id: str | None
    event_code: Literal["BUNDLE_APPROVED", "BUNDLE_STATE_CHANGED", "CHILD_STATE_CHANGED"]
    previous_state: Literal[
        "AWAITING_APPROVAL", "APPROVED", "RUNNING", "PAUSED_REBOOT",
        "SUCCEEDED", "COMPLETED_WITH_FAILURES", "COMPLETED_WITH_UNKNOWN",
        "FAILED", "BLOCKED", "NOT_STARTED", "QUEUED", "CLAIMED",
        "VERIFYING", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY",
    ] | None
    state: Literal[
        "AWAITING_APPROVAL", "APPROVED", "RUNNING", "PAUSED_REBOOT",
        "SUCCEEDED", "COMPLETED_WITH_FAILURES", "COMPLETED_WITH_UNKNOWN",
        "FAILED", "BLOCKED", "NOT_STARTED", "QUEUED", "CLAIMED",
        "VERIFYING", "UNKNOWN", "REBOOT_REQUIRED", "BLOCKED_DEPENDENCY",
    ]
    result_code: str | None
    occurred_at: str


class BundleExecutionEventsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    bundle_id: str
    events: tuple[BundleExecutionEventResponse, ...]
    next_after_sequence: int
    has_more: bool


class BundleExecutionSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    enabled: bool
    available: bool


class BundleExecutionSettingsChallengeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    enabled: bool


class BundleExecutionSettingsChallengeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    action_id: str
    challenge_id: str
    expires_at: float
    enabled: bool
    expected_enabled: bool


class BundleExecutionSettingsConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    action_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    challenge_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    enabled: bool
    expected_enabled: bool
    totp_code: str = Field(pattern=r"^[0-9]{6,8}$")


class BundleStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    bundle_id: str
    bundle_digest: str
    state: Literal["AWAITING_APPROVAL", "APPROVED", "EXPIRED", "REVOKED"]
    execution_state: Literal[
        "APPROVED", "RUNNING", "PAUSED_REBOOT", "SUCCEEDED",
        "COMPLETED_WITH_FAILURES", "COMPLETED_WITH_UNKNOWN", "FAILED", "BLOCKED",
    ] | None = None
    current_item_id: str | None = None
    created_at: str
    expires_at: str
    approved_at: str | None
    items: tuple[BundleStatusItem, ...]
    topological_order: tuple[str, ...]
    notice: Literal["STATUS_ONLY_NO_DISPATCH"] = "STATUS_ONLY_NO_DISPATCH"


def _bundle_toggle_digest(
    *, action_id: str, enabled: bool, expected_enabled: bool, owner_id: str, session_id: str
) -> str:
    payload = {
        "action": "software.install.bundle.execution.toggle",
        "action_id": action_id,
        "enabled": enabled,
        "expected_enabled": expected_enabled,
        "owner_digest": owner_digest(owner_id),
        "session_digest": session_digest(session_id),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _bundle_execution_enabled(request: Request) -> bool:
    enabled = bool(getattr(request.app.state, "bundle_install_enabled", False))
    available = bool(getattr(request.app.state, "bundle_execution_available", False))
    coordinator = getattr(request.app.state, "bundle_coordinator_thread", None)
    principal = getattr(request.state, "principal", None)
    if not enabled or not available or coordinator is None or not coordinator.is_alive() or principal is None:
        return False
    try:
        persisted = _bundle_store(request).get_execution_enabled(owner_id=principal.owner_sub)
    except (BundleError, ValueError, RuntimeError, HTTPException):
        return False
    return persisted


def _principal(request: Request):
    principal = getattr(request.state, "principal", None)
    if principal is None or not getattr(principal, "owner_sub", None) or not getattr(principal, "session_id", None):
        raise HTTPException(status_code=401, detail="Authentication required.")
    return principal


def _services(request: Request):
    services = getattr(request.app.state, "auth_services", None)
    if services is None:
        raise HTTPException(status_code=503, detail="Authenticator services are unavailable.")
    return services


def _bundle_store(request: Request) -> SQLiteBundleStore:
    store = getattr(request.app.state, "bundle_store", None)
    if store is not None:
        return store
    lock = getattr(request.app.state, "bundle_store_lock", None)
    path = getattr(request.app.state, "job_store_path", None)
    if lock is None or path is None:
        raise HTTPException(status_code=503, detail="Protected bundle storage is unavailable.")
    with lock:
        store = getattr(request.app.state, "bundle_store", None)
        if store is None:
            try:
                store = SQLiteBundleStore(path)
            except BundleError:
                raise HTTPException(status_code=503, detail="Protected bundle storage is unavailable.") from None
            request.app.state.bundle_store = store
    return store


def _validated_record_items(record, *, owner_id: str) -> tuple[tuple[BundleItemBinding, ...], tuple[str, ...]]:
    try:
        items = tuple(BundleItemBinding.model_validate_json(json.dumps(item)) for item in json.loads(record.items_json))
        stored_order = tuple(json.loads(record.topological_order_json))
        computed_order = validate_dependency_order(items)
        computed_digest = canonical_bundle_digest(
            bundle_id=record.bundle_id,
            owner_hash=owner_digest(owner_id),
            session_hash=record.session_digest,
            created_at=datetime.fromisoformat(record.created_at),
            expires_at=datetime.fromisoformat(record.expires_at),
            items=items,
            topological_order=computed_order,
        )
    except (TypeError, ValueError, json.JSONDecodeError, ValidationError):
        raise HTTPException(status_code=503, detail="Stored bundle integrity check failed.") from None
    if (
        computed_order != stored_order
        or not secrets.compare_digest(computed_digest, record.bundle_digest)
    ):
        raise HTTPException(status_code=503, detail="Stored bundle integrity check failed.")
    return items, stored_order


def _legacy_status_items(record) -> tuple[tuple[BundleStatusItem, ...], tuple[str, ...]] | None:
    """Build a read-only view from legacy summaries without recreating execution bindings."""
    try:
        summaries = json.loads(record.items_json)
        if not isinstance(summaries, list) or any(
            not isinstance(item, dict) or "binding_json" in item for item in summaries
        ):
            return None
        items = tuple(
            BundleStatusItem(
                item_id=item["item_id"],
                package_source=item["package_source"],
                package_id=item["package_id"],
                package_name=item["package_name"],
                version=item["version"],
                architecture=item["architecture"],
                scope=item["scope"],
                depends_on=tuple(item["depends_on"]),
            )
            for item in summaries
        )
        order = tuple(json.loads(record.topological_order_json))
        identifiers = {item.item_id for item in items}
        if (
            len(items) < 1
            or len(order) != len(items)
            or len(set(order)) != len(order)
            or set(order) != identifiers
        ):
            raise ValueError("legacy bundle summary order is invalid")
        positions = {item_id: index for index, item_id in enumerate(order)}
        for item in items:
            if (
                len(item.depends_on) != len(set(item.depends_on))
                or any(
                    dependency not in identifiers
                    or dependency == item.item_id
                    or positions[dependency] >= positions[item.item_id]
                    for dependency in item.depends_on
                )
            ):
                raise ValueError("legacy bundle dependency order is invalid")
        return items, order
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, ValidationError):
        raise HTTPException(
            status_code=503,
            detail="Legacy bundle status summary is unavailable.",
        ) from None


def _resolve_items(payload: BundleCreateRequest, *, owner_id: str) -> tuple[BundleItemBinding, ...]:
    plan_ids = [item.plan_id for item in payload.items]
    if len(plan_ids) != len(set(plan_ids)):
        raise HTTPException(status_code=422, detail="Duplicate child plan references are not allowed.")
    plan_id_set = set(plan_ids)
    resolved: list[BundleItemBinding] = []
    now = datetime.now(UTC)
    for item in payload.items:
        if any(dependency not in plan_id_set or dependency == item.plan_id for dependency in item.depends_on):
            raise HTTPException(status_code=422, detail="Bundle dependency references are invalid.")
        try:
            plan = software_install_plan_store.get(item.plan_id, owner_id=owner_id)
            binding = software_evidence_registry.bind_to_plan(
                evidence_id=plan.evidence_id,
                plan_digest=plan.plan_digest,
            )
        except InstallPlanNotFound:
            raise HTTPException(status_code=404, detail="One or more install proposals are missing or expired.") from None
        except EvidenceNotFound:
            raise HTTPException(status_code=404, detail="Verified package evidence is missing or expired.") from None
        except EvidenceRejected:
            raise HTTPException(status_code=409, detail="Verified package evidence no longer matches its proposal.") from None
        evidence = binding.evidence
        if (
            plan.owner_digest != owner_digest(owner_id)
            or plan.evidence_id != evidence.evidence_id
            or plan.package_id.casefold() != evidence.package_id.casefold()
            or plan.package_name.casefold() != evidence.package_name.casefold()
            or plan.publisher.casefold() != evidence.publisher.casefold()
            or plan.version != evidence.version
            or plan.architecture != evidence.architecture
            or plan.scope != evidence.scope
        ):
            raise HTTPException(status_code=409, detail="A child proposal no longer matches its verified evidence.")
        try:
            binding.ensure_fresh(now=now)
            resolved.append(BundleItemBinding(
                item_id=plan.plan_id,
                plan_id=plan.plan_id,
                plan_digest=plan.plan_digest,
                evidence_id=evidence.evidence_id,
                approval_digest=binding.approval_digest,
                binding_json=binding.model_dump_json(),
                package_source=evidence.source,
                package_id=evidence.package_id,
                package_name=evidence.package_name,
                publisher=evidence.publisher,
                version=evidence.version,
                architecture=evidence.architecture,
                scope=evidence.scope,
                evidence_expires_at=evidence.expires_at,
                depends_on=item.depends_on,
            ))
        except (TypeError, ValueError):
            raise HTTPException(status_code=409, detail="A child proposal or evidence has expired.") from None
    try:
        validate_dependency_order(tuple(resolved))
    except ValueError:
        raise HTTPException(status_code=422, detail="Bundle dependency graph is invalid or cyclic.") from None
    return tuple(resolved)


@router.get(
    "/api/software/install/bundles/settings",
    response_model=BundleExecutionSettingsResponse,
)
def get_bundle_execution_settings(request: Request) -> BundleExecutionSettingsResponse:
    """Read the persisted owner-scoped live execution switch."""
    principal = _principal(request)
    execution_lock = getattr(request.app.state, "bundle_execution_lock", _lock)
    with _lock:
        with execution_lock:
            try:
                enabled = _bundle_store(request).get_execution_enabled(owner_id=principal.owner_sub)
            except (BundleError, ValueError):
                raise HTTPException(
                    status_code=503,
                    detail="Bundle execution settings are unavailable.",
                ) from None
            # Reconcile the cached runtime gate only after a successful protected read.
            request.app.state.bundle_install_enabled = enabled
    coordinator = getattr(request.app.state, "bundle_coordinator_thread", None)
    available = bool(
        getattr(request.app.state, "bundle_execution_available", False)
        and coordinator is not None
        and coordinator.is_alive()
    )
    return BundleExecutionSettingsResponse(enabled=enabled, available=available)


@router.post(
    "/api/software/install/bundles/settings/challenge",
    response_model=BundleExecutionSettingsChallengeResponse,
)
def create_bundle_execution_settings_challenge(
    payload: BundleExecutionSettingsChallengeRequest,
    request: Request,
) -> BundleExecutionSettingsChallengeResponse:
    """Create a one-use TOTP challenge bound to the exact requested switch state."""
    principal = _principal(request)
    coordinator = getattr(request.app.state, "bundle_coordinator_thread", None)
    available = bool(
        getattr(request.app.state, "bundle_execution_available", False)
        and coordinator is not None
        and coordinator.is_alive()
    )
    if payload.enabled and not available:
        raise HTTPException(
            status_code=503,
            detail="Bundle execution is not available on this device.",
        )
    services = _services(request)
    try:
        secret = services.secret_store.load(owner_sub=principal.owner_sub)
    except SecretStoreError:
        raise HTTPException(status_code=503, detail="Authenticator storage unavailable.") from None
    if secret is None:
        raise HTTPException(status_code=403, detail="Authenticator enrollment required.")
    execution_lock = getattr(request.app.state, "bundle_execution_lock", _lock)
    with _lock:
        with execution_lock:
            try:
                current = _bundle_store(request).get_execution_enabled(owner_id=principal.owner_sub)
                if current is payload.enabled:
                    raise HTTPException(
                        status_code=409,
                        detail="Bundle execution setting already has this value.",
                    )
                action_id = uuid.uuid4().hex
                digest = _bundle_toggle_digest(
                    action_id=action_id,
                    enabled=payload.enabled,
                    expected_enabled=current,
                    owner_id=principal.owner_sub,
                    session_id=principal.session_id,
                )
                challenge = services.step_up.create(
                    owner_sub=principal.owner_sub,
                    session_id=principal.session_id,
                    plan_id=action_id,
                    action_digest=digest,
                    risk_class="high",
                )
            except HTTPException:
                raise
            except (BundleError, RuntimeError, ValueError):
                raise HTTPException(
                    status_code=503,
                    detail="Bundle execution setting challenge is unavailable.",
                ) from None
    return BundleExecutionSettingsChallengeResponse(
        action_id=action_id,
        challenge_id=challenge.challenge_id,
        expires_at=challenge.expires_at,
        enabled=payload.enabled,
        expected_enabled=current,
    )


@router.post(
    "/api/software/install/bundles/settings/confirm",
    response_model=BundleExecutionSettingsResponse,
)
def confirm_bundle_execution_settings(
    payload: BundleExecutionSettingsConfirmRequest,
    request: Request,
) -> BundleExecutionSettingsResponse:
    """Consume exact-action TOTP before atomically changing the persisted switch."""
    principal = _principal(request)
    coordinator = getattr(request.app.state, "bundle_coordinator_thread", None)
    available = bool(
        getattr(request.app.state, "bundle_execution_available", False)
        and coordinator is not None
        and coordinator.is_alive()
    )
    if payload.enabled and not available:
        raise HTTPException(status_code=503, detail="Bundle execution is not available on this device.")
    services = _services(request)

    def load_current_secret() -> str:
        secret = services.secret_store.load(owner_sub=principal.owner_sub)
        if secret is None:
            raise AuthenticatorNotEnrolled
        return secret

    digest = _bundle_toggle_digest(
        action_id=payload.action_id,
        enabled=payload.enabled,
        expected_enabled=payload.expected_enabled,
        owner_id=principal.owner_sub,
        session_id=principal.session_id,
    )
    with _lock:
        execution_lock = getattr(request.app.state, "bundle_execution_lock", _lock)
        with execution_lock:
            try:
                store = _bundle_store(request)
                current = store.get_execution_enabled(owner_id=principal.owner_sub)
            except (BundleError, ValueError):
                raise HTTPException(status_code=503, detail="Bundle execution settings are unavailable.") from None
            if current is not payload.expected_enabled or current is payload.enabled:
                services.step_up.invalidate_challenge(
                    challenge_id=payload.challenge_id,
                    owner_sub=principal.owner_sub,
                    session_id=principal.session_id,
                )
                raise HTTPException(
                    status_code=409,
                    detail="Bundle execution setting changed; reload before confirming.",
                )
            try:
                accepted = services.step_up.verify_and_consume(
                    challenge_id=payload.challenge_id,
                    owner_sub=principal.owner_sub,
                    session_id=principal.session_id,
                    plan_id=payload.action_id,
                    action_digest=digest,
                    risk_class="high",
                    secret_loader=load_current_secret,
                    code=payload.totp_code,
                )
            except AuthenticatorNotEnrolled:
                raise HTTPException(
                    status_code=403,
                    detail="Authenticator enrollment required.",
                ) from None
            except SecretStoreError:
                raise HTTPException(
                    status_code=503,
                    detail="Authenticator storage unavailable.",
                ) from None
            if not accepted:
                record_auth_audit_event(
                    event_type="auth.step_up",
                    outcome="denied",
                    reason="invalid_bundle_setting_change",
                )
                raise HTTPException(
                    status_code=403,
                    detail="Step-up verification failed or challenge expired.",
                )
            try:
                store.set_execution_enabled(
                    owner_id=principal.owner_sub,
                    enabled=payload.enabled,
                    now=datetime.now(UTC),
                )
            except (BundleError, ValueError):
                # The TOTP is consumed; never retry a write with an uncertain outcome.
                raise HTTPException(
                    status_code=503,
                    detail="Setting result is uncertain; reload bundle settings before proceeding.",
                ) from None
            # A successful change invalidates every other outstanding toggle challenge
            # for this owner/session, preventing old state bindings from becoming valid again.
            services.step_up.invalidate_owner_session(
                owner_sub=principal.owner_sub,
                session_id=principal.session_id,
            )
            request.app.state.bundle_install_enabled = payload.enabled

    record_auth_audit_event(event_type="auth.step_up", outcome="success")
    emit_event(
        event_code="BUNDLE_EXECUTION_SETTING_CHANGED",
        component="bundle",
        stage="bundle_settings",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={"enabled": payload.enabled},
    )
    return BundleExecutionSettingsResponse(enabled=payload.enabled, available=available)


@router.post("/api/software/install/bundles/approval", response_model=BundleApprovalChallengeResponse)
def create_bundle_approval(payload: BundleCreateRequest, request: Request) -> BundleApprovalChallengeResponse:
    """Create one challenge bound to the exact immutable bundle; no child is queued."""
    principal = _principal(request)
    if not _bundle_execution_enabled(request):
        raise HTTPException(status_code=409, detail="Bundle installation is disabled.")
    services = _services(request)
    try:
        secret = services.secret_store.load(owner_sub=principal.owner_sub)
    except SecretStoreError:
        raise HTTPException(status_code=503, detail="Authenticator storage unavailable.") from None
    if secret is None:
        raise HTTPException(status_code=403, detail="Authenticator enrollment required.")

    items = _resolve_items(payload, owner_id=principal.owner_sub)
    order = validate_dependency_order(items)
    now = datetime.now(UTC)
    bundle_id = uuid.uuid4().hex
    expires_at = min(
        [now + BUNDLE_APPROVAL_TTL, *(item.evidence_expires_at for item in items)]
    )
    if expires_at <= now:
        raise HTTPException(status_code=409, detail="Bundle evidence has expired.")
    session_hash = session_digest(principal.session_id)
    digest = canonical_bundle_digest(
        bundle_id=bundle_id,
        owner_hash=owner_digest(principal.owner_sub),
        session_hash=session_hash,
        created_at=now,
        expires_at=expires_at,
        items=items,
        topological_order=order,
    )
    try:
        challenge = services.step_up.create(
            owner_sub=principal.owner_sub,
            session_id=principal.session_id,
            plan_id=bundle_id,
            action_digest=digest,
            risk_class="high",
        )
    except (RuntimeError, ValueError):
        raise HTTPException(status_code=503, detail="Bundle approval challenge could not be created.") from None
    try:
        _bundle_store(request).create_pending(
            bundle_id=bundle_id,
            owner_id=principal.owner_sub,
            session_hash=session_hash,
            bundle_digest=digest,
            challenge_id=challenge.challenge_id,
            items=items,
            topological_order=order,
            created_at=now,
            expires_at=expires_at,
        )
    except BundleConflict:
        services.step_up.invalidate_challenge(
            challenge_id=challenge.challenge_id,
            owner_sub=principal.owner_sub,
            session_id=principal.session_id,
        )
        raise HTTPException(status_code=409, detail="A child proposal is already bound to another active bundle.") from None
    except BundleError:
        services.step_up.invalidate_challenge(
            challenge_id=challenge.challenge_id,
            owner_sub=principal.owner_sub,
            session_id=principal.session_id,
        )
        raise HTTPException(status_code=503, detail="Bundle approval could not be durably stored.") from None
    emit_event(
        event_code="INSTALL_BUNDLE_APPROVAL_CHALLENGE_CREATED",
        component="bundle",
        stage="bundle_approval",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={"bundle_id": bundle_id, "item_count": len(items)},
    )
    return BundleApprovalChallengeResponse(
        bundle_id=bundle_id,
        challenge_id=challenge.challenge_id,
        bundle_digest=digest,
        expires_at=expires_at.isoformat(),
        item_count=len(items),
        topological_order=order,
    )


@router.post("/api/software/install/bundles/{bundle_id}/confirm", response_model=BundleApprovalResult)
def confirm_bundle_approval(
    bundle_id: str,
    payload: BundleApprovalConfirmRequest,
    request: Request,
) -> BundleApprovalResult:
    """Consume one TOTP for the whole bundle; approval does not dispatch children."""
    principal = _principal(request)
    if not _bundle_execution_enabled(request):
        raise HTTPException(status_code=409, detail="Bundle installation is disabled.")
    services = _services(request)
    try:
        record = _bundle_store(request).get(bundle_id=bundle_id, owner_id=principal.owner_sub)
    except BundleNotFound:
        raise HTTPException(status_code=404, detail="Bundle not found.") from None
    except BundleError:
        raise HTTPException(status_code=503, detail="Bundle status is unavailable.") from None
    session_hash = session_digest(principal.session_id)
    if record.state != "AWAITING_APPROVAL" or record.challenge_id != payload.challenge_id:
        raise HTTPException(status_code=409, detail="Bundle approval is stale or already consumed.")
    if not secrets.compare_digest(record.session_digest, session_hash):
        raise HTTPException(status_code=403, detail="Bundle approval belongs to another session.")
    if datetime.now(UTC) >= datetime.fromisoformat(record.expires_at):
        raise HTTPException(status_code=410, detail="Bundle approval expired.")
    # Recompute the canonical digest before trusting any persisted child or dependency data.
    stored_items, _stored_order = _validated_record_items(record, owner_id=principal.owner_sub)
    for item in stored_items:
        try:
            plan = software_install_plan_store.get(item.plan_id, owner_id=principal.owner_sub)
            current = software_evidence_registry.bind_to_plan(
                evidence_id=item.evidence_id,
                plan_digest=plan.plan_digest,
            )
        except (InstallPlanNotFound, EvidenceNotFound, EvidenceRejected):
            raise HTTPException(status_code=409, detail="A child proposal or its evidence is no longer valid.") from None
        if (
            plan.plan_digest != item.plan_digest
            or plan.evidence_id != item.evidence_id
            or current.approval_digest != item.approval_digest
            or current.evidence.version != item.version
            or current.evidence.package_id != item.package_id
            or current.evidence.architecture != item.architecture
            or current.evidence.scope != item.scope
        ):
            raise HTTPException(status_code=409, detail="Bundle contents changed; create a new bundle.")
        try:
            current.ensure_fresh(now=datetime.now(UTC))
        except ValueError:
            raise HTTPException(status_code=409, detail="A child evidence record has expired.") from None

    def load_current_secret() -> str:
        secret = services.secret_store.load(owner_sub=principal.owner_sub)
        if secret is None:
            raise AuthenticatorNotEnrolled
        return secret

    with _lock:
        try:
            accepted = services.step_up.verify_and_consume(
                challenge_id=payload.challenge_id,
                owner_sub=principal.owner_sub,
                session_id=principal.session_id,
                plan_id=bundle_id,
                action_digest=record.bundle_digest,
                risk_class="high",
                secret_loader=load_current_secret,
                code=payload.totp_code,
            )
        except AuthenticatorNotEnrolled:
            raise HTTPException(status_code=403, detail="Authenticator enrollment required.") from None
        except SecretStoreError:
            raise HTTPException(status_code=503, detail="Authenticator storage unavailable.") from None
        if accepted:
            try:
                approved = _bundle_store(request).approve(
                    bundle_id=bundle_id,
                    owner_id=principal.owner_sub,
                    session_hash=session_hash,
                    bundle_digest=record.bundle_digest,
                    challenge_id=payload.challenge_id,
                    now=datetime.now(UTC),
                )
            except BundleConflict:
                raise HTTPException(status_code=409, detail="Bundle approval was already consumed or expired.") from None
            except BundleError:
                # The TOTP is consumed. Never retry or dispatch on an ambiguous storage result.
                raise HTTPException(status_code=503, detail="Approval result is uncertain; check bundle status before proceeding.") from None
    if not accepted:
        record_auth_audit_event(event_type="auth.step_up", outcome="denied", reason="invalid_bundle_approval")
        state = services.step_up.get(payload.challenge_id)
        if state is None or state.status != "active":
            raise HTTPException(status_code=410, detail="Bundle approval challenge expired or is no longer usable.")
        raise HTTPException(status_code=403, detail="Step-up verification failed.")
    record_auth_audit_event(event_type="auth.step_up", outcome="success")
    emit_event(
        event_code="INSTALL_BUNDLE_APPROVED",
        component="bundle",
        stage="bundle_approval",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={"bundle_id": bundle_id, "item_count": len(stored_items)},
    )
    return BundleApprovalResult(
        bundle_id=bundle_id,
        bundle_digest=approved.bundle_digest,
        approved_at=approved.approved_at or datetime.now(UTC).isoformat(),
        item_count=len(stored_items),
    )


@router.get("/api/software/install/bundles/{bundle_id}", response_model=BundleStatusResponse)
def get_bundle_status(bundle_id: str, request: Request) -> BundleStatusResponse:
    """Read owner-scoped bundle approval state; this route cannot dispatch or mutate."""
    principal = _principal(request)
    try:
        record = _bundle_store(request).get(bundle_id=bundle_id, owner_id=principal.owner_sub)
    except BundleNotFound:
        raise HTTPException(status_code=404, detail="Bundle not found.") from None
    except BundleError:
        raise HTTPException(status_code=503, detail="Bundle status is unavailable.") from None
    try:
        items_verified, stored_order = _validated_record_items(record, owner_id=principal.owner_sub)
    except HTTPException:
        legacy = _legacy_status_items(record)
        if legacy is None:
            raise
        items, stored_order = legacy
    else:
        items = tuple(
            BundleStatusItem(
                item_id=item.item_id,
                package_source=item.package_source,
                package_id=item.package_id,
                package_name=item.package_name,
                version=item.version,
                architecture=item.architecture,
                scope=item.scope,
                depends_on=item.depends_on,
            )
            for item in items_verified
        )
    execution_state = None
    current_item_id = None
    if record.state == "APPROVED":
        try:
            snapshot = _bundle_store(request).get_execution_snapshot(
                bundle_id=record.bundle_id,
                owner_id=principal.owner_sub,
            )
        except BundleError:
            raise HTTPException(status_code=503, detail="Bundle execution status is unavailable.") from None
        execution_state = snapshot["state"]
        current_item_id = snapshot["current_item_id"]
        execution_items = {item["item_id"]: item for item in snapshot["items"]}
        if set(execution_items) != {item.item_id for item in items}:
            raise HTTPException(status_code=503, detail="Bundle execution item set is inconsistent.")
        items = tuple(
            item.model_copy(update={
                "state": execution_items[item.item_id]["state"],
                "result_code": execution_items[item.item_id]["result_code"],
            })
            for item in items
        )
    return BundleStatusResponse(
        bundle_id=record.bundle_id,
        bundle_digest=record.bundle_digest,
        state=(
            "EXPIRED"
            if record.state == "AWAITING_APPROVAL"
            and datetime.now(UTC) >= datetime.fromisoformat(record.expires_at)
            else record.state
        ),
        execution_state=execution_state,
        current_item_id=current_item_id,
        created_at=record.created_at,
        expires_at=record.expires_at,
        approved_at=record.approved_at,
        items=items,
        topological_order=stored_order,
    )


@router.get(
    "/api/software/install/bundles/{bundle_id}/events",
    response_model=BundleExecutionEventsResponse,
)
def get_bundle_execution_events(
    bundle_id: str,
    request: Request,
    after_sequence: int = 0,
    limit: int = 50,
) -> BundleExecutionEventsResponse:
    """Read an owner-scoped append-only execution timeline; never dispatches work."""
    principal = _principal(request)
    if type(after_sequence) is not int or after_sequence < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="Bundle event cursor or limit is invalid.")
    try:
        events = _bundle_store(request).list_execution_events(
            bundle_id=bundle_id,
            owner_id=principal.owner_sub,
            after_sequence=after_sequence,
            limit=limit + 1,
        )
    except BundleNotFound:
        raise HTTPException(status_code=404, detail="Bundle not found.") from None
    except BundleError:
        raise HTTPException(status_code=503, detail="Bundle events are unavailable.") from None
    has_more = len(events) > limit
    page = events[:limit]
    next_sequence = page[-1]["sequence"] if page else after_sequence
    return BundleExecutionEventsResponse(
        bundle_id=bundle_id,
        events=tuple(BundleExecutionEventResponse(**event) for event in page),
        next_after_sequence=next_sequence,
        has_more=has_more,
    )
