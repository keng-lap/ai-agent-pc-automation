"""Contained execution for one exact, TOTP-approved WinGet uninstall."""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass

from agent_backend.platform_ports import SuspendedProcessContainment
from agent_backend.process_containment import ProcessContainmentError, WindowsJobObject
from agent_backend.software_uninstall_approval import SoftwareUninstallApprovalBinding
from agent_backend.winget_execution import _ProcessInformation, _StartupInfo, _winget_alias_path

_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x102
_WAIT_FAILED = 0xFFFFFFFF


class WinGetUninstallExecutionError(RuntimeError):
    """A contained uninstall could not be started or observed safely."""


@dataclass(frozen=True, slots=True)
class WinGetUninstallResult:
    exit_code: int | None
    timed_out: bool = False
    cancelled: bool = False


def execute_approved_winget_uninstall(
    binding: SoftwareUninstallApprovalBinding, *, timeout_seconds: int = 600, cancel_event=None
) -> WinGetUninstallResult:
    if os.name != "nt":
        raise WinGetUninstallExecutionError("WinGet uninstall is Windows-only")
    if not isinstance(binding, SoftwareUninstallApprovalBinding):
        raise TypeError("an immutable uninstall approval binding is required")
    if not binding.version or not binding.source:
        raise WinGetUninstallExecutionError("exact version and source are required")
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 900:
        raise ValueError("timeout_seconds must be between 1 and 900")

    executable = _winget_alias_path()
    arguments = [
        str(executable), "uninstall", "--id", binding.package_id, "--exact",
        "--version", binding.version, "--source", binding.source,
        "--silent", "--disable-interactivity", "--accept-source-agreements",
    ]
    if binding.scope is not None:
        arguments.extend(["--scope", binding.scope])
    command_line = subprocess.list2cmdline(arguments)
    startup = _StartupInfo()
    startup.cb = ctypes.sizeof(_StartupInfo)
    process_info = _ProcessInformation()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateProcessW
    create.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                       wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                       ctypes.POINTER(_StartupInfo), ctypes.POINTER(_ProcessInformation)]
    create.restype = wintypes.BOOL
    resume = kernel32.ResumeThread
    resume.argtypes = [wintypes.HANDLE]
    resume.restype = wintypes.DWORD
    wait = kernel32.WaitForSingleObject
    wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    wait.restype = wintypes.DWORD
    get_exit = kernel32.GetExitCodeProcess
    get_exit.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    get_exit.restype = wintypes.BOOL
    terminate = kernel32.TerminateProcess
    terminate.argtypes = [wintypes.HANDLE, wintypes.UINT]
    close = kernel32.CloseHandle
    close.argtypes = [wintypes.HANDLE]

    if not create(str(executable), ctypes.create_unicode_buffer(command_line), None, None,
                  False, _CREATE_SUSPENDED | _CREATE_NO_WINDOW, None, None,
                  ctypes.byref(startup), ctypes.byref(process_info)):
        raise WinGetUninstallExecutionError(
            f"WinGet process creation failed (Windows error {ctypes.get_last_error()})"
        )

    job: SuspendedProcessContainment | None = None
    completed = False
    try:
        job = WindowsJobObject()
        job.assign_suspended_process(int(process_info.hProcess))
        if cancel_event is not None and cancel_event.is_set():
            job.terminate(1)
            job.wait_for_empty()
            completed = True
            return WinGetUninstallResult(None, cancelled=True)
        if resume(process_info.hThread) == 0xFFFFFFFF:
            raise WinGetUninstallExecutionError("WinGet process could not be resumed")
        deadline = time.monotonic() + timeout_seconds
        while True:
            if cancel_event is not None and cancel_event.is_set():
                job.terminate(1)
                job.wait_for_empty()
                completed = True
                return WinGetUninstallResult(None, cancelled=True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                job.terminate(1)
                job.wait_for_empty()
                completed = True
                return WinGetUninstallResult(None, timed_out=True)
            status = wait(process_info.hProcess, min(250, max(1, int(remaining * 1000))))
            if status != _WAIT_TIMEOUT:
                break
        if status == _WAIT_FAILED or status != _WAIT_OBJECT_0:
            raise WinGetUninstallExecutionError("WinGet process wait failed")
        completed = True
        exit_code = wintypes.DWORD()
        if not get_exit(process_info.hProcess, ctypes.byref(exit_code)):
            raise WinGetUninstallExecutionError("WinGet exit status is unavailable")
        return WinGetUninstallResult(int(exit_code.value))
    except BaseException as exc:
        if not completed:
            if job is not None and job.is_open:
                try:
                    job.terminate(1)
                    job.wait_for_empty()
                except ProcessContainmentError:
                    pass
            terminate(process_info.hProcess, 1)
        if isinstance(exc, (OSError, ProcessContainmentError)):
            raise WinGetUninstallExecutionError("WinGet process containment failed") from exc
        raise
    finally:
        if job is not None:
            job.close()
        close(process_info.hThread)
        close(process_info.hProcess)
