"""Immutable, owner-scoped short-lived uninstall proposals (P6-611)."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent_backend.winget_inventory import InstalledPackage

UNINSTALL_PLAN_TTL = timedelta(minutes=5)
MAX_ACTIVE_UNINSTALL_PLANS = 128


def _canonical_payload(
    *,
    candidate_id: str,
    owner_digest: str,
    package_id: str,
    version: str | None,
    source: str | None,
    scope: str | None,
    created_at: datetime,
    expires_at: datetime,
) -> str:
    return json.dumps(
        {
            "schema_version": "p6-611-uninstall-plan-v1",
            "action": "software.uninstall",
            "candidate_id": candidate_id,
            "owner_digest": owner_digest,
            "package_id": package_id,
            "version": version,
            "source": source,
            "scope": scope,
            "created_at": created_at.isoformat(),
            "expires_at": expires_at.isoformat(),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(**values: object) -> str:
    return hashlib.sha256(_canonical_payload(**values).encode("utf-8")).hexdigest()


class SoftwareUninstallPlan(BaseModel):
    """Frozen exact-action proposal; possession of a plan is not authorization."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    schema_version: Literal["p6-611-uninstall-plan-v1"] = "p6-611-uninstall-plan-v1"
    plan_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    action: Literal["software.uninstall"] = "software.uninstall"
    candidate_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    owner_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    package_id: str = Field(min_length=2, max_length=160)
    version: str | None = Field(default=None, max_length=80)
    source: str | None = Field(default=None, max_length=80)
    scope: Literal["user", "machine"] | None = None
    created_at: datetime
    expires_at: datetime
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_integrity(self) -> SoftwareUninstallPlan:
        for value in (self.created_at, self.expires_at):
            if value.tzinfo is None or value.utcoffset() != timedelta(0):
                raise ValueError("uninstall plan timestamps must be UTC")
        if self.expires_at != self.created_at + UNINSTALL_PLAN_TTL:
            raise ValueError("uninstall plan expiry must be exactly five minutes")
        expected = _digest(
            candidate_id=self.candidate_id,
            owner_digest=self.owner_digest,
            package_id=self.package_id,
            version=self.version,
            source=self.source,
            scope=self.scope,
            created_at=self.created_at,
            expires_at=self.expires_at,
        )
        if self.plan_digest != expected:
            raise ValueError("uninstall plan digest does not match its immutable content")
        return self


class UninstallPlanNotFound(LookupError):
    """The owner-scoped uninstall plan is unknown, expired, or invalid."""


class UninstallPlanCapacityError(RuntimeError):
    """The bounded active uninstall-plan registry is full."""


class SoftwareUninstallPlanStore:
    """Bounded process-local proposal registry; plans never authorize execution."""

    def __init__(self, *, clock=None, capacity: int = MAX_ACTIVE_UNINSTALL_PLANS) -> None:
        if type(capacity) is not int or not 1 <= capacity <= MAX_ACTIVE_UNINSTALL_PLANS:
            raise ValueError("uninstall plan capacity must be between 1 and 128")
        self._clock = clock or (lambda: datetime.now(UTC))
        self._capacity = capacity
        self._plans: dict[str, SoftwareUninstallPlan] = {}
        self._lock = threading.RLock()

    def create(self, candidate: InstalledPackage, *, owner_id: str) -> SoftwareUninstallPlan:
        if not isinstance(candidate, InstalledPackage):
            raise TypeError("uninstall plan requires a backend inventory candidate")
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("uninstall plan requires an authenticated owner")
        if candidate.evidence_status != "CONDITIONAL" or not candidate.uninstall_capable:
            raise ValueError("inventory candidate is not eligible for an uninstall proposal")
        if not candidate.version or not candidate.source:
            raise ValueError("uninstall requires an exact installed version and source")
        owner_digest = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()
        now = self._now()
        expires_at = now + UNINSTALL_PLAN_TTL
        values = {
            "candidate_id": candidate.candidate_id,
            "owner_digest": owner_digest,
            "package_id": candidate.package_id,
            "version": candidate.version,
            "source": candidate.source,
            "scope": candidate.scope,
            "created_at": now,
            "expires_at": expires_at,
        }
        plan = SoftwareUninstallPlan(plan_id=uuid4().hex, plan_digest=_digest(**values), **values)
        with self._lock:
            self._prune(now)
            if len(self._plans) >= self._capacity:
                raise UninstallPlanCapacityError("active uninstall plan capacity reached")
            self._plans[plan.plan_id] = plan
        return plan

    def get(self, plan_id: str, *, owner_id: str) -> SoftwareUninstallPlan:
        if not isinstance(plan_id, str) or len(plan_id) != 32:
            raise UninstallPlanNotFound("uninstall plan not found")
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise UninstallPlanNotFound("uninstall plan not found")
        owner_digest = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()
        now = self._now()
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None or plan.owner_digest != owner_digest or now >= plan.expires_at:
                self._plans.pop(plan_id, None)
                raise UninstallPlanNotFound("uninstall plan not found")
            try:
                SoftwareUninstallPlan.model_validate(plan.model_dump())
            except ValueError:
                self._plans.pop(plan_id, None)
                raise UninstallPlanNotFound("uninstall plan not found") from None
            return plan

    def _now(self) -> datetime:
        now = self._clock()
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != timedelta(0):
            raise RuntimeError("uninstall plan clock must return UTC-aware timestamps")
        return now

    def _prune(self, now: datetime) -> None:
        for key in [key for key, plan in self._plans.items() if now >= plan.expires_at]:
            self._plans.pop(key, None)


software_uninstall_plan_store = SoftwareUninstallPlanStore()
