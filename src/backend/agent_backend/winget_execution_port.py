"""Approved-binding WinGet execution port and Windows compatibility adapter.

The port accepts immutable backend approval bindings, never opaque client/model
IDs or command strings. The Windows adapter delegates to the existing bounded
execution functions without changing installer arguments or approval checks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from agent_backend.software_approval import InstallApprovalBinding
from agent_backend.software_uninstall_approval import SoftwareUninstallApprovalBinding
from agent_backend.winget_adapter import PreparedWinGetInstall
from agent_backend.winget_execution import (
    WinGetExecutionResult,
    execute_approved_winget_install,
)
from agent_backend.winget_uninstall_execution import WinGetUninstallResult


class CancellationSignal(Protocol):
    def is_set(self) -> bool: ...


@runtime_checkable
class ApprovedWinGetExecutionPort(Protocol):
    """Typed execution boundary; approval binding is resolved before this port."""

    def install(
        self,
        binding: InstallApprovalBinding,
        prepared: PreparedWinGetInstall,
        *,
        work_root: Path,
        timeout_seconds: int = 900,
        cancel_event: CancellationSignal | None = None,
    ) -> WinGetExecutionResult: ...

    def uninstall(
        self,
        binding: SoftwareUninstallApprovalBinding,
        *,
        timeout_seconds: int = 600,
        cancel_event: CancellationSignal | None = None,
    ) -> WinGetUninstallResult: ...


class WindowsWinGetExecutionAdapter:
    """Windows provider that preserves existing approved WinGet execution."""

    def install(
        self,
        binding: InstallApprovalBinding,
        prepared: PreparedWinGetInstall,
        *,
        work_root: Path,
        timeout_seconds: int = 900,
        cancel_event: CancellationSignal | None = None,
    ) -> WinGetExecutionResult:
        return execute_approved_winget_install(
            binding,
            prepared,
            work_root=work_root,
            timeout_seconds=timeout_seconds,
            cancel_event=cancel_event,
        )

    def uninstall(
        self,
        binding: SoftwareUninstallApprovalBinding,
        *,
        timeout_seconds: int = 600,
        cancel_event: CancellationSignal | None = None,
    ) -> WinGetUninstallResult:
        from agent_backend.winget_uninstall_execution import (
            execute_approved_winget_uninstall,
        )

        return execute_approved_winget_uninstall(
            binding,
            timeout_seconds=timeout_seconds,
            cancel_event=cancel_event,
        )
