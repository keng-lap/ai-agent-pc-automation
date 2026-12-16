"""Runtime privilege guard for the local Backend / Agent process.

The Backend and in-process Agent must remain non-elevated. A platform without
an implemented native inspector is UNSUPPORTED, never implicitly unprivileged.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from .platform_ports import PrivilegeState, PrivilegeStatus


class BackendPrivilegeError(RuntimeError):
    """The Backend cannot prove that its effective process token is non-elevated."""


_TOKEN_QUERY = 0x0008
_TOKEN_ELEVATION = 20


class _TokenElevation(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


def is_current_process_elevated() -> bool:
    """Return the effective Windows TokenElevation flag.

    This Windows-specific helper refuses to infer privilege state on other
    operating systems. Native providers must supply their own inspection.
    """
    if os.name != "nt":
        raise BackendPrivilegeError(
            "Native privilege inspection is unsupported on this platform."
        )

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    open_process_token = advapi32.OpenProcessToken
    open_process_token.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    open_process_token.restype = wintypes.BOOL

    get_token_information = advapi32.GetTokenInformation
    get_token_information.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    get_token_information.restype = wintypes.BOOL

    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    token = wintypes.HANDLE()
    if not open_process_token(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise BackendPrivilegeError(
            f"Backend process token could not be opened (Windows error {ctypes.get_last_error()})"
        )

    try:
        elevation = _TokenElevation()
        returned = wintypes.DWORD()
        if not get_token_information(
            token,
            _TOKEN_ELEVATION,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(returned),
        ):
            raise BackendPrivilegeError(
                "Backend elevation state could not be verified "
                f"(Windows error {ctypes.get_last_error()})"
            )
        if returned.value < ctypes.sizeof(elevation):
            raise BackendPrivilegeError(
                "Windows returned an incomplete process-token elevation record"
            )
        return bool(elevation.TokenIsElevated)
    finally:
        if not close_handle(token):
            raise BackendPrivilegeError(
                "Backend process token handle could not be closed "
                f"(Windows error {ctypes.get_last_error()})"
            )


class WindowsPrivilegeInspector:
    """Expose the existing effective-token check through the platform port.

    This adapter reports observation only. It never requests or performs
    elevation; the backend process is required to remain non-elevated.
    """

    def current_privilege(self) -> PrivilegeStatus:
        if os.name != "nt":
            return PrivilegeStatus(
                state=PrivilegeState.UNSUPPORTED,
                provider="windows-token",
                reason_code="WINDOWS_PROVIDER_UNAVAILABLE",
            )
        try:
            elevated = is_current_process_elevated()
        except BackendPrivilegeError:
            return PrivilegeStatus(
                state=PrivilegeState.UNKNOWN,
                provider="windows-token",
                reason_code="TOKEN_INSPECTION_FAILED",
            )
        return PrivilegeStatus(
            state=PrivilegeState.PRIVILEGED if elevated else PrivilegeState.UNPRIVILEGED,
            provider="windows-token",
            reason_code="TOKEN_ELEVATED" if elevated else "TOKEN_NOT_ELEVATED",
            evidence=("TOKEN_ELEVATION",),
        )

    @staticmethod
    def can_request_elevation() -> bool:
        """The backend has no supported elevation-request path."""
        return False


def enforce_backend_not_elevated() -> None:
    """Fail startup unless native inspection proves an unprivileged process."""
    status = WindowsPrivilegeInspector().current_privilege()
    if status.state is not PrivilegeState.UNPRIVILEGED:
        raise BackendPrivilegeError(
            "Backend/Agent startup requires verified UNPRIVILEGED state; "
            f"observed {status.state.value}."
        )
