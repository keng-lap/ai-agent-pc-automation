"""Authenticated read-only secondary software discovery endpoint."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .runtime_diagnostics import emit_event
from .secondary_software_discovery import (
    NpmDiscovery,
    ScoopDiscovery,
    SecondaryDiscoveryError,
)

router = APIRouter()
_scoop = ScoopDiscovery()
_npm = NpmDiscovery()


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
