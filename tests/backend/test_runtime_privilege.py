import os

import pytest

from agent_backend import runtime_privilege
from agent_backend.platform_ports import PrivilegeState, PrivilegeStatus


def test_non_windows_process_privilege_helper_refuses_to_infer_unprivileged(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "posix")

    with pytest.raises(
        runtime_privilege.BackendPrivilegeError,
        match="unsupported on this platform",
    ):
        runtime_privilege.is_current_process_elevated()


def test_backend_startup_rejects_elevated_process(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: True)

    with pytest.raises(
        runtime_privilege.BackendPrivilegeError,
        match="requires verified UNPRIVILEGED state",
    ):
        runtime_privilege.enforce_backend_not_elevated()


def test_backend_startup_allows_verified_non_elevated_process(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: False)

    runtime_privilege.enforce_backend_not_elevated()


def test_backend_startup_fails_closed_when_token_cannot_be_verified(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")

    def fail_token_query():
        raise runtime_privilege.BackendPrivilegeError("token query failed")

    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", fail_token_query)

    with pytest.raises(
        runtime_privilege.BackendPrivilegeError,
        match="observed UNKNOWN",
    ):
        runtime_privilege.enforce_backend_not_elevated()


def test_backend_startup_fails_closed_when_platform_provider_is_unsupported(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "posix")

    with pytest.raises(
        runtime_privilege.BackendPrivilegeError,
        match="observed UNSUPPORTED",
    ):
        runtime_privilege.enforce_backend_not_elevated()


@pytest.mark.skipif(os.name != "nt", reason="Windows process token APIs are required")
def test_windows_process_token_query_matches_enforcement_behavior():
    elevated = runtime_privilege.is_current_process_elevated()
    assert isinstance(elevated, bool)
    if elevated:
        with pytest.raises(runtime_privilege.BackendPrivilegeError):
            runtime_privilege.enforce_backend_not_elevated()
    else:
        runtime_privilege.enforce_backend_not_elevated()


def test_backend_app_checks_privilege_before_starting_worker(monkeypatch):
    from agent_backend import main

    def reject_elevated_startup():
        raise runtime_privilege.BackendPrivilegeError("elevated startup rejected")

    monkeypatch.setattr(main, "enforce_backend_not_elevated", reject_elevated_startup)
    application = main.create_app(settings=main.settings, auth_services=object())

    with pytest.raises(runtime_privilege.BackendPrivilegeError, match="elevated startup rejected"):
        application.router.on_startup[0]()


def test_windows_privilege_inspector_reports_explicit_token_state(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: False)

    inspector = runtime_privilege.WindowsPrivilegeInspector()
    status = inspector.current_privilege()

    assert status.state is PrivilegeState.UNPRIVILEGED
    assert status.provider == "windows-token"
    assert status.reason_code == "TOKEN_NOT_ELEVATED"
    assert status.evidence == ("TOKEN_ELEVATION",)
    assert inspector.can_request_elevation() is False


def test_windows_privilege_inspector_reports_elevated_token(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: True)

    inspector = runtime_privilege.WindowsPrivilegeInspector()
    status = inspector.current_privilege()

    assert status.state is PrivilegeState.PRIVILEGED
    assert status.reason_code == "TOKEN_ELEVATED"
    assert inspector.can_request_elevation() is False


def test_windows_privilege_inspector_reports_unsupported_off_windows(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "posix")
    inspector = runtime_privilege.WindowsPrivilegeInspector()

    status = inspector.current_privilege()

    assert status.state is PrivilegeState.UNSUPPORTED
    assert status.reason_code == "WINDOWS_PROVIDER_UNAVAILABLE"


def test_windows_privilege_inspector_maps_token_failure_to_unknown(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")

    def fail_token_query():
        raise runtime_privilege.BackendPrivilegeError("token query failed")

    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", fail_token_query)
    inspector = runtime_privilege.WindowsPrivilegeInspector()

    status = inspector.current_privilege()

    assert status.state is PrivilegeState.UNKNOWN
    assert status.reason_code == "TOKEN_INSPECTION_FAILED"
