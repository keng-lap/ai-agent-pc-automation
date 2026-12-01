"""Tests for WinGet-first source orchestration and install isolation."""

from types import SimpleNamespace

import pytest

from agent_backend.secondary_software_discovery import SecondaryDiscoveryError
from agent_backend.software_discovery_orchestrator import search_catalog_first


class Catalog:
    def __init__(self, candidates=(), error=None):
        self.candidates = candidates
        self.error = error
        self.calls = []

    def search(self, query, *, limit):
        self.calls.append((query, limit))
        if self.error:
            raise self.error
        return SimpleNamespace(candidates=self.candidates)


class Adapter:
    def __init__(self, candidates=(), error=None):
        self.candidates = candidates
        self.error = error
        self.calls = []

    def search(self, query, *, limit, **kwargs):
        self.calls.append((query, limit, kwargs))
        if self.error:
            raise self.error
        return self.candidates


class Candidate:
    source = "microsoft-winget-source2"

    def model_dump(self, *, mode):
        assert mode == "json"
        return {"package_id": "Vendor.App", "name": "App", "latest_version": "1.2.3"}


def test_valid_winget_match_prevents_all_secondary_requests():
    catalog = Catalog([Candidate()])
    scoop = Adapter()
    npm = Adapter()

    result = search_catalog_first(
        "app", limit=5, explicit_node_intent=True,
        catalog=catalog, scoop=scoop, npm=npm,
    )

    assert result["status"] == "WINGET_CANDIDATES"
    assert result["fallback_attempted"] is False
    assert result["fallback_source"] is None
    assert result["diagnostic_source_results"][0]["duration_ms"] >= 0
    assert result["diagnostic_source_results"][0]["candidate_count"] == 1
    assert result["install_authorized"] is False
    assert result["candidates"][0]["source"] == "microsoft-winget-source2"
    assert scoop.calls == []
    assert npm.calls == []


def test_empty_winget_result_falls_back_to_scoop_but_never_npm_for_desktop_intent():
    catalog = Catalog()
    scoop = Adapter(candidates=[SimpleNamespace(
        source="scoop",
        model_dump=lambda **kwargs: {"source": "scoop", "status": "CONDITIONAL"},
    )])
    npm = Adapter()

    result = search_catalog_first(
        "editor", limit=5, explicit_node_intent=False,
        catalog=catalog, scoop=scoop, npm=npm,
    )

    assert result["status"] == "SECONDARY_CANDIDATES"
    assert result["fallback_attempted"] is True
    assert result["fallback_source"] == "scoop+npm"
    assert result["no_candidates_reason"] is None
    assert result["install_authorized"] is False
    assert len(scoop.calls) == 1
    assert npm.calls == []
    assert {item["source"]: item["status"] for item in result["source_results"]}["npm"] == "SKIPPED"


def test_npm_is_queried_only_after_empty_winget_and_explicit_node_intent():
    catalog = Catalog()
    scoop = Adapter()
    npm = Adapter(candidates=[SimpleNamespace(
        source="npm",
        model_dump=lambda **kwargs: {"source": "npm", "status": "CONDITIONAL"},
    )])

    result = search_catalog_first(
        "typescript", limit=5, explicit_node_intent=True,
        catalog=catalog, scoop=scoop, npm=npm,
    )

    assert result["status"] == "SECONDARY_CANDIDATES"
    assert len(npm.calls) == 1
    assert npm.calls[0][2] == {"explicit_node_intent": True}
    assert result["install_authorized"] is False


def test_secondary_source_failure_is_reported_without_suppressing_other_source():
    catalog = Catalog()
    sensitive_exception_text = "Traceback (most recent call last): private upstream details"
    scoop = Adapter(error=SecondaryDiscoveryError(sensitive_exception_text))
    npm = Adapter()

    result = search_catalog_first(
        "editor", limit=5, explicit_node_intent=False,
        catalog=catalog, scoop=scoop, npm=npm,
    )

    assert result["status"] == "NO_CANDIDATES"
    assert result["source_results"][0]["status"] == "UNAVAILABLE"
    assert result["diagnostic_source_results"][0]["source"] == "microsoft-winget-source2"
    assert result["diagnostic_source_results"][0]["reason_code"] == "catalog_no_matches"
    assert result["diagnostic_source_results"][1]["status"] == "UNAVAILABLE"
    assert result["diagnostic_source_results"][1]["reason_code"] == "secondary_source_error"
    assert result["diagnostic_source_results"][1]["duration_ms"] >= 0
    assert result["no_candidates_reason"] == "secondary_sources_unavailable"
    assert sensitive_exception_text not in repr(result)


def test_primary_catalog_failure_propagates_and_does_not_trigger_fallback():
    failure = RuntimeError("catalog unavailable")
    catalog = Catalog(error=failure)
    scoop = Adapter()
    npm = Adapter()

    with pytest.raises(RuntimeError, match="catalog unavailable"):
        search_catalog_first(
            "editor", limit=5, explicit_node_intent=False,
            catalog=catalog, scoop=scoop, npm=npm,
        )

    assert scoop.calls == []
    assert npm.calls == []
