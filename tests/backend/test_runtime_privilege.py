import os

import pytest

from agent_backend import runtime_privilege


def test_non_windows_process_is_not_treated_as_windows_elevated(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "posix")
    assert runtime_privilege.is_current_process_elevated() is False


def test_backend_startup_rejects_elevated_process(monkeypatch):
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: True)

    with pytest.raises(
        runtime_privilege.BackendPrivilegeError,
        match="Backend/Agent must run unelevated",
    ):
        runtime_privilege.enforce_backend_not_elevated()


def test_backend_startup_allows_non_elevated_process(monkeypatch):
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: False)

    runtime_privilege.enforce_backend_not_elevated()


def test_backend_startup_fails_closed_when_token_cannot_be_verified(monkeypatch):
    def fail_token_query():
        raise runtime_privilege.BackendPrivilegeError("token query failed")

    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", fail_token_query)

    with pytest.raises(runtime_privilege.BackendPrivilegeError, match="token query failed"):
        runtime_privilege.enforce_backend_not_elevated()


@pytest.mark.skipif(os.name != "nt", reason="Windows process token APIs are required")
def test_windows_process_token_query_matches_enforcement_behavior():
    # GitHub-hosted Windows runners may themselves be elevated. Verify that
    # the real token query and guard agree instead of assuming runner policy.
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

    assert inspector.current_privilege() == "NOT_ELEVATED"
    assert inspector.can_request_elevation() is False


def test_windows_privilege_inspector_reports_elevated_token(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")
    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", lambda: True)

    inspector = runtime_privilege.WindowsPrivilegeInspector()

    assert inspector.current_privilege() == "ELEVATED"
    assert inspector.can_request_elevation() is False


def test_windows_privilege_inspector_fails_closed_off_windows(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "posix")
    inspector = runtime_privilege.WindowsPrivilegeInspector()

    with pytest.raises(
        runtime_privilege.BackendPrivilegeError,
        match="unavailable on this platform",
    ):
        inspector.current_privilege()


def test_windows_privilege_inspector_propagates_unknown_token_state(monkeypatch):
    monkeypatch.setattr(runtime_privilege.os, "name", "nt")

    def fail_token_query():
        raise runtime_privilege.BackendPrivilegeError("token query failed")

    monkeypatch.setattr(runtime_privilege, "is_current_process_elevated", fail_token_query)
    inspector = runtime_privilege.WindowsPrivilegeInspector()

    with pytest.raises(runtime_privilege.BackendPrivilegeError, match="token query failed"):
        inspector.current_privilege()
