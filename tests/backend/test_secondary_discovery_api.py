from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_backend import secondary_discovery_api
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
    assert response.json()["source_results"] == [
        {"source": "scoop", "status": "UNAVAILABLE"},
        {
            "source": "npm",
            "status": "SKIPPED",
            "reason": "explicit_node_intent_required",
        },
    ]
    assert "Traceback" not in response.text
    assert "private upstream details" not in response.text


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
