"""WinGet-first, read-only discovery orchestration.

Secondary sources are queried only after a successful empty WinGet search.
A WinGet trust/availability failure is not treated as an empty result.
"""
from __future__ import annotations

import time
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
    primary_started = time.perf_counter()
    primary = catalog.search(query, limit=min(limit, 20))
    primary_duration = _elapsed_ms(primary_started)
    primary_candidates = tuple(primary.candidates)
    if primary_candidates:
        return {
            "status": "WINGET_CANDIDATES",
            "primary_source": "microsoft-winget-source2",
            "fallback_source": None,
            "fallback_attempted": False,
            "no_candidates_reason": None,
            "install_authorized": False,
            "candidates": [
                {
                    "source": "microsoft-winget-source2",
                    **candidate.model_dump(mode="json"),
                }
                for candidate in primary_candidates
            ],
            "source_results": [{"source": "microsoft-winget-source2", "status": "MATCHES"}],
            "diagnostic_source_results": [{
                "source": "microsoft-winget-source2",
                "status": "MATCHES",
                "reason_code": None,
                "candidate_count": len(primary_candidates),
                "duration_ms": primary_duration,
            }],
        }

    candidates = []
    source_results = []
    diagnostic_source_results = [{
        "source": "microsoft-winget-source2",
        "status": "NO_MATCHES",
        "reason_code": "catalog_no_matches",
        "candidate_count": 0,
        "duration_ms": primary_duration,
    }]
    for source, adapter in (("scoop", scoop), ("npm", npm)):
        if source == "npm" and not explicit_node_intent:
            source_results.append({
                "source": source,
                "status": "SKIPPED",
                "reason": "explicit_node_intent_required",
            })
            diagnostic_source_results.append({
                "source": source,
                "status": "SKIPPED",
                "reason_code": "explicit_node_intent_required",
                "candidate_count": 0,
                "duration_ms": 0,
            })
            continue
        source_started = time.perf_counter()
        try:
            if source == "npm":
                found = adapter.search(query, limit=min(limit, 10), explicit_node_intent=True)
            else:
                found = adapter.search(query, limit=min(limit, 10))
        except SecondaryDiscoveryError as exc:
            source_results.append({"source": source, "status": "UNAVAILABLE"})
            diagnostic_source_results.append({
                "source": source,
                "status": "UNAVAILABLE",
                "reason_code": exc.failure_code,
                "candidate_count": 0,
                "duration_ms": _elapsed_ms(source_started),
            })
            continue
        status = "MATCHES" if found else "NO_MATCHES"
        source_results.append({"source": source, "status": status})
        diagnostic_source_results.append({
            "source": source,
            "status": status,
            "reason_code": None if found else f"{source}_no_matches",
            "candidate_count": len(found),
            "duration_ms": _elapsed_ms(source_started),
        })
        candidates.extend(
            {"source": candidate.source, **candidate.model_dump(mode="json")}
            for candidate in found
        )

    no_candidates_reason = None
    if not candidates:
        secondary_results = [item for item in diagnostic_source_results if item["source"] != "microsoft-winget-source2"]
        queried_secondary = [item for item in secondary_results if item["status"] != "SKIPPED"]
        unavailable_count = sum(item["status"] == "UNAVAILABLE" for item in queried_secondary)
        if queried_secondary and unavailable_count == len(queried_secondary):
            no_candidates_reason = "secondary_sources_unavailable"
        elif unavailable_count:
            no_candidates_reason = "some_secondary_sources_unavailable_no_matches"
        else:
            no_candidates_reason = "no_queried_source_matches"
    return {
        "status": "SECONDARY_CANDIDATES" if candidates else "NO_CANDIDATES",
        "primary_source": "microsoft-winget-source2",
        "fallback_source": "scoop+npm",
        "fallback_attempted": True,
        "no_candidates_reason": no_candidates_reason,
        "install_authorized": False,
        "candidates": candidates,
        "source_results": source_results,
        "diagnostic_source_results": diagnostic_source_results,
    }


def _elapsed_ms(started_at: float) -> int:
    return max(0, round((time.perf_counter() - started_at) * 1000))
