"""Authenticated read-only secondary software discovery endpoint."""
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .runtime_diagnostics import emit_event
from .secondary_software_discovery import (
    NpmDiscovery,
    ScoopDiscovery,
    SecondaryDiscoveryError,
)
from .software_catalog import CatalogUnavailable, MicrosoftWinGetCatalogIndex
from .software_discovery_orchestrator import search_catalog_first

router = APIRouter()
_scoop = ScoopDiscovery()
_npm = NpmDiscovery()
_catalog = MicrosoftWinGetCatalogIndex()


class SecondaryDiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    query: str = Field(min_length=2, max_length=80)
    source: Literal["scoop", "npm"]
    limit: int = Field(default=5, ge=1, le=10)
    explicit_node_intent: bool = False

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        return " ".join(value.split())


@router.post("/api/software/discovery/secondary")
def discover_secondary_software(payload: SecondaryDiscoveryRequest, request: Request) -> dict:
    """Return metadata-only candidates; never creates installer evidence or jobs."""
    try:
        if payload.source == "scoop":
            candidates = _scoop.search(payload.query, limit=payload.limit)
        else:
            candidates = _npm.search(
                payload.query,
                limit=payload.limit,
                explicit_node_intent=payload.explicit_node_intent,
            )
    except SecondaryDiscoveryError:
        emit_event(
            event_code="SECONDARY_DISCOVERY_FAILED",
            component="software_discovery",
            stage="secondary_catalog_lookup",
            correlation=getattr(request.state, "correlation_id", "unknown"),
            severity="WARNING",
            fields={"source": payload.source, "failure_code": "secondary_source_unavailable"},
        )
        raise HTTPException(status_code=503, detail={
            "code": "secondary_discovery_unavailable",
            "source": payload.source,
        }) from None
    emit_event(
        event_code="SECONDARY_DISCOVERY_COMPLETED",
        component="software_discovery",
        stage="secondary_catalog_lookup",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={"source": payload.source, "candidate_count": len(candidates)},
    )
    return {
        "status": "SECONDARY_CANDIDATES",
        "source": payload.source,
        "install_authorized": False,
        "candidates": [candidate.model_dump(mode="json") for candidate in candidates],
    }



class DiscoveryOrchestrationRequest(BaseModel):
    """Search WinGet first, then read-only secondary sources on an empty result."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query: str = Field(min_length=2, max_length=80)
    limit: int = Field(default=5, ge=1, le=10)
    explicit_node_intent: bool = False

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        return " ".join(value.split())


@router.post("/api/software/discovery/search-all")
def discover_software_across_sources(
    payload: DiscoveryOrchestrationRequest,
    request: Request,
) -> dict:
    """Search trusted WinGet catalog first; fall back only after a valid empty result."""
    started_at = time.perf_counter()
    try:
        result = search_catalog_first(
            payload.query,
            limit=payload.limit,
            explicit_node_intent=payload.explicit_node_intent,
            catalog=_catalog,
            scoop=_scoop,
            npm=_npm,
        )
    except CatalogUnavailable as exc:
        emit_event(
            event_code="MULTI_SOURCE_PRIMARY_UNAVAILABLE",
            component="software_discovery",
            stage="primary_catalog_lookup",
            correlation=getattr(request.state, "correlation_id", "unknown"),
            severity="ERROR",
            fields={
                "query": payload.query,
                "source": "microsoft-winget-source2",
                "failure_code": exc.failure_code,
                "duration_ms": _elapsed_ms(started_at),
            },
        )
        raise HTTPException(
            status_code=503,
            detail={"code": "primary_catalog_unavailable", "source": "microsoft-winget-source2"},
        ) from None
    correlation = getattr(request.state, "correlation_id", "unknown")
    for source_result in result["diagnostic_source_results"]:
        emit_event(
            event_code="MULTI_SOURCE_SOURCE_COMPLETED",
            component="software_discovery",
            stage="source_lookup",
            correlation=correlation,
            severity="WARNING" if source_result["status"] == "UNAVAILABLE" else "INFO",
            fields={"query": payload.query, **source_result},
        )
    for candidate in result["candidates"]:
        emit_event(
            event_code="MULTI_SOURCE_CANDIDATE",
            component="software_discovery",
            stage="candidate_metadata",
            correlation=correlation,
            fields={
                "query": payload.query,
                "source": candidate.get("source"),
                "source_id": candidate.get("source_id") or candidate.get("package_id"),
                "candidate_name": candidate.get("name") or candidate.get("package_name"),
                "candidate_version": candidate.get("version") or candidate.get("latest_version"),
                "package_id": candidate.get("package_id"),
                "source_url": candidate.get("source_url"),
            },
        )
    emit_event(
        event_code="MULTI_SOURCE_DISCOVERY_COMPLETED",
        component="software_discovery",
        stage="multi_source_lookup",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={
            "query": payload.query,
            "status": result["status"],
            "candidate_count": len(result["candidates"]),
            "primary_source": result["primary_source"],
            "fallback_source": result["fallback_source"],
            "fallback_attempted": result["fallback_attempted"],
            "no_candidates_reason": result["no_candidates_reason"],
            "duration_ms": _elapsed_ms(started_at),
        },
    )
    return {
        key: value
        for key, value in result.items()
        if key not in {"diagnostic_source_results", "fallback_source", "no_candidates_reason"}
    }


def _elapsed_ms(started_at: float) -> int:
    return max(0, round((time.perf_counter() - started_at) * 1000))
