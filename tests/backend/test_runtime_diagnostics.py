import json
import logging
from uuid import UUID

from agent_backend import runtime_diagnostics as diagnostics


def test_diagnostics_default_to_off_and_can_toggle_without_restart():
    diagnostics.set_enabled(False)

    assert diagnostics.is_enabled() is False
    assert diagnostics.set_enabled(True) is True
    assert diagnostics.is_enabled() is True
    assert diagnostics.set_enabled(False) is False
    assert diagnostics.is_enabled() is False


def test_correlation_id_accepts_valid_uuid_and_replaces_invalid_value():
    expected = "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21"

    assert diagnostics.correlation_id(expected) == str(UUID(expected))
    assert diagnostics.correlation_id("not-a-uuid") != "not-a-uuid"


def test_detailed_events_are_suppressed_when_diagnostics_are_off(caplog):
    diagnostics.set_enabled(False)

    with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
        diagnostics.emit_event(
            event_code="TEST_EVENT",
            component="backend",
            stage="test",
            correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        )

    assert not caplog.records


def test_enabled_events_are_structured_and_exclude_sensitive_fields(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="TEST_EVENT",
                component="backend",
                stage="manifest",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "status_code": 503,
                    "authorization": "Bearer secret",
                    "totp_code": "123456",
                    "request_body": "must-not-be-recorded",
                },
            )

        payload = json.loads(caplog.records[-1].message)
        assert payload["event_code"] == "TEST_EVENT"
        assert payload["stage"] == "manifest"
        assert payload["fields"] == {"status_code": 503}
        assert "secret" not in caplog.records[-1].message
        assert "123456" not in caplog.records[-1].message
        assert "must-not-be-recorded" not in caplog.records[-1].message
    finally:
        diagnostics.set_enabled(False)


def test_publisher_and_installer_verification_events_use_strict_allowlisted_fields(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="PUBLISHER_NOT_CHECKED",
                component="publisher",
                stage="publisher_verification",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "check_scope": "official_release_metadata",
                    "reason_code": "publisher_url_unsupported",
                    "publisher_url": "https://private.example/",
                    "signer_subject": "CN=Private Publisher",
                    "certificate_sha256": "a" * 64,
                },
            )
            publisher_event = json.loads(caplog.records[-1].message)
            diagnostics.emit_event(
                event_code="INSTALLER_VERIFICATION_COMPLETED",
                component="install",
                stage="pre_approval_verification",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "manifest_sha256_verified": True,
                    "authenticode_chain_verified": True,
                    "publisher_identity_matched": True,
                    "signer_fingerprint_bound": True,
                    "installer_sha256": "b" * 64,
                    "signer_subject": "CN=Private Publisher",
                },
            )
            installer_event = json.loads(caplog.records[-1].message)

        assert publisher_event["fields"] == {
            "check_scope": "official_release_metadata",
            "reason_code": "publisher_url_unsupported",
        }
        assert installer_event["fields"] == {
            "manifest_sha256_verified": True,
            "authenticode_chain_verified": True,
            "publisher_identity_matched": True,
            "signer_fingerprint_bound": True,
        }
        assert "private.example" not in caplog.text
        assert "Private Publisher" not in caplog.text
        assert "b" * 64 not in caplog.text
    finally:
        diagnostics.set_enabled(False)


def test_diagnostics_control_api_changes_mode_immediately(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agent_backend import diagnostics_api
    from agent_backend.auth_api import require_session

    monkeypatch.setattr(diagnostics_api, "store_available", lambda: True)
    monkeypatch.setattr(diagnostics_api, "start_publish", lambda reason="manual": {})
    diagnostics.set_enabled(False)
    app = FastAPI()
    app.include_router(diagnostics_api.router)
    app.dependency_overrides[require_session] = lambda: object()
    client = TestClient(app)

    assert client.get("/api/diagnostics").json() == {"enabled": False, "storage_available": True}
    enabled = client.put("/api/diagnostics", json={"enabled": True})
    assert enabled.status_code == 200
    assert enabled.json() == {"enabled": True, "storage_available": True}
    assert client.get("/api/diagnostics").json() == {"enabled": True, "storage_available": True}

    disabled = client.put("/api/diagnostics", json={"enabled": False})
    assert disabled.status_code == 200
    assert disabled.json() == {"enabled": False, "storage_available": True}
    assert client.get("/api/diagnostics").json() == {"enabled": False, "storage_available": True}


def test_browser_event_api_is_disabled_by_default_and_accepts_allowlisted_events(caplog):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from agent_backend.auth_api import require_session
    from agent_backend.diagnostics_api import router

    diagnostics.set_enabled(False)
    app = FastAPI()

    @app.middleware("http")
    async def add_correlation(request: Request, call_next):
        request.state.correlation_id = "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21"
        return await call_next(request)

    app.include_router(router)
    app.dependency_overrides[require_session] = lambda: object()
    client = TestClient(app)

    disabled = client.post(
        "/api/diagnostics/browser-events",
        json={"event_code": "BROWSER_API_FAILURE", "component": "api", "status_code": 503},
    )
    assert disabled.status_code == 409

    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.ERROR, logger="agent_backend.runtime_diagnostics"):
            response = client.post(
                "/api/diagnostics/browser-events",
                json={
                    "event_code": "BROWSER_UNCAUGHT_ERROR",
                    "component": "browser",
                    "error_type": "TypeError",
                    "stack": "120:8|124:12",
                },
            )
        assert response.status_code == 200
        assert response.json() == {"recorded": True}
        event = json.loads(caplog.records[-1].message)
        assert event["correlation_id"] == "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21"
        assert event["event_code"] == "BROWSER_UNCAUGHT_ERROR"
        assert event["fields"] == {"error_type": "TypeError", "stack": "120:8|124:12"}
    finally:
        diagnostics.set_enabled(False)


def test_exception_events_include_safe_stack_without_exception_message(caplog):
    diagnostics.set_enabled(True)
    try:
        try:
            raise ValueError("private message containing a secret")
        except ValueError as error:
            with caplog.at_level(logging.ERROR, logger="agent_backend.runtime_diagnostics"):
                diagnostics.emit_exception(
                    event_code="TEST_EXCEPTION",
                    component="backend",
                    stage="test",
                    correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                    error=error,
                )

        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"]["exception_type"] == "ValueError"
        assert "test_exception_events_include_safe_stack" in payload["fields"]["stack"]
        assert "private message" not in caplog.records[-1].message
    finally:
        diagnostics.set_enabled(False)


def test_diagnostics_store_persists_and_exports_bounded_structured_events(tmp_path):
    from datetime import UTC, datetime

    store = diagnostics.RuntimeDiagnosticsStore(tmp_path / "diagnostics" / "runtime.sqlite3")
    try:
        event = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": "ERROR",
            "event_code": "MANIFEST_SOURCE_UNAVAILABLE_OR_INVALID",
            "component": "manifest",
            "stage": "manifest_validation",
            "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
            "fields": {"status_code": 503},
        }
        store.append(event)
        assert store.export_recent() == [event]
    finally:
        store.close()


def test_diagnostics_export_returns_ndjson_without_enabling_collection(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agent_backend import diagnostics_api
    from agent_backend.auth_api import require_session

    sample = [{
        "timestamp": "2026-11-24T00:00:00+00:00",
        "severity": "ERROR",
        "event_code": "MANIFEST_SOURCE_UNAVAILABLE_OR_INVALID",
        "component": "manifest",
        "stage": "manifest_validation",
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "fields": {"status_code": 503},
    }]
    monkeypatch.setattr(diagnostics_api, "export_recent_events", lambda limit: sample)
    monkeypatch.setattr(diagnostics_api, "store_available", lambda: True)
    app = FastAPI()
    app.include_router(diagnostics_api.router)
    app.dependency_overrides[require_session] = lambda: object()
    response = TestClient(app).get("/api/diagnostics/export?limit=1")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert response.text.count("MANIFEST_SOURCE_UNAVAILABLE_OR_INVALID") == 1
    assert '"status_code":503' in response.text


def test_diagnostics_cannot_be_enabled_without_persistent_storage(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agent_backend import diagnostics_api
    from agent_backend.auth_api import require_session

    monkeypatch.setattr(diagnostics_api, "store_available", lambda: False)
    diagnostics.set_enabled(False)
    app = FastAPI()
    app.include_router(diagnostics_api.router)
    app.dependency_overrides[require_session] = lambda: object()

    response = TestClient(app).put("/api/diagnostics", json={"enabled": True})

    assert response.status_code == 503
    assert diagnostics.is_enabled() is False


def test_browser_event_api_rejects_raw_stack_paths_and_messages():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agent_backend.auth_api import require_session
    from agent_backend.diagnostics_api import router

    diagnostics.set_enabled(True)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_session] = lambda: object()
    response = TestClient(app).post(
        "/api/diagnostics/browser-events",
        json={
            "event_code": "BROWSER_UNCAUGHT_ERROR",
            "component": "browser",
            "error_type": "TypeError",
            "stack": "https://example.test/main.js?token=secret",
        },
    )
    diagnostics.set_enabled(False)

    assert response.status_code == 422



def test_disabling_diagnostics_starts_async_log_publish(monkeypatch):
    from agent_backend import diagnostics_api

    calls = []
    monkeypatch.setattr(diagnostics_api, "store_available", lambda: True)
    monkeypatch.setattr(
        diagnostics_api,
        "start_publish",
        lambda reason: calls.append(reason) or {"status": "running"},
    )
    diagnostics.set_enabled(True)

    response = diagnostics_api.update_diagnostics_mode(
        diagnostics_api.DiagnosticsModeRequest(enabled=False)
    )

    assert response == {"enabled": False, "storage_available": True}
    assert calls == ["diagnostics_disabled"]
    assert diagnostics.is_enabled() is False

def test_version_choices_are_retained_as_bounded_safe_diagnostic_field(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="MANIFEST_VERSION_REQUIRED",
                component="manifest",
                stage="manifest_validation",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "available_version_count": 3,
                    "available_versions": ["26.1.0", "26.2.5"],
                    "manifest_versions": ["7.3.5", "26.1.0", "26.2.5"],
                    "selectable_versions": ["26.1.0", "26.2.5"],
                    "official_versions": ["26.1.0", "26.2.5"],
                    "latest_available_version": "26.2.5",
                    "selected_version": None,
                    "authorization": "must-not-appear",
                },
            )

        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"]["available_versions"] == ["26.1.0", "26.2.5"]
        assert payload["fields"]["manifest_versions"] == ["7.3.5", "26.1.0", "26.2.5"]
        assert payload["fields"]["selectable_versions"] == ["26.1.0", "26.2.5"]
        assert payload["fields"]["latest_available_version"] == "26.2.5"
        assert payload["fields"]["official_versions"] == ["26.1.0", "26.2.5"]
        assert "authorization" not in payload["fields"]
    finally:
        diagnostics.set_enabled(False)


def test_version_choices_over_limit_are_not_recorded(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="MANIFEST_VERSION_REQUIRED",
                component="manifest",
                stage="manifest_validation",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "available_versions": [f"{index}.0.0" for index in range(21)]
                },
            )

        payload = json.loads(caplog.records[-1].message)
        assert "available_versions" not in payload["fields"]
    finally:
        diagnostics.set_enabled(False)


def test_multisource_diagnostics_allowlist_keeps_query_source_and_failure_reason(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="MULTI_SOURCE_DISCOVERY_COMPLETED",
                component="software_discovery",
                stage="multi_source_lookup",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "query": "Visual Studio Code",
                    "status": "NO_CANDIDATES",
                    "candidate_count": 0,
                    "primary_source": "microsoft-winget-source2",
                    "fallback_source": "scoop+npm",
                    "fallback_attempted": True,
                    "no_candidates_reason": "secondary_sources_unavailable",
                    "duration_ms": 24,
                    "api_key": "must-not-appear",
                    "raw_response": "must-not-appear",
                },
            )

        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"] == {
            "query": "Visual Studio Code",
            "status": "NO_CANDIDATES",
            "candidate_count": 0,
            "primary_source": "microsoft-winget-source2",
            "fallback_source": "scoop+npm",
            "fallback_attempted": True,
            "no_candidates_reason": "secondary_sources_unavailable",
            "duration_ms": 24,
        }
    finally:
        diagnostics.set_enabled(False)


def test_manifest_diagnostics_reject_untrusted_urls_and_bound_candidate_fields(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="MANIFEST_CANDIDATE",
                component="manifest",
                stage="candidate_metadata",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "package_id": "Vendor.Editor",
                    "source_id": "Vendor.Editor",
                    "candidate_name": "Editor",
                    "candidate_version": "3.2.1",
                    "architecture": "x64",
                    "scope": "user",
                    "source": "microsoft-winget-pkgs",
                    "source_url": "https://attacker.example/path",
                    "manifest_url": "https://github.com/microsoft/winget-pkgs/tree/abc/path",
                    "release_url": "https://github.com/vendor/editor/releases/tag/3.2.1",
                    "version_source": "official_developer_release",
                    "installer_evidence_source": "official_developer_release",
                    "publisher_verification": "VERIFIED",
                    "extra": "must-not-appear",
                },
            )

        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"]["manifest_url"].startswith("https://github.com/")
        assert payload["fields"]["release_url"].endswith("/releases/tag/3.2.1")
        assert "source_url" not in payload["fields"]
        assert "extra" not in payload["fields"]
    finally:
        diagnostics.set_enabled(False)

def test_export_sanitizer_includes_only_bounded_version_options():
    import runpy
    from pathlib import Path

    exporter = Path(__file__).resolve().parents[2] / "scripts" / "export-runtime-diagnostics.py"
    sanitize_event = runpy.run_path(str(exporter))["sanitize_event"]
    event = {
        "timestamp": "2026-11-25T00:00:00+00:00",
        "severity": "INFO",
        "event_code": "MANIFEST_VERSION_REQUIRED",
        "component": "manifest",
        "stage": "manifest_validation",
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "workflow_id": "11111111-2222-4333-8444-555555555555",
        "fields": {
            "plan_id": "1" * 32,
            "reservation_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "scope": "user",
            "state": "SUCCEEDED",
            "result_code": "PACKAGE_VERSION_VERIFIED",
            "exit_code": 0,
            "timed_out": False,
            "cancelled": False,
            "result": "verified",
            "available_version_count": 2,
            "official_version_count": 1,
            "available_versions": ["26.2.5"],
            "manifest_versions": ["7.3.5", "26.2.5"],
            "selectable_version_count": 1,
            "selectable_versions": ["26.2.5"],
            "manifest_version_count": 2,
            "official_versions": ["26.2.5"],
            "latest_available_version": "26.2.5",
            "selected_version": "26.2.5",
            "failure_code": "candidate_evidence_mismatch",
            "failure_reason": "Selected manifest candidate failed exact evidence checks.",
            "mismatch_fields": "silent_install_strategy",
            "installer_type": "exe",
            "authorization": "secret",
            "unbounded_versions": ["must-not-export"],
        },
    }

    sanitized = sanitize_event(event)

    assert sanitized["workflow_id"] == "11111111-2222-4333-8444-555555555555"
    assert sanitized["fields"] == {
        "plan_id": "1" * 32,
        "reservation_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
        "scope": "user",
        "state": "SUCCEEDED",
        "result_code": "PACKAGE_VERSION_VERIFIED",
        "exit_code": 0,
        "timed_out": False,
        "cancelled": False,
        "result": "verified",
        "available_version_count": 2,
        "available_versions": ["26.2.5"],
        "manifest_versions": ["7.3.5", "26.2.5"],
        "selectable_version_count": 1,
        "selectable_versions": ["26.2.5"],
        "manifest_version_count": 2,
        "official_version_count": 1,
        "official_versions": ["26.2.5"],
        "latest_available_version": "26.2.5",
        "selected_version": "26.2.5",
        "failure_code": "candidate_evidence_mismatch",
        "failure_reason": "Selected manifest candidate failed exact evidence checks.",
        "mismatch_fields": "silent_install_strategy",
        "installer_type": "exe",
    }


def test_export_sanitizer_allows_bounded_discovery_diagnostics_only():
    import runpy
    from pathlib import Path

    exporter = Path(__file__).resolve().parents[2] / "scripts" / "export-runtime-diagnostics.py"
    sanitize_event = runpy.run_path(str(exporter))["sanitize_event"]
    event = {
        "timestamp": "2026-11-25T00:00:00+00:00",
        "severity": "INFO",
        "event_code": "MULTI_SOURCE_CANDIDATE",
        "component": "software_discovery",
        "stage": "candidate_metadata",
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "workflow_id": "11111111-2222-4333-8444-555555555555",
        "fields": {
            "query": "Visual Studio Code",
            "source": "scoop",
            "source_id": "vscode",
            "candidate_name": "Visual Studio Code",
            "candidate_version": "1.2.3",
            "source_url": "https://github.com/ScoopInstaller/Main/blob/master/bucket/vscode.json",
            "authorization": "secret",
            "unbounded_payload": {"credential": "secret"},
        },
    }

    sanitized = sanitize_event(event)

    assert sanitized["fields"] == {
        "query": "Visual Studio Code",
        "source": "scoop",
        "source_id": "vscode",
        "candidate_name": "Visual Studio Code",
        "candidate_version": "1.2.3",
        "source_url": "https://github.com/ScoopInstaller/Main/blob/master/bucket/vscode.json",
    }



def test_capture_session_id_changes_on_each_diagnostics_enable():
    diagnostics.set_enabled(False)
    diagnostics.set_enabled(True)
    first_session = diagnostics.current_capture_session_id()
    diagnostics.set_enabled(False)
    diagnostics.set_enabled(True)
    second_session = diagnostics.current_capture_session_id()
    diagnostics.set_enabled(False)

    assert first_session is not None
    assert second_session is not None
    assert first_session != second_session


def test_export_recent_events_filters_to_requested_capture_session(monkeypatch):
    class FakeStore:
        def export_recent(self, limit):
            return [
                {"capture_session_id": "old-session", "event_code": "OLD"},
                {"capture_session_id": "current-session", "event_code": "CURRENT"},
            ]

    monkeypatch.setattr(diagnostics, "_store", FakeStore())

    assert diagnostics.export_recent_events(session_id="current-session") == [
        {"capture_session_id": "current-session", "event_code": "CURRENT"}
    ]


def test_store_archives_events_older_than_seven_days(tmp_path):
    import sqlite3
    from datetime import UTC, datetime, timedelta

    database = tmp_path / "diagnostics" / "runtime.sqlite3"
    store = diagnostics.RuntimeDiagnosticsStore(database)
    store.initialize()
    old_timestamp = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO diagnostic_events(occurred_at, correlation_id, event_json) VALUES (?, ?, ?)",
            (
                old_timestamp,
                "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                json.dumps({"timestamp": old_timestamp, "event_code": "OLD_EVENT"}),
            ),
        )

    store.append({
        "timestamp": datetime.now(UTC).isoformat(),
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "capture_session_id": "current-session",
        "event_code": "CURRENT_EVENT",
    })

    with sqlite3.connect(database) as connection:
        active_count = connection.execute(
            "SELECT COUNT(*) FROM diagnostic_events WHERE event_json LIKE '%OLD_EVENT%'"
        ).fetchone()[0]
        archived_count = connection.execute(
            "SELECT COUNT(*) FROM diagnostic_events_archive WHERE event_json LIKE '%OLD_EVENT%'"
        ).fetchone()[0]

    assert active_count == 0
    assert archived_count == 1

def test_uninstall_diagnostics_keep_only_bounded_execution_and_verification_fields(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="UNINSTALL_EXECUTION_COMPLETED",
                component="uninstall_worker",
                stage="execution",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "package_id": "Oracle.MySQL",
                    "execution_outcome": "EXITED_NONZERO",
                    "exit_code": 1603,
                    "timed_out": False,
                    "cancelled": False,
                    "error_type": "WinGetUninstallExecutionError",
                    "command_line": "not-allowed",
                    "stdout": "not-allowed",
                },
            )
            execution = json.loads(caplog.records[-1].message)
            diagnostics.emit_event(
                event_code="UNINSTALL_POSTCHECK_COMPLETED",
                component="uninstall_worker",
                stage="verification",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "package_id": "Oracle.MySQL",
                    "verification_attempts": 5,
                    "verification_result": "PRESENT",
                    "inventory": "not-allowed",
                },
            )
            postcheck = json.loads(caplog.records[-1].message)

        assert execution["fields"] == {
            "package_id": "Oracle.MySQL",
            "execution_outcome": "EXITED_NONZERO",
            "exit_code": 1603,
            "timed_out": False,
            "cancelled": False,
            "error_type": "WinGetUninstallExecutionError",
        }
        assert postcheck["fields"] == {
            "package_id": "Oracle.MySQL",
            "verification_attempts": 5,
            "verification_result": "PRESENT",
        }
        assert "not-allowed" not in caplog.text
    finally:
        diagnostics.set_enabled(False)


def test_uninstall_diagnostics_reject_invalid_numeric_and_enum_values(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="UNINSTALL_POSTCHECK_COMPLETED",
                component="uninstall_worker",
                stage="verification",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "package_id": "Oracle.MySQL",
                    "verification_attempts": 99,
                    "verification_result": "RAW_INVENTORY",
                },
            )

        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"] == {"package_id": "Oracle.MySQL"}
    finally:
        diagnostics.set_enabled(False)

def test_export_sanitizer_keeps_bounded_uninstall_failure_evidence():
    import runpy
    from pathlib import Path

    exporter = Path(__file__).resolve().parents[2] / "scripts" / "export-runtime-diagnostics.py"
    sanitize_event = runpy.run_path(str(exporter))["sanitize_event"]
    event = {
        "timestamp": "2026-12-03T00:00:00+00:00",
        "severity": "WARNING",
        "event_code": "UNINSTALL_EXECUTION_COMPLETED",
        "component": "uninstall_worker",
        "stage": "execution",
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "workflow_id": "11111111-2222-4333-8444-555555555555",
        "fields": {
            "package_id": "Oracle.MySQL",
            "execution_outcome": "EXITED_NONZERO",
            "exit_code": 1603,
            "timed_out": False,
            "cancelled": False,
            "error_type": "WinGetUninstallExecutionError",
            "command_line": "not-allowed",
            "stdout": "not-allowed",
        },
    }

    sanitized = sanitize_event(event)

    assert sanitized["fields"] == {
        "package_id": "Oracle.MySQL",
        "execution_outcome": "EXITED_NONZERO",
        "exit_code": 1603,
        "timed_out": False,
        "cancelled": False,
        "error_type": "WinGetUninstallExecutionError",
    }
    event["fields"]["exit_code"] = -1
    event["fields"]["verification_attempts"] = 99
    event["fields"]["verification_result"] = "RAW_OUTPUT"
    sanitized_invalid = sanitize_event(event)
    assert "exit_code" not in sanitized_invalid["fields"]
    assert "verification_attempts" not in sanitized_invalid["fields"]
    assert "verification_result" not in sanitized_invalid["fields"]




def test_export_sanitizer_keeps_only_fixed_known_winget_error_mapping():
    import runpy
    from pathlib import Path

    exporter = Path(__file__).resolve().parents[2] / "scripts" / "export-runtime-diagnostics.py"
    sanitize_event = runpy.run_path(str(exporter))["sanitize_event"]
    event = {
        "timestamp": "2026-12-03T00:00:00+00:00",
        "severity": "WARNING",
        "event_code": "UNINSTALL_EXECUTION_COMPLETED",
        "component": "uninstall_worker",
        "stage": "execution",
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "workflow_id": "11111111-2222-4333-8444-555555555555",
        "fields": {
            "package_id": "Oracle.MySQL",
            "exit_code": 0x8A150030,
            "winget_error_hresult": "0x8A150030",
            "winget_error_name": "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED",
            "winget_error_description": "WinGet failed while running the package uninstall command.",
            "command_line": "must-not-export",
        },
    }
    sanitized = sanitize_event(event)
    assert sanitized["fields"]["winget_error_hresult"] == "0x8A150030"
    assert sanitized["fields"]["winget_error_name"] == "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED"
    assert "command_line" not in sanitized["fields"]
    event["fields"]["winget_error_description"] = "secret command output"
    assert "winget_error_description" not in sanitize_event(event)["fields"]



def test_runtime_diagnostics_accepts_only_the_fixed_winget_error_mapping(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="UNINSTALL_EXECUTION_COMPLETED",
                component="uninstall_worker",
                stage="execution",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "package_id": "Oracle.MySQL",
                    "execution_outcome": "EXITED_NONZERO",
                    "exit_code": 0x8A150030,
                    "winget_error_hresult": "0x8A150030",
                    "winget_error_name": "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED",
                    "winget_error_description": (
                        "WinGet failed while running the package uninstall command."
                    ),
                    "raw_output": "must-not-appear",
                },
            )
        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"]["winget_error_name"] == (
            "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED"
        )
        assert "raw_output" not in payload["fields"]

        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="UNINSTALL_EXECUTION_COMPLETED",
                component="uninstall_worker",
                stage="execution",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={"winget_error_name": "ATTACKER_CONTROLLED_TEXT"},
            )
        invalid = json.loads(caplog.records[-1].message)
        assert "winget_error_name" not in invalid["fields"]
    finally:
        diagnostics.set_enabled(False)



def test_tax_invoice_diagnostics_accept_only_aggregate_and_reason_fields(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="TAX_INVOICE_SCAN_DIAG",
                component="tax_invoice",
                stage="scan_completed",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "files_seen": 500,
                    "result_count": 500,
                    "review_count": 500,
                    "review_without_issue_count": 500,
                    "review_without_reason_count": 0,
                    "state_counts": "needs_review=500",
                    "reason_counts": "missing_core_fields:issue_date=500",
                    "limit_reached": False,
                    "filename": "private-invoice.pdf",
                    "tax_id": "0105561000038",
                },
            )
        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"] == {
            "files_seen": 500,
            "result_count": 500,
            "review_count": 500,
            "review_without_issue_count": 500,
            "review_without_reason_count": 0,
            "state_counts": "needs_review=500",
            "reason_counts": "missing_core_fields:issue_date=500",
            "limit_reached": False,
        }
        assert "private-invoice.pdf" not in caplog.text
        assert "0105561000038" not in caplog.text
    finally:
        diagnostics.set_enabled(False)


def test_tax_invoice_name_trace_diagnostics_keep_only_bounded_structural_evidence(caplog):
    diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            diagnostics.emit_event(
                event_code="TAX_INVOICE_NAME_MATCH_TRACE",
                component="tax_invoice_reader",
                stage="company_name_extraction",
                correlation="6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
                fields={
                    "document_index": 7,
                    "field_code": "issuer_name",
                    "page_number": 1,
                    "line_count": 4,
                    "label_line_indexes": "1",
                    "name_candidate_line_indexes": "0,2,3",
                    "matched_line_index": -1,
                    "matched_pattern_index": 0,
                    "match_status": "LABEL_WITHOUT_VALUE",
                    "confidence_milli": 0,
                    "source_text": "private company name",
                    "tax_id": "0105561000038",
                    "line_count_unbounded": 999,
                },
            )
        payload = json.loads(caplog.records[-1].message)
        assert payload["fields"] == {
            "document_index": 7,
            "field_code": "issuer_name",
            "page_number": 1,
            "line_count": 4,
            "label_line_indexes": "1",
            "name_candidate_line_indexes": "0,2,3",
            "matched_line_index": -1,
            "matched_pattern_index": 0,
            "match_status": "LABEL_WITHOUT_VALUE",
            "confidence_milli": 0,
        }
        assert "private company name" not in caplog.text
        assert "0105561000038" not in caplog.text
    finally:
        diagnostics.set_enabled(False)


def test_name_trace_exporter_revalidates_trace_values():
    import runpy
    from pathlib import Path

    exporter = Path(__file__).resolve().parents[2] / "scripts" / "export-runtime-diagnostics.py"
    sanitize_event = runpy.run_path(str(exporter))["sanitize_event"]
    event = {
        "timestamp": "2027-01-02T00:00:00+00:00",
        "severity": "INFO",
        "event_code": "TAX_INVOICE_NAME_MATCH_TRACE",
        "component": "tax_invoice_reader",
        "stage": "company_name_extraction",
        "correlation_id": "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21",
        "workflow_id": "11111111-2222-4333-8444-555555555555",
        "fields": {
            "document_index": 7,
            "field_code": "issuer_name",
            "page_number": 1,
            "line_count": 4,
            "label_line_indexes": "1",
            "name_candidate_line_indexes": "0,2,3",
            "matched_line_index": -1,
            "matched_pattern_index": 0,
            "match_status": "LABEL_WITHOUT_VALUE",
            "confidence_milli": 0,
            "tax_id": "0105561000038",
            "label_line_indexes_raw": "company name",
        },
    }
    sanitized = sanitize_event(event)
    assert sanitized["fields"]["field_code"] == "issuer_name"
    assert sanitized["fields"]["match_status"] == "LABEL_WITHOUT_VALUE"
    assert sanitized["fields"]["label_line_indexes"] == "1"
    assert "tax_id" not in sanitized["fields"]
    assert "label_line_indexes_raw" not in sanitized["fields"]



def test_export_sanitizer_preserves_bounded_tax_invoice_diagnostic_fields():
    import runpy
    from pathlib import Path

    exporter = Path(__file__).resolve().parents[2] / "scripts" / "export-runtime-diagnostics.py"
    sanitize_event = runpy.run_path(str(exporter))["sanitize_event"]
    company = sanitize_event({
        "event_code": "TAX_INVOICE_COMPANY_DIAG",
        "fields": {
            "document_index": 1,
            "issuer_name_present": False,
            "recipient_name_present": True,
            "issuer_tax_id_present": True,
            "recipient_tax_id_present": False,
            "company_name_present": True,
            "tax_id_present": True,
            "field_count": 4,
            "field_name_codes": "issuer_name;issuer_tax_id",
            "raw_invoice_text": "must-not-export",
        },
    })
    scan = sanitize_event({
        "event_code": "TAX_INVOICE_SCAN_DIAG",
        "fields": {
            "files_seen": 500,
            "result_count": 500,
            "review_count": 500,
            "state_counts": "needs_review=500",
            "reason_counts": "missing_core_field:issue_date=500",
            "identity_field_counts": "issuer_name=0;issuer_tax_id=0",
            "documents_with_any_company_name": 0,
            "documents_with_any_tax_id": 0,
            "documents_without_company_identity_fields": 500,
            "limit_reached": False,
            "raw_invoice_text": "must-not-export",
        },
    })
    assert company["fields"]["issuer_name_present"] is False
    assert company["fields"]["field_name_codes"] == "issuer_name;issuer_tax_id"
    assert "raw_invoice_text" not in company["fields"]
    assert scan["fields"]["files_seen"] == 500
    assert scan["fields"]["reason_counts"] == "missing_core_field:issue_date=500"
    assert scan["fields"]["limit_reached"] is False
    assert "raw_invoice_text" not in scan["fields"]

