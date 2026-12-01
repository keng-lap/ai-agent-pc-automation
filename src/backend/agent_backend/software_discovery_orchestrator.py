"""WinGet-first, read-only discovery orchestration.

Secondary sources are queried only after a successful empty WinGet search.
A WinGet trust/availability failure is not treated as an empty result.
"""
from __future__ import annotations

from typing import Any

from agent_backend.secondary_software_discovery import SecondaryDiscoveryError


def search_catalog_first(
    query: str,
    *,
    limit: int,
    explicit_node_intent: bool,
    catalog: Any,
    scoop: Any,
    npm: Any,
) -> dict:
    """Return primary WinGet matches, otherwise conditional secondary metadata."""
    primary = catalog.search(query, limit=min(limit, 20))
    primary_candidates = tuple(primary.candidates)
    if primary_candidates:
        return {
            "status": "WINGET_CANDIDATES",
            "primary_source": "microsoft-winget-source2",
            "fallback_attempted": False,
            "install_authorized": False,
            "candidates": [
                {
                    "source": "microsoft-winget-source2",
                    **candidate.model_dump(mode="json"),
                }
                for candidate in primary_candidates
            ],
            "source_results": [{"source": "microsoft-winget-source2", "status": "MATCHES"}],
        }

    candidates = []
    source_results = []
    for source, adapter in (("scoop", scoop), ("npm", npm)):
        if source == "npm" and not explicit_node_intent:
            source_results.append({"source": source, "status": "SKIPPED", "reason": "explicit_node_intent_required"})
            continue
        try:
            if source == "npm":
                found = adapter.search(query, limit=min(limit, 10), explicit_node_intent=True)
            else:
                found = adapter.search(query, limit=min(limit, 10))
        except SecondaryDiscoveryError as exc:
            source_results.append({"source": source, "status": "UNAVAILABLE", "failure_code": str(exc)})
            continue
        source_results.append({"source": source, "status": "MATCHES" if found else "NO_MATCHES"})
        candidates.extend(
            {"source": candidate.source, **candidate.model_dump(mode="json")}
            for candidate in found
        )

    return {
        "status": "SECONDARY_CANDIDATES" if candidates else "NO_CANDIDATES",
        "primary_source": "microsoft-winget-source2",
        "fallback_attempted": True,
        "install_authorized": False,
        "candidates": candidates,
        "source_results": source_results,
    }
