"""Authenticated read-only secondary software discovery endpoint."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .runtime_diagnostics import emit_event
from .software_catalog import CatalogUnavailable, MicrosoftWinGetCatalogIndex
from .software_discovery_orchestrator import search_catalog_first
from .secondary_software_discovery import (
    NpmDiscovery,
    ScoopDiscovery,
    SecondaryDiscoveryError,
)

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
    except SecondaryDiscoveryError as exc:
        emit_event(
            event_code="SECONDARY_DISCOVERY_FAILED",
            component="software_discovery",
            stage="secondary_catalog_lookup",
            correlation=getattr(request.state, "correlation_id", "unknown"),
            severity="WARNING",
            fields={"source": payload.source, "failure_code": str(exc)},
        )
        raise HTTPException(status_code=503, detail={
            "code": "secondary_discovery_unavailable",
            "source": payload.source,
            "failure_code": str(exc),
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
            fields={"source": "microsoft-winget-source2", "failure_code": exc.failure_code},
        )
        raise HTTPException(
            status_code=503,
            detail={"code": "primary_catalog_unavailable", "source": "microsoft-winget-source2"},
        ) from None
    emit_event(
        event_code="MULTI_SOURCE_DISCOVERY_COMPLETED",
        component="software_discovery",
        stage="multi_source_lookup",
        correlation=getattr(request.state, "correlation_id", "unknown"),
        fields={
            "status": result["status"],
            "candidate_count": len(result["candidates"]),
            "fallback_attempted": result["fallback_attempted"],
        },
    )
    return result
