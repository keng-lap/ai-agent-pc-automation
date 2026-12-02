import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_backend import runtime_diagnostics, secondary_discovery_api
from agent_backend.secondary_software_discovery import SecondaryDiscoveryError


class EmptyCatalog:
    def search(self, _query, *, limit):
        assert 1 <= limit <= 10
        return type("CatalogResult", (), {"candidates": ()})()


class EmptyAdapter:
    def search(self, _query, *, limit, **_kwargs):
        assert 1 <= limit <= 10
        return ()


class FailingAdapter:
    def search(self, _query, *, limit, **_kwargs):
        assert 1 <= limit <= 10
        raise SecondaryDiscoveryError("Traceback (most recent call last): private upstream details")


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(secondary_discovery_api.router)
    return TestClient(app)


def test_search_all_does_not_return_secondary_exception_text(monkeypatch):
    monkeypatch.setattr(secondary_discovery_api, "_catalog", EmptyCatalog())
    monkeypatch.setattr(secondary_discovery_api, "_scoop", FailingAdapter())
    monkeypatch.setattr(secondary_discovery_api, "_npm", EmptyAdapter())

    response = _client().post(
        "/api/software/discovery/search-all",
        json={"query": "editor", "limit": 5, "explicit_node_intent": False},
    )

    assert response.status_code == 200
    assert [
        (item["source"], item["status"])
        for item in response.json()["source_results"]
    ] == [
        ("scoop", "UNAVAILABLE"),
        ("npm", "SKIPPED"),
    ]
    assert "Traceback" not in response.text
    assert "private upstream details" not in response.text


def test_search_all_logs_query_sources_status_reasons_and_per_source_duration(caplog, monkeypatch):
    monkeypatch.setattr(secondary_discovery_api, "_catalog", EmptyCatalog())
    monkeypatch.setattr(secondary_discovery_api, "_scoop", FailingAdapter())
    monkeypatch.setattr(secondary_discovery_api, "_npm", EmptyAdapter())
    runtime_diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            response = _client().post(
                "/api/software/discovery/search-all",
                json={"query": "editor", "limit": 5, "explicit_node_intent": False},
            )

        assert response.status_code == 200
        events = [json.loads(record.message) for record in caplog.records]
        completed = next(event for event in events if event["event_code"] == "MULTI_SOURCE_DISCOVERY_COMPLETED")
        source_events = [event for event in events if event["event_code"] == "MULTI_SOURCE_SOURCE_COMPLETED"]
        assert completed["fields"] == {
            "query": "editor",
            "status": "NO_CANDIDATES",
            "candidate_count": 0,
            "primary_source": "microsoft-winget-source2",
            "fallback_source": "scoop+npm",
            "fallback_attempted": True,
            "no_candidates_reason": "secondary_sources_unavailable",
            "duration_ms": completed["fields"]["duration_ms"],
        }
        assert {event["fields"]["source"]: event["fields"]["status"] for event in source_events} == {
            "microsoft-winget-source2": "NO_MATCHES",
            "scoop": "UNAVAILABLE",
            "npm": "SKIPPED",
        }
        assert all(event["fields"]["query"] == "editor" for event in source_events)
        assert all("duration_ms" in event["fields"] for event in source_events)
        scoop_event = next(event for event in source_events if event["fields"]["source"] == "scoop")
        assert scoop_event["fields"]["reason_code"] == "secondary_source_error"
    finally:
        runtime_diagnostics.set_enabled(False)


def test_search_all_logs_candidate_identity_without_returning_install_authorization(caplog, monkeypatch):
    class MatchedCatalog:
        def search(self, _query, *, limit):
            candidate = type("Candidate", (), {
                "model_dump": lambda self, **_kwargs: {
                    "package_id": "Vendor.Editor",
                    "name": "Editor",
                    "latest_version": "3.2.1",
                },
            })()
            return type("CatalogResult", (), {"candidates": (candidate,)})()

    monkeypatch.setattr(secondary_discovery_api, "_catalog", MatchedCatalog())
    runtime_diagnostics.set_enabled(True)
    try:
        with caplog.at_level(logging.INFO, logger="agent_backend.runtime_diagnostics"):
            response = _client().post(
                "/api/software/discovery/search-all",
                json={"query": "editor", "limit": 5, "explicit_node_intent": False},
            )

        assert response.status_code == 200
        assert response.json()["install_authorized"] is False
        events = [json.loads(record.message) for record in caplog.records]
        candidate_event = next(event for event in events if event["event_code"] == "MULTI_SOURCE_CANDIDATE")
        assert candidate_event["fields"] == {
            "query": "editor",
            "source": "microsoft-winget-source2",
            "source_id": "Vendor.Editor",
            "candidate_name": "Editor",
            "candidate_version": "3.2.1",
            "package_id": "Vendor.Editor",
        }
    finally:
        runtime_diagnostics.set_enabled(False)


def test_secondary_endpoint_returns_generic_error_without_exception_text(monkeypatch):
    monkeypatch.setattr(secondary_discovery_api, "_scoop", FailingAdapter())

    response = _client().post(
        "/api/software/discovery/secondary",
        json={"query": "editor", "source": "scoop", "limit": 5},
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": {"code": "secondary_discovery_unavailable", "source": "scoop"},
    }
    assert "Traceback" not in response.text
    assert "private upstream details" not in response.text
