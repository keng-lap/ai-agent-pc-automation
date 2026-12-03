"""Allowlisted descriptions for known WinGet uninstall HRESULTs."""

from __future__ import annotations

from types import MappingProxyType

# Microsoft WinGet CLI return-code reference: 0x8A150030.
_WINGET_UNINSTALL_ERRORS = MappingProxyType({
    0x8A150030: {
        "winget_error_hresult": "0x8A150030",
        "winget_error_name": "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED",
        "winget_error_description": (
            "WinGet failed while running the package uninstall command."
        ),
    },
})


def describe_winget_exit_code(exit_code: int | None) -> dict[str, str] | None:
    """Return fixed metadata only for a specifically recognized WinGet HRESULT."""
    if type(exit_code) is not int or not 0 <= exit_code <= 0xFFFFFFFF:
        return None
    description = _WINGET_UNINSTALL_ERRORS.get(exit_code)
    return dict(description) if description is not None else None
