"""Versioned, OS-neutral contracts for native platform providers.

These contracts describe provider capabilities; they do not grant permission,
authorize actions, or dispatch operating-system operations.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONTRACT_VERSION = "1.0"
_MAX_ARGUMENTS = 128
_MAX_ARGUMENT_LENGTH = 4096
_MAX_ENVIRONMENT_ENTRIES = 4
_MAX_ENVIRONMENT_VALUE_LENGTH = 4096
_MAX_PROCESS_OUTPUT_BYTES = 1_048_576
_ALLOWED_ENVIRONMENT_KEYS = frozenset({"LANG", "LC_ALL", "LC_CTYPE", "TZ"})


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


class PrivilegeState(StrEnum):
    PRIVILEGED = "PRIVILEGED"
    UNPRIVILEGED = "UNPRIVILEGED"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED = "UNSUPPORTED"


class PrivilegeStatus(BaseModel):
    """Typed, read-only privilege evidence; never an authorization grant."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    state: PrivilegeState
    provider: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    reason_code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    evidence: tuple[str, ...] = Field(default_factory=tuple, max_length=8)

    @field_validator("evidence")
    @classmethod
    def validate_evidence_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", item) for item in value):
            raise ValueError("privilege evidence must contain allowlisted reason codes")
        return value


class ProcessExecutionState(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class ProcessLaunchSpec(BaseModel):
    """Bounded request for one backend-allowlisted executable.

    executable_id and working_directory_id are registry keys, never filesystem
    paths. Providers must construct a fresh environment from the explicit
    allowlist and must not inherit the parent process environment wholesale.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    executable_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    arguments: tuple[str, ...] = Field(default_factory=tuple, max_length=_MAX_ARGUMENTS)
    environment: dict[str, str] = Field(default_factory=dict, max_length=_MAX_ENVIRONMENT_ENTRIES)
    working_directory_id: str | None = Field(
        default=None,
        pattern=r"^[a-z][a-z0-9_.-]{1,63}$",
    )
    timeout_seconds: float = Field(default=60.0, gt=0, le=3600)
    max_output_bytes: int = Field(default=65_536, gt=0, le=_MAX_PROCESS_OUTPUT_BYTES)

    @field_validator("arguments")
    @classmethod
    def validate_arguments(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any("\x00" in argument or len(argument) > _MAX_ARGUMENT_LENGTH for argument in value):
            raise ValueError("arguments must be NUL-free and no longer than 4096 characters")
        return value

    @field_validator("environment")
    @classmethod
    def validate_environment(cls, value: dict[str, str]) -> dict[str, str]:
        for key, item in value.items():
            if key not in _ALLOWED_ENVIRONMENT_KEYS:
                raise ValueError("environment key is not in the process environment allowlist")
            if (
                "\x00" in item
                or len(item) > _MAX_ENVIRONMENT_VALUE_LENGTH
                or any(ord(character) < 32 or ord(character) == 127 for character in item)
            ):
                raise ValueError("environment values must be bounded and contain no control characters")
        return value


class ProcessExecutionResult(BaseModel):
    """Bounded, already-redacted output from a completed process attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    state: ProcessExecutionState
    exit_code: int | None = None
    stdout: str = Field(default="", max_length=_MAX_PROCESS_OUTPUT_BYTES)
    stderr: str = Field(default="", max_length=_MAX_PROCESS_OUTPUT_BYTES)
    output_truncated: bool = False
    redaction_applied: Literal[True]
    duration_ms: int = Field(ge=0)

    @field_validator("stdout", "stderr")
    @classmethod
    def validate_output_byte_limit(cls, value: str) -> str:
        if len(value.encode("utf-8")) > _MAX_PROCESS_OUTPUT_BYTES:
            raise ValueError("process output exceeds the global UTF-8 byte limit")
        return value


class CancellationSignal(Protocol):
    """Minimal cancellation interface; implementations may wrap threading.Event."""

    def is_set(self) -> bool: ...


class SecureStateStorage(Protocol):
    def read(self, key: str) -> bytes | None: ...
    def write(self, key: str, value: bytes) -> None: ...
    def delete(self, key: str) -> None: ...


class SecretProtector(Protocol):
    def protect(self, plaintext: bytes, *, purpose: str) -> bytes: ...
    def unprotect(self, ciphertext: bytes, *, purpose: str) -> bytes: ...


class ProcessSupervisor(Protocol):
    @property
    def capability_status(self) -> CapabilityStatus: ...

    def run(
        self,
        request: ProcessLaunchSpec,
        *,
        cancellation: CancellationSignal | None = None,
    ) -> ProcessExecutionResult: ...


@runtime_checkable
class SuspendedProcessContainment(Protocol):
    """Containment contract preserving suspended-create → assign → resume ordering.

    The caller creates the process suspended and must not resume it until
    assign_suspended_process returns successfully. This is deliberately
    distinct from ProcessSupervisor, which expresses a bounded execution request.
    """

    @property
    def is_open(self) -> bool: ...
    def assign_suspended_process(self, process_handle: int) -> None: ...
    def terminate(self, exit_code: int = 1) -> None: ...
    def wait_for_empty(self, timeout_ms: int = 10_000) -> None: ...
    def close(self) -> None: ...


class PrivilegeInspector(Protocol):
    def current_privilege(self) -> PrivilegeStatus: ...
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
