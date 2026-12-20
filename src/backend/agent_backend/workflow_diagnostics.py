"""Fixed, bounded Workflow Run failure diagnostics (AWF-C12-D).

No free-text message, exception, log, input, output, prompt, provider, command-line,
or path fields are defined here. Only stable backend-owned codes are permitted.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

WORKFLOW_DIAGNOSTIC_RETENTION = timedelta(days=7)

FailureCode = Literal[
    "EXECUTION_PLAN_INVALID",
    "NODE_EXECUTION_REJECTED",
    "NODE_TIMEOUT",
    "WORKFLOW_TIMEOUT",
    "WORKER_INTERRUPTED",
    "WORKER_FAILURE",
]
FailureStage = Literal[
    "WORKFLOW_VALIDATION",
    "NODE_EXECUTION",
    "WORKFLOW_EXECUTION",
    "RECOVERY",
]
RemediationCode = Literal[
    "REVIEW_WORKFLOW_DEFINITION",
    "CHECK_NODE_CONFIGURATION",
    "REDUCE_NODE_WORK",
    "INSPECT_WORKFLOW_DURATION",
    "REVIEW_UNKNOWN_RUN",
    "RETRY_AFTER_INSPECTION",
]


class WorkflowFailureDiagnostic(BaseModel):
    """Allowlisted failure metadata with a fixed seven-day lifetime."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    workflow_run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    node_id: str | None = Field(default=None, min_length=1, max_length=64)
    failure_code: FailureCode
    stage: FailureStage
    remediation_code: RemediationCode
    occurred_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def validate_retention_window(self) -> WorkflowFailureDiagnostic:
        if (
            self.occurred_at.tzinfo is None
            or self.occurred_at.utcoffset() is None
            or self.expires_at.tzinfo is None
            or self.expires_at.utcoffset() is None
        ):
            raise ValueError("diagnostic timestamps must be timezone-aware")
        occurred = self.occurred_at.astimezone(UTC)
        expires = self.expires_at.astimezone(UTC)
        if expires - occurred != WORKFLOW_DIAGNOSTIC_RETENTION:
            raise ValueError("diagnostic retention must be exactly seven days")
        return self


def create_workflow_failure_diagnostic(
    *,
    workflow_run_id: str,
    failure_code: FailureCode,
    stage: FailureStage,
    remediation_code: RemediationCode,
    node_id: str | None = None,
    now: datetime,
) -> WorkflowFailureDiagnostic:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("diagnostic timestamp must be timezone-aware")
    occurred_at = now.astimezone(UTC)
    return WorkflowFailureDiagnostic(
        workflow_run_id=workflow_run_id,
        node_id=node_id,
        failure_code=failure_code,
        stage=stage,
        remediation_code=remediation_code,
        occurred_at=occurred_at,
        expires_at=occurred_at + WORKFLOW_DIAGNOSTIC_RETENTION,
    )
