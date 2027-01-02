import asyncio
import json
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_backend import chat as chat_module
from agent_backend.config import ConfigError, load_settings
from agent_backend.main import app, create_app
from agent_backend.providers import gemini
from agent_backend.security import MAX_REQUEST_BYTES, LocalWebSecurityMiddleware

BASE_URL = "http://127.0.0.1:8000"
GOOD_ORIGIN = "http://127.0.0.1:4200"
GOOD_HEADERS = {"origin": GOOD_ORIGIN, "x-local-agent-token": "a" * 64}
CHAT_PAYLOAD = {
    "conversation_id": "123e4567-e89b-42d3-a456-426614174000",
    "message": "hello",
    "language": "en",
}
client = TestClient(app, base_url=BASE_URL, headers=GOOD_HEADERS)


@pytest.fixture(autouse=True)
def configure_mock_gemini(monkeypatch):
    monkeypatch.setattr(gemini, "_api_key", "mock-gemini-key-123456789")
    monkeypatch.setattr(
        gemini,
        "generate_universal_response",
        lambda _contents, _schema: json.dumps({
            "schema_version": "1.0",
            "message": "mock Gemini reply",
            "intent": "conversation.chat",
            "status": "completed",
            "data": {"packages": [], "environment": None, "checks": [], "notes": []},
            "needs_clarification": False,
            "clarification": None,
        }),
    )
    monkeypatch.setattr(gemini, "test_connection", lambda: None)
    chat_module._conversation_store.clear()

def test_agent_api_rejects_missing_local_token():
    no_token_client = TestClient(app, base_url=BASE_URL, headers={"origin": GOOD_ORIGIN})
    response = no_token_client.post(
        "/api/chat",
        json={"message": "hello", "language": "en"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Local Agent authorization required."}


def test_agent_api_rejects_incorrect_local_token():
    bad_token_client = TestClient(
        app,
        base_url=BASE_URL,
        headers={"origin": GOOD_ORIGIN, "x-local-agent-token": "b" * 64},
    )
    response = bad_token_client.post(
        "/api/chat",
        json={"message": "hello", "language": "en"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Local Agent authorization required."}


def test_agent_api_rejects_duplicate_local_token_headers():
    settings = replace(load_settings(load_env_file=False), local_agent_token="a" * 64)
    middleware = LocalWebSecurityMiddleware(_unexpected_app, settings)
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "method": "POST",
        "path": "/api/chat",
        "headers": [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", GOOD_ORIGIN.encode()),
            (b"content-type", b"application/json"),
            (b"x-local-agent-token", b"a" * 64),
            (b"x-local-agent-token", b"a" * 64),
        ],
    }

    asyncio.run(middleware(scope, receive, send))
    assert sent[0]["status"] == 401


def test_health_remains_available_without_local_token():
    no_token_client = TestClient(app, base_url=BASE_URL)
    response = no_token_client.get("/health")
    assert response.status_code == 200



@pytest.mark.parametrize(
    "host",
    [
        "evil.com",
        "127.0.0.1.evil.com:8000",
        "prefix127.0.0.1:8000",
        "127.0.0.1:9999",
        "[::1]:9999",
    ],
)
def test_foreign_or_inexact_hosts_are_rejected(host):
    response = client.get("/health", headers={"host": host})
    assert response.status_code == 400
    assert response.json() == {"detail": "Host not allowed."}


@pytest.mark.parametrize("host", ["", "localhost:8000", "LOCALHOST:8000", "[::1]:8000"])
def test_empty_host_is_rejected_and_exact_loopback_hosts_are_accepted(host):
    response = client.get("/health", headers={"host": host})
    if host:
        assert response.status_code == 200
    else:
        assert response.status_code == 400


def test_missing_host_is_rejected():
    middleware = LocalWebSecurityMiddleware(_unexpected_app, load_settings(load_env_file=False))
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "method": "GET",
        "path": "/health",
        "headers": [],
    }
    asyncio.run(middleware(scope, receive, send))
    assert sent[0]["status"] == 400


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.com",
        "http://127.0.0.1:9999",
        "https://127.0.0.1:4200",
        "null",
        "http://127.0.0.1.evil.com:4200",
        "http://localhost:4200/",
    ],
)
def test_foreign_or_inexact_origins_are_rejected(origin):
    response = client.post(
        "/api/chat",
        json={"message": "hello", "language": "en"},
        headers={"origin": origin, "x-local-agent-token": "a" * 64},
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Origin not allowed."}


@pytest.mark.parametrize("origin", ["http://127.0.0.1:4200", "http://localhost:4200"])
def test_exact_frontend_origins_are_accepted(origin):
    response = client.post(
        "/api/chat",
        json=CHAT_PAYLOAD,
        headers={"origin": origin, "x-local-agent-token": "a" * 64},
    )
    assert response.status_code == 200


def test_missing_origin_is_rejected_for_post_but_allowed_for_health():
    no_origin_client = TestClient(app, base_url=BASE_URL, headers={"x-local-agent-token": "a" * 64})
    post = no_origin_client.post(
        "/api/chat",
        json={"message": "hello", "language": "en"},
    )
    health = no_origin_client.get("/health")
    assert post.status_code == 403
    assert health.status_code == 200


@pytest.mark.parametrize(
    "content_type",
    [None, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data"],
)
def test_non_json_state_changing_requests_are_rejected(content_type):
    headers = {**GOOD_HEADERS}
    if content_type is not None:
        headers["content-type"] = content_type
    response = client.post(
        "/api/chat", content=b'{"message":"hello","language":"en"}', headers=headers
    )
    assert response.status_code == 415


def test_json_charset_parameter_is_accepted():
    response = client.post(
        "/api/chat",
        content=(
            b'{"conversation_id":"123e4567-e89b-42d3-a456-426614174000",'
            b'"message":"hello","language":"en"}'
        ),
        headers={**GOOD_HEADERS, "content-type": "application/json; charset=utf-8"},
    )
    assert response.status_code == 200


def test_oversized_body_is_rejected_before_json_parsing():
    response = client.post(
        "/api/chat",
        content=b"x" * (MAX_REQUEST_BYTES + 1),
        headers={**GOOD_HEADERS, "content-type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large."}


def test_invoice_report_allows_bounded_reference_payload_above_general_limit():
    response = client.post(
        "/api/tax/invoices/report.xlsx",
        content=b"x" * (MAX_REQUEST_BYTES + 1),
        headers={**GOOD_HEADERS, "content-type": "application/json"},
    )
    assert response.status_code == 422


def test_invoice_report_still_rejects_payload_above_report_limit():
    from agent_backend.security import MAX_INVOICE_REPORT_REQUEST_BYTES

    response = client.post(
        "/api/tax/invoices/report.xlsx",
        content=b"x" * (MAX_INVOICE_REPORT_REQUEST_BYTES + 1),
        headers={**GOOD_HEADERS, "content-type": "application/json"},
    )
    assert response.status_code == 413


def test_preflight_is_not_handled_and_no_cors_headers_are_sent():
    response = client.options(
        "/api/chat",
        headers={**GOOD_HEADERS, "access-control-request-method": "POST"},
    )
    assert response.status_code == 405
    assert not any(name.lower().startswith("access-control-") for name in response.headers)


def test_foreign_origin_precedes_method_routing():
    response = client.get("/api/chat", headers={"origin": "https://evil.com"})
    assert response.status_code == 403


def test_openapi_read_routes_and_methods_match_allow_list():
    paths = app.openapi()["paths"]
    get_routes = {path for path, operations in paths.items() if "get" in operations}
    assert get_routes == {
        "/health",
        "/api/settings/gemini",
        "/api/chat/{conversation_id}",
        "/api/plans/{plan_id}",
        "/api/jobs",
        "/api/jobs/{job_id}",
        "/api/workflows",
        "/api/workflows/{definition_id}",
        "/api/workflow-monitor-groups",
        "/api/workflow-node-registry",
        "/api/workflow-runs",
        "/api/workflow-runs/{workflow_run_id}",
        "/api/workflow-runs/{workflow_run_id}/monitor",
        "/api/workflow-runs/{workflow_run_id}/nodes",
        "/api/software/install/readiness",
        "/api/software/install/bundles/settings",
        "/api/software/install/bundles/{bundle_id}",
        "/api/software/install/bundles/{bundle_id}/events",
        "/api/software/uninstall/inventory",
        "/api/software/uninstall/jobs",
        "/api/software/uninstall/proposals/{plan_id}/job",
        "/api/system/storage",
        "/api/tax/invoices/folder-settings",
        "/api/tax/invoices/cleanup/scopes",
        "/api/tax/invoices/company-identity",
        "/api/tax/invoices/date-format",
        "/api/tax/invoices/folder-scan-jobs/{job_id}",
        "/api/tax/invoices/reviews",
        "/api/tax/invoices/reviews/{attempt_id}/preview",
        "/api/software/install/jobs/{reservation_id}",
        "/api/software/install/jobs",
        "/api/plans/{plan_id}/software-approval/reservation",
        "/api/auth/session",
        "/api/auth/google/start",
        "/api/authenticator/status",
        "/api/diagnostics",
        "/api/diagnostics/export",
        "/api/diagnostics/publish/status",
        "/auth/google/callback",
    }
    assert set(paths["/api/chat"]) == {"post"}
    assert set(paths["/api/chat/{conversation_id}"]) == {"get", "delete"}
    assert set(paths["/api/settings/gemini"]) == {"get", "put"}
    assert set(paths["/api/tax/invoices/folder-settings"]) == {"get", "put"}
    assert set(paths["/api/tax/invoices/company-identity"]) == {"get", "put"}
    assert set(paths["/api/tax/invoices/folder-picker"]) == {"post"}
    assert set(paths["/api/tax/invoices/folder-scan"]) == {"post"}
    assert set(paths["/api/tax/invoices/reviews"]) == {"get"}
    assert set(paths["/api/tax/invoices/reviews/{attempt_id}/preview"]) == {"get"}
    assert set(paths["/api/tax/invoices/reviews/action"]) == {"post"}
    assert set(paths["/api/diagnostics"]) == {"get", "put"}
    assert set(paths["/api/diagnostics/export"]) == {"get"}
    assert set(paths["/api/diagnostics/browser-events"]) == {"post"}
    assert set(paths["/api/settings/gemini/test"]) == {"post"}
    assert set(paths["/api/plans"]) == {"post"}
    assert set(paths["/api/workflows"]) == {"get", "post"}
    assert set(paths["/api/workflows/{definition_id}"]) == {"get"}
    assert set(paths["/api/workflow-monitor-groups"]) == {"get", "post"}
    assert set(paths["/api/workflow-monitor-groups/{group_id}"]) == {"put", "delete"}
    assert set(paths["/api/workflow-runs"]) == {"get", "post"}
    assert set(paths["/api/workflow-runs/{workflow_run_id}"]) == {"get"}
    assert set(paths["/api/workflow-runs/{workflow_run_id}/monitor"]) == {"get"}
    assert set(paths["/api/workflow-runs/{workflow_run_id}/nodes"]) == {"get"}
    assert set(paths["/api/workflow-runs/{workflow_run_id}/queue"]) == {"post"}
    assert set(paths["/api/workflow-runs/{workflow_run_id}/cancel"]) == {"post"}
    assert set(paths["/api/workflows/{definition_id}/versions"]) == {"post"}
    assert set(paths["/api/workflows/{definition_id}/versions/{version}/publish"]) == {"post"}
    assert set(paths["/api/workflows/{definition_id}/versions/{version}/activate"]) == {"post"}
    assert set(paths["/api/workflows/{definition_id}/versions/{version}/deactivate"]) == {"post"}
    assert set(paths["/api/software/uninstall/proposals"]) == {"post"}
    assert set(paths["/api/software/install/bundles/approval"]) == {"post"}
    assert set(paths["/api/software/install/bundles/settings"]) == {"get", "put"}
    assert set(paths["/api/software/install/bundles/{bundle_id}/confirm"]) == {"post"}
    assert set(paths["/api/software/install/bundles/{bundle_id}"]) == {"get"}
    assert set(paths["/api/software/uninstall/proposals/{plan_id}/approval"]) == {"post"}
    assert set(paths["/api/software/uninstall/proposals/{plan_id}/approval/confirm"]) == {"post"}
    assert set(paths["/api/software/uninstall/proposals/{plan_id}/job"]) == {"get"}
    assert set(paths["/api/plans/{plan_id}"]) == {"get"}
    assert set(paths["/api/plans/{plan_id}/software-approval/reservation"]) == {"get"}
    assert set(paths["/api/plans/{plan_id}/refine"]) == {"post"}
    assert set(paths["/api/plans/{plan_id}/approve"]) == {"post"}
    assert set(paths["/api/plans/{plan_id}/step-up"]) == {"post"}
    assert set(paths["/api/auth/logout"]) == {"post"}
    assert set(paths["/api/authenticator/enrollment"]) == {"post"}
    assert set(paths["/api/authenticator/enrollment/confirm"]) == {"post"}
    assert not any(
        path.endswith(("/acknowledgement", "/execute"))
        or (
            path.endswith("/cancel")
            and path != "/api/workflow-runs/{workflow_run_id}/cancel"
        )
        for path in paths
    )
    assert "/api/execute" not in paths


def test_response_has_no_cors_headers_or_cookies():
    response = client.post("/api/chat", json=CHAT_PAYLOAD)
    assert response.status_code == 200
    assert not any(name.lower().startswith("access-control-") for name in response.headers)
    assert "set-cookie" not in response.headers


def test_docs_endpoints_are_disabled_outside_development():
    settings = replace(load_settings(load_env_file=False), app_env="production")
    production_app = create_app(settings)
    production_client = TestClient(
        production_app,
        base_url=BASE_URL,
        headers=GOOD_HEADERS,
    )
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert production_client.get(path).status_code == 404


@pytest.mark.parametrize("name", ["FRONTEND_PORT", "BACKEND_PORT"])
def test_environment_configuration_rejects_invalid_ports(monkeypatch, name):
    monkeypatch.setenv(name, "invalid")
    with pytest.raises(ConfigError):
        load_settings(load_env_file=False)


@pytest.mark.parametrize("name", ["FRONTEND_PORT", "BACKEND_PORT"])
def test_application_factory_fails_closed_on_invalid_ports(monkeypatch, name):
    monkeypatch.setenv(name, "invalid")
    with pytest.raises(ConfigError):
        create_app()


def test_environment_configuration_rejects_missing_or_malformed_token(monkeypatch):
    for token in ("", "too-short", "G" * 64):
        monkeypatch.setenv("LOCAL_AGENT_TOKEN", token)
        with pytest.raises(ConfigError):
            load_settings(load_env_file=False)


def test_environment_configuration_rejects_non_loopback_bind(monkeypatch):
    monkeypatch.setenv("BACKEND_HOST", "0.0.0.0")
    with pytest.raises(ConfigError):
        load_settings(load_env_file=False)


def test_frontend_dev_server_binds_to_loopback():
    repo_root = Path(__file__).resolve().parents[2]
    angular = json.loads(
        (repo_root / "src/frontend/angular.json").read_text(encoding="utf-8")
    )
    serve = angular["projects"]["frontend"]["architect"]["serve"]["options"]
    assert serve["host"] == "127.0.0.1"


def test_example_configuration_has_no_token_or_secret():
    repo_root = Path(__file__).resolve().parents[2]
    example = (repo_root / ".env.example").read_text(encoding="utf-8").lower()
    assert "local_agent_token=" in example
    assert "local_agent_token=\n" in example
    assert "google_oidc_client_secret=" in example
    assert "google_oidc_client_secret=real" not in example
    assert "api_key=" not in example


def test_runtime_dependencies_include_oidc_and_png_qr_requirements():
    repo_root = Path(__file__).resolve().parents[2]
    pyproject = tomllib.loads(
        (repo_root / "src/backend/pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["dependencies"] == [
        "fastapi>=0.143",
        "uvicorn>=0.54",
        "python-dotenv>=1.2",
        "google-genai>=1.22.0",
        "qrcode[pil]>=8.2",
        "google-auth>=2.62.1",
        "requests>=2.32",
        "PyYAML>=6.0.2",
        "pypdf>=6.2.0",
        "pypdfium2>=5.0.0",
        "SecretStorage>=3.5.0,<4; sys_platform == 'linux'",
        "cryptography>=42; sys_platform == 'linux'",
        "pywin32>=311; sys_platform == 'win32'",
    ]


def test_no_message_content_is_logged(caplog):
    caplog.set_level(0)
    private_text = "private message must never be logged"
    response = client.post(
        "/api/chat", json={**CHAT_PAYLOAD, "message": private_text}
    )
    assert response.status_code == 200
    assert private_text not in caplog.text


def test_chunked_body_limit_rejects_body_without_content_length():
    settings = load_settings(load_env_file=False)
    middleware = LocalWebSecurityMiddleware(_unexpected_app, settings)
    events = [
        {"type": "http.request", "body": b"a" * MAX_REQUEST_BYTES, "more_body": True},
        {"type": "http.request", "body": b"b", "more_body": False},
    ]
    sent = []

    async def receive():
        return events.pop(0)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "method": "POST",
        "path": "/api/chat",
        "headers": [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", GOOD_ORIGIN.encode()),
            (b"content-type", b"application/json"),
            (b"x-local-agent-token", b"a" * 64),
        ],
    }
    asyncio.run(middleware(scope, receive, send))
    assert sent[0]["status"] == 413


async def _unexpected_app(scope, receive, send):
    raise AssertionError("oversized body must be rejected before routing")



def test_google_oidc_callback_accepts_google_origin_without_local_agent_token(monkeypatch):
    # This test covers the callback's auth-disabled response. A developer's
    # .env must not silently turn it into a live OIDC callback test.
    monkeypatch.setattr(app.state, "auth_services", None)
    callback_client = TestClient(app, base_url=BASE_URL)
    response = callback_client.get(
        "/auth/google/callback?state=opaque-state-value-123456&code=opaque-code",
        headers={"origin": "https://accounts.google.com"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith("?login=unavailable")


def test_google_oidc_callback_rejects_foreign_origin():
    callback_client = TestClient(app, base_url=BASE_URL)
    response = callback_client.get(
        "/auth/google/callback?state=opaque-state-value-123456&code=opaque-code",
        headers={"origin": "https://evil.example"},
        follow_redirects=False,
    )

    assert response.status_code == 403
