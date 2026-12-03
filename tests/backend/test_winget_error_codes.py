from agent_backend.winget_error_codes import describe_winget_exit_code


def test_known_winget_uninstall_hresult_has_fixed_safe_description():
    assert describe_winget_exit_code(0x8A150030) == {
        "winget_error_hresult": "0x8A150030",
        "winget_error_name": "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED",
        "winget_error_description": (
            "WinGet failed while running the package uninstall command."
        ),
    }


def test_unknown_or_invalid_exit_codes_are_not_guessed():
    assert describe_winget_exit_code(1603) is None
    assert describe_winget_exit_code(None) is None
    assert describe_winget_exit_code(-1) is None
    assert describe_winget_exit_code(0x100000000) is None
    assert describe_winget_exit_code(True) is None
