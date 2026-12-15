"""Versioned, OS-neutral contracts for native platform providers.

These contracts describe provider capabilities; they do not grant permission,
authorize actions, or dispatch operating-system operations.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


CONTRACT_VERSION = "1.0"


class PlatformId(StrEnum):
    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"


class CapabilityState(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    NEEDS_PERMISSION = "NEEDS_PERMISSION"
    DEGRADED = "DEGRADED"
    UNKNOWN = "UNKNOWN"


class CapabilityReason(BaseModel):
    """Stable machine-readable reason; details must not contain secrets."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    message: str = Field(min_length=1, max_length=240)


class CapabilityStatus(BaseModel):
    """Read-only observation of one named platform capability."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    state: CapabilityState
    reason: CapabilityReason | None = None
    provider: str = Field(min_length=1, max_length=100)
    provider_version: str | None = Field(default=None, max_length=64)


class CapabilitySnapshot(BaseModel):
    """Versioned point-in-time capability inventory for one host."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    contract_version: str = Field(pattern=r"^1\.0$")
    platform: PlatformId
    capabilities: dict[str, CapabilityStatus] = Field(min_length=1)
    observed_at: str = Field(min_length=1, max_length=40)


class PortUnavailableError(RuntimeError):
    """A native provider cannot safely perform the requested operation."""


class SecureStateStorage(Protocol):
    def read(self, key: str) -> bytes | None: ...
    def write(self, key: str, value: bytes) -> None: ...
    def delete(self, key: str) -> None: ...


class SecretProtector(Protocol):
    def protect(self, plaintext: bytes, *, purpose: str) -> bytes: ...
    def unprotect(self, ciphertext: bytes, *, purpose: str) -> bytes: ...


class ProcessSupervisor(Protocol):
    def start(\n        self,\n        executable: str,\n        arguments: tuple[str, ...],\n        *,\n        working_directory: str | None = None,\n    ) -> str: ...
    def terminate(self, process_id: str) -> None: ...
    def inspect(self, process_id: str) -> str: ...


class PrivilegeInspector(Protocol):
    def current_privilege(self) -> str: ...
    def can_request_elevation(self) -> bool: ...


class SoftwareInstaller(Protocol):
    def install(self, approved_artifact_id: str) -> str: ...
    def uninstall(self, approved_installation_id: str) -> str: ...


class DesktopLifecycle(Protocol):
    def request_shutdown(self) -> None: ...
    def request_restart(self) -> None: ...


class Updater(Protocol):
    def check(self) -> str: ...
    def stage(self, approved_update_id: str) -> str: ...


class Notification(Protocol):
    def notify(self, title: str, message: str) -> None: ...


@runtime_checkable
class CapabilityDiscovery(Protocol):
    """Read-only discovery; implementations must never prompt or mutate state."""

    def discover(self) -> CapabilitySnapshot: ...
