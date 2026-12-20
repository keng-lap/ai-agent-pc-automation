"""Owner-scoped Workflow Definition and bounded Workflow Run API.

Definition lifecycle operations persist metadata only. Run endpoints create and
read durable snapshots, explicitly queue fixed pure-control workflows, and
record cancellation; capability nodes remain unavailable.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .auth_api import require_session
from .oidc import SessionPrincipal
from .workflow_contract import (
    NodeDefinition,
    NodeRunRecord,
    NodeType,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowRunEvent,
    WorkflowRunSnapshot,
    WorkflowRunState,
)
from .workflow_definition_store import (
    SQLiteWorkflowDefinitionStore,
    WorkflowDefinitionCommittedButUnverified,
    WorkflowDefinitionConflict,
    WorkflowDefinitionNotFound,
    WorkflowDefinitionStoreUnavailable,
    WorkflowMonitorGroupCommittedButUnverified,
    WorkflowMonitorGroupConflict,
    WorkflowMonitorGroupNotFound,
    WorkflowRunCommittedButUnverified,
    WorkflowRunConflict,
    WorkflowRunNotFound,
)
from .workflow_diagnostics import WorkflowFailureDiagnostic
from .workflow_node_registry import (
    NODE_REGISTRY_VERSION,
    NodeRegistryEntry,
    NodeRegistryError,
    build_execution_plan,
    list_node_registry,
)

router = APIRouter()
_DEFINITION_ID_PATTERN = r"^[0-9a-f]{32}$"
_IDEMPOTENCY_PATTERN = r"^[A-Za-z0-9._:-]{16,128}$"
WorkflowMonitorGroupState = Literal[
    "CREATED", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "UNKNOWN"
]


class WorkflowNodeRegistryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    registry_version: str = Field(pattern=r"^[1-9][0-9]*\.[0-9]+$")
    nodes: list[NodeRegistryEntry] = Field(min_length=1, max_length=16)


class WorkflowDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=120)
    nodes: tuple[NodeDefinition, ...] = Field(min_length=2, max_length=100)
    edges: tuple[WorkflowEdge, ...] = Field(max_length=200)

    @model_validator(mode="before")
    @classmethod
    def normalize_json_arrays(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        nodes = normalized.get("nodes")
        if isinstance(nodes, list):
            normalized_nodes = []
            for node in nodes:
                if not isinstance(node, dict):
                    normalized_nodes.append(node)
                    continue
                node_data = dict(node)
                if isinstance(node_data.get("type_id"), str):
                    node_data["type_id"] = NodeType(node_data["type_id"])
                if isinstance(node_data.get("ports"), list):
                    node_data["ports"] = tuple(node_data["ports"])
                normalized_nodes.append(node_data)
            normalized["nodes"] = tuple(normalized_nodes)
        edges = normalized.get("edges")
        if isinstance(edges, list):
            normalized["edges"] = tuple(edges)
        return normalized


class WorkflowVersionRequest(WorkflowDraftRequest):
    expected_version: int = Field(ge=1)


class WorkflowLifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected_lifecycle_version: int = Field(ge=0)


class EmptyWorkflowRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class WorkflowEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sequence: int = Field(ge=1)
    event_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    version: int = Field(ge=1)
    event_type: Literal[
        "CREATED", "VERSION_CREATED", "PUBLISHED", "ACTIVATED", "DEACTIVATED"
    ]
    occurred_at: str = Field(min_length=20, max_length=40)


class WorkflowVersionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    definition: WorkflowDefinition
    lifecycle_status: Literal["DRAFT", "PUBLISHED", "ACTIVE"]
    lifecycle_version: int = Field(ge=0)
    created_at: str = Field(min_length=20, max_length=40)
    updated_at: str = Field(min_length=20, max_length=40)
    published_at: str | None = Field(default=None, max_length=40)
    activated_at: str | None = Field(default=None, max_length=40)
    current_version: int = Field(ge=1)
    active_version: int | None = Field(default=None, ge=1)
    events: list[WorkflowEventResponse] = Field(max_length=50)


class WorkflowListItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    definition_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    name: str = Field(min_length=1, max_length=120)
    current_version: int = Field(ge=1)
    lifecycle_status: Literal["DRAFT", "PUBLISHED", "ACTIVE"]
    active_version: int | None = Field(default=None, ge=1)
    updated_at: str = Field(min_length=20, max_length=40)


class WorkflowListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflows: list[WorkflowListItem] = Field(max_length=25)



class WorkflowRunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    definition_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    definition_version: int = Field(ge=1)


class WorkflowRunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow_run_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    owner_id: str = Field(min_length=1, max_length=128)
    definition_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    definition_version: int = Field(ge=1)
    definition_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: Literal["CREATED", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "UNKNOWN"]
    version: int = Field(ge=0)
    created_at: str = Field(min_length=20, max_length=40)
    updated_at: str = Field(min_length=20, max_length=40)


class WorkflowRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow_run: WorkflowRunSummary
    snapshot: WorkflowRunSnapshot
    definition_snapshot: WorkflowDefinition
    events: list[WorkflowRunEvent] = Field(max_length=500)


class WorkflowRunNodesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node_runs: list[NodeRunRecord] = Field(max_length=100)


class WorkflowRunMonitorListItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow_run_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    definition_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    definition_version: int = Field(ge=1)
    definition_name: str = Field(min_length=1, max_length=120)
    state: Literal["CREATED", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "UNKNOWN"]
    version: int = Field(ge=0)
    created_at: str = Field(min_length=20, max_length=40)
    updated_at: str = Field(min_length=20, max_length=40)
    node_count: int = Field(ge=2, le=100)


class WorkflowRunMonitorListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    runs: list[WorkflowRunMonitorListItem] = Field(max_length=25)


class WorkflowRunMonitorNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node_id: str = Field(min_length=1, max_length=64)
    type_id: NodeType
    label: str = Field(min_length=1, max_length=120)


class WorkflowRunMonitorDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    definition_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    nodes: list[WorkflowRunMonitorNode] = Field(min_length=2, max_length=100)


class WorkflowRunMonitorNodeRun(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node_run_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    workflow_run_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    node_id: str = Field(min_length=1, max_length=64)
    state: Literal["PENDING", "READY", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED", "UNKNOWN"]
    version: int = Field(ge=0)


class WorkflowRunMonitorSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow_run_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    definition_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    definition_version: int = Field(ge=1)
    state: Literal["CREATED", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "UNKNOWN"]
    version: int = Field(ge=0)
    created_at: str = Field(min_length=20, max_length=40)
    updated_at: str = Field(min_length=20, max_length=40)


class WorkflowRunMonitorFailureDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    failure_code: Literal[
        "EXECUTION_PLAN_INVALID",
        "NODE_EXECUTION_REJECTED",
        "NODE_TIMEOUT",
        "WORKFLOW_TIMEOUT",
        "WORKER_INTERRUPTED",
        "WORKER_FAILURE",
    ]
    stage: Literal[
        "WORKFLOW_VALIDATION",
        "NODE_EXECUTION",
        "WORKFLOW_EXECUTION",
        "RECOVERY",
    ]
    node_id: str | None = Field(default=None, min_length=1, max_length=64)
    remediation_code: Literal[
        "REVIEW_WORKFLOW_DEFINITION",
        "CHECK_NODE_CONFIGURATION",
        "REDUCE_NODE_WORK",
        "INSPECT_WORKFLOW_DURATION",
        "REVIEW_UNKNOWN_RUN",
        "RETRY_AFTER_INSPECTION",
    ]
    occurred_at: str = Field(min_length=20, max_length=40)
    expires_at: str = Field(min_length=20, max_length=40)


class WorkflowRunMonitorDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow_run: WorkflowRunMonitorSummary
    definition: WorkflowRunMonitorDefinition
    node_runs: list[WorkflowRunMonitorNodeRun] = Field(max_length=100)
    events: list[WorkflowRunEvent] = Field(max_length=100)
    events_truncated: bool
    failure_diagnostic: WorkflowRunMonitorFailureDiagnostic | None = None


class WorkflowMonitorGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=60)
    kind: Literal["manual", "state"]
    run_ids: list[str] = Field(default_factory=list, max_length=100)
    state: WorkflowMonitorGroupState | None = None

    @model_validator(mode="after")
    def validate_group_shape(self):
        if len(set(self.run_ids)) != len(self.run_ids):
            raise ValueError("monitor group run IDs must be unique")
        if any(
            len(run_id) != 32
            or any(character not in "0123456789abcdef" for character in run_id)
            for run_id in self.run_ids
        ):
            raise ValueError("monitor group run ID is invalid")
        if self.kind == "manual":
            if not self.run_ids or self.state is not None:
                raise ValueError("manual groups require run IDs and no state")
        elif self.run_ids or self.state is None:
            raise ValueError("state groups require one state and no run IDs")
        return self


class WorkflowMonitorGroupUpdateRequest(WorkflowMonitorGroupRequest):
    expected_version: int = Field(ge=1)


class WorkflowMonitorGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    group_id: str = Field(pattern=_DEFINITION_ID_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["manual", "state"]
    run_ids: list[str] = Field(max_length=100)
    state: WorkflowMonitorGroupState | None
    version: int = Field(ge=1)
    created_at: str = Field(min_length=20, max_length=40)
    updated_at: str = Field(min_length=20, max_length=40)


class WorkflowMonitorGroupListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    groups: list[WorkflowMonitorGroupResponse] = Field(max_length=50)


_MONITOR_EVENT_MESSAGES = {
    "workflow.created": "Workflow run created",
    "workflow.queued": "Workflow run queued",
    "workflow.running": "Workflow run started",
    "workflow.succeeded": "Workflow run succeeded",
    "workflow.failed": "Workflow run failed",
    "workflow.cancelled": "Workflow run cancelled",
    "workflow.cancel_requested": "Workflow cancellation requested",
    "workflow.unknown": "Workflow run outcome unknown",
    "node.ready": "Workflow node ready",
    "node.running": "Workflow node started",
    "node.succeeded": "Workflow node succeeded",
    "node.failed": "Workflow node failed",
    "node.skipped": "Workflow node skipped",
    "node.unknown": "Workflow node outcome unknown",
}

def _store(request: Request) -> SQLiteWorkflowDefinitionStore:
    store = getattr(request.app.state, "workflow_definition_store", None)
    if store is not None:
        return store
    path = getattr(request.app.state, "workflow_definition_store_path", None)
    lock = getattr(request.app.state, "workflow_definition_store_lock", None)
    if path is None or lock is None:
        raise HTTPException(
            status_code=503,
            detail="Workflow definition storage is unavailable.",
        )
    with lock:
        store = getattr(request.app.state, "workflow_definition_store", None)
        if store is None:
            try:
                store = SQLiteWorkflowDefinitionStore(path)
            except WorkflowDefinitionStoreUnavailable:
                raise HTTPException(
                    status_code=503,
                    detail="Workflow definition storage is unavailable.",
                ) from None
            request.app.state.workflow_definition_store = store
    return store


def _version_response(record: dict) -> WorkflowVersionResponse:
    payload = dict(record)
    payload["definition"] = WorkflowDefinition.model_validate_json(
        json.dumps(payload["definition"], ensure_ascii=False, allow_nan=False)
    )
    return WorkflowVersionResponse(**payload)


def _raise_store_error(exc: Exception) -> None:
    if isinstance(exc, WorkflowDefinitionNotFound):
        raise HTTPException(status_code=404, detail="Workflow definition not found.") from None
    if isinstance(exc, WorkflowDefinitionConflict):
        raise HTTPException(
            status_code=409,
            detail="Workflow definition version or state conflict.",
        ) from None
    if isinstance(exc, WorkflowDefinitionCommittedButUnverified):
        raise HTTPException(
            status_code=503,
            detail=(
                "Workflow definition write may have committed. Retrieve the definition "
                "before retrying the operation."
            ),
        ) from None
    if isinstance(exc, WorkflowDefinitionStoreUnavailable):
        raise HTTPException(
            status_code=503,
            detail="Workflow definition storage is unavailable.",
        ) from None
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail="Workflow definition is invalid.") from None
    raise exc


@router.get(
    "/api/workflow-node-registry",
    response_model=WorkflowNodeRegistryResponse,
)
def get_workflow_node_registry(
    _principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowNodeRegistryResponse:
    """Return the authenticated, read-only backend-owned node contract catalog."""
    return WorkflowNodeRegistryResponse(
        registry_version=NODE_REGISTRY_VERSION,
        nodes=list(list_node_registry()),
    )


@router.post(
    "/api/workflows",
    response_model=WorkflowVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow(
    body: WorkflowDraftRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=16,
            max_length=128,
            pattern=_IDEMPOTENCY_PATTERN,
        ),
    ],
) -> WorkflowVersionResponse:
    try:
        result = _store(request).create_draft(
            owner_id=principal.owner_sub,
            name=body.name,
            nodes=body.nodes,
            edges=body.edges,
            idempotency_key=idempotency_key,
        )
        return _version_response(result)
    except (
        WorkflowDefinitionNotFound,
        WorkflowDefinitionConflict,
        WorkflowDefinitionCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_store_error(exc)


@router.get("/api/workflows", response_model=WorkflowListResponse)
def list_workflows(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    limit: int = Query(default=25, ge=1, le=25),
) -> WorkflowListResponse:
    try:
        return WorkflowListResponse(
            workflows=_store(request).list_for_owner(principal.owner_sub, limit=limit)
        )
    except WorkflowDefinitionStoreUnavailable as exc:
        _raise_store_error(exc)
    except ValueError as exc:
        _raise_store_error(exc)


@router.get(
    "/api/workflows/{definition_id}",
    response_model=WorkflowVersionResponse,
)
def get_workflow(
    definition_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    version: int | None = Query(default=None, ge=1),
) -> WorkflowVersionResponse:
    try:
        return _version_response(
            _store(request).get_for_owner(
                definition_id,
                principal.owner_sub,
                version=version,
            )
        )
    except (
        WorkflowDefinitionNotFound,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_store_error(exc)


@router.post(
    "/api/workflows/{definition_id}/versions",
    response_model=WorkflowVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow_version(
    definition_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    body: WorkflowVersionRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=16, max_length=128, pattern=_IDEMPOTENCY_PATTERN),
    ],
) -> WorkflowVersionResponse:
    try:
        result = _store(request).create_version(
            definition_id,
            owner_id=principal.owner_sub,
            expected_version=body.expected_version,
            name=body.name,
            nodes=body.nodes,
            edges=body.edges,
            idempotency_key=idempotency_key,
        )
        return _version_response(result)
    except (
        WorkflowDefinitionNotFound,
        WorkflowDefinitionConflict,
        WorkflowDefinitionCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_store_error(exc)


def _lifecycle_response(
    request: Request,
    principal: SessionPrincipal,
    definition_id: str,
    version: int,
    expected_lifecycle_version: int,
    operation: Literal["publish", "activate", "deactivate"],
) -> WorkflowVersionResponse:
    try:
        store = _store(request)
        method = {
            "publish": store.publish,
            "activate": store.activate,
            "deactivate": store.deactivate,
        }[operation]
        return _version_response(
            method(
                definition_id,
                version,
                owner_id=principal.owner_sub,
                expected_lifecycle_version=expected_lifecycle_version,
            )
        )
    except (
        WorkflowDefinitionNotFound,
        WorkflowDefinitionConflict,
        WorkflowDefinitionCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_store_error(exc)


@router.post(
    "/api/workflows/{definition_id}/versions/{version}/publish",
    response_model=WorkflowVersionResponse,
)
def publish_workflow(
    definition_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    version: Annotated[int, Path(ge=1)],
    body: WorkflowLifecycleRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowVersionResponse:
    return _lifecycle_response(
        request, principal, definition_id, version,
        body.expected_lifecycle_version, "publish",
    )


@router.post(
    "/api/workflows/{definition_id}/versions/{version}/activate",
    response_model=WorkflowVersionResponse,
)
def activate_workflow(
    definition_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    version: Annotated[int, Path(ge=1)],
    body: WorkflowLifecycleRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowVersionResponse:
    return _lifecycle_response(
        request, principal, definition_id, version,
        body.expected_lifecycle_version, "activate",
    )


@router.post(
    "/api/workflows/{definition_id}/versions/{version}/deactivate",
    response_model=WorkflowVersionResponse,
)
def deactivate_workflow(
    definition_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    version: Annotated[int, Path(ge=1)],
    body: WorkflowLifecycleRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowVersionResponse:
    return _lifecycle_response(
        request, principal, definition_id, version,
        body.expected_lifecycle_version, "deactivate",
    )


def _run_response(record: dict) -> WorkflowRunResponse:
    payload = dict(record)
    payload.pop("node_runs", None)
    payload.pop("failure_diagnostic", None)
    payload["snapshot"] = WorkflowRunSnapshot.model_validate_json(
        json.dumps(payload["snapshot"], ensure_ascii=False, allow_nan=False)
    )
    payload["definition_snapshot"] = WorkflowDefinition.model_validate_json(
        json.dumps(payload["definition_snapshot"], ensure_ascii=False, allow_nan=False)
    )
    payload["events"] = [
        WorkflowRunEvent.model_validate_json(
            json.dumps(event, ensure_ascii=False, allow_nan=False)
        )
        for event in payload["events"]
    ]
    return WorkflowRunResponse(**payload)


def _raise_run_store_error(exc: Exception) -> None:
    if isinstance(exc, WorkflowRunNotFound):
        raise HTTPException(status_code=404, detail="Workflow run not found.") from None
    if isinstance(exc, WorkflowRunConflict):
        raise HTTPException(
            status_code=409,
            detail="Workflow run precondition or idempotency conflict.",
        ) from None
    if isinstance(exc, WorkflowRunCommittedButUnverified):
        raise HTTPException(
            status_code=503,
            detail=(
                "Workflow run write may have committed. Retrieve the run "
                "before retrying the operation."
            ),
        ) from None
    if isinstance(exc, WorkflowDefinitionStoreUnavailable):
        raise HTTPException(
            status_code=503,
            detail="Workflow run storage is unavailable.",
        ) from None
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail="Workflow run request is invalid.") from None
    raise exc


def _raise_monitor_group_store_error(exc: Exception) -> None:
    if isinstance(exc, (WorkflowMonitorGroupNotFound, WorkflowRunNotFound)):
        raise HTTPException(
            status_code=404, detail="Workflow Monitor group or member not found."
        ) from None
    if isinstance(exc, WorkflowMonitorGroupConflict):
        raise HTTPException(
            status_code=409, detail="Workflow Monitor group conflict."
        ) from None
    if isinstance(exc, WorkflowMonitorGroupCommittedButUnverified):
        raise HTTPException(
            status_code=503,
            detail="Workflow Monitor group write may have committed. Retrieve groups before retrying.",
        ) from None
    if isinstance(exc, WorkflowDefinitionStoreUnavailable):
        raise HTTPException(
            status_code=503, detail="Workflow Monitor group storage is unavailable."
        ) from None
    if isinstance(exc, (ValueError, TypeError)):
        raise HTTPException(
            status_code=422, detail="Workflow Monitor group request is invalid."
        ) from None
    raise exc


@router.get(
    "/api/workflow-monitor-groups",
    response_model=WorkflowMonitorGroupListResponse,
)
def list_workflow_monitor_groups(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowMonitorGroupListResponse:
    try:
        groups = _store(request).list_monitor_groups_for_owner(principal.owner_sub)
        return WorkflowMonitorGroupListResponse(
            groups=[WorkflowMonitorGroupResponse(**group) for group in groups]
        )
    except (WorkflowDefinitionStoreUnavailable, ValueError, TypeError) as exc:
        _raise_monitor_group_store_error(exc)


@router.post(
    "/api/workflow-monitor-groups",
    response_model=WorkflowMonitorGroupResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow_monitor_group(
    body: WorkflowMonitorGroupRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=16, max_length=128, pattern=_IDEMPOTENCY_PATTERN),
    ],
) -> WorkflowMonitorGroupResponse:
    try:
        group = _store(request).create_monitor_group(
            owner_id=principal.owner_sub,
            name=body.name,
            kind=body.kind,
            run_ids=body.run_ids,
            state=body.state,
            idempotency_key=idempotency_key,
        )
        return WorkflowMonitorGroupResponse(**group)
    except (
        WorkflowMonitorGroupConflict,
        WorkflowMonitorGroupNotFound,
        WorkflowRunNotFound,
        WorkflowMonitorGroupCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
        TypeError,
    ) as exc:
        _raise_monitor_group_store_error(exc)


@router.put(
    "/api/workflow-monitor-groups/{group_id}",
    response_model=WorkflowMonitorGroupResponse,
)
def update_workflow_monitor_group(
    group_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    body: WorkflowMonitorGroupUpdateRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowMonitorGroupResponse:
    try:
        group = _store(request).update_monitor_group(
            owner_id=principal.owner_sub,
            group_id=group_id,
            expected_version=body.expected_version,
            name=body.name,
            kind=body.kind,
            run_ids=body.run_ids,
            state=body.state,
        )
        return WorkflowMonitorGroupResponse(**group)
    except (
        WorkflowMonitorGroupConflict,
        WorkflowMonitorGroupNotFound,
        WorkflowRunNotFound,
        WorkflowMonitorGroupCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
        TypeError,
    ) as exc:
        _raise_monitor_group_store_error(exc)


@router.delete(
    "/api/workflow-monitor-groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_workflow_monitor_group(
    group_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> Response:
    try:
        _store(request).delete_monitor_group(
            owner_id=principal.owner_sub, group_id=group_id
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except (
        WorkflowMonitorGroupNotFound,
        WorkflowMonitorGroupCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_monitor_group_store_error(exc)


@router.get(
    "/api/workflow-runs",
    response_model=WorkflowRunMonitorListResponse,
)
def list_workflow_runs_for_monitor(
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    limit: Annotated[int, Query(ge=1, le=25)] = 25,
) -> WorkflowRunMonitorListResponse:
    try:
        records = _store(request).list_runs_for_owner(principal.owner_sub, limit=limit)
        runs = []
        for record in records:
            definition = WorkflowDefinition.model_validate_json(
                json.dumps(record["definition_snapshot"], ensure_ascii=False, allow_nan=False)
            )
            workflow_run = record["workflow_run"]
            runs.append(
                WorkflowRunMonitorListItem(
                    workflow_run_id=workflow_run["workflow_run_id"],
                    definition_id=workflow_run["definition_id"],
                    definition_version=workflow_run["definition_version"],
                    definition_name=definition.name,
                    state=workflow_run["state"],
                    version=workflow_run["version"],
                    created_at=workflow_run["created_at"],
                    updated_at=workflow_run["updated_at"],
                    node_count=len(definition.nodes),
                )
            )
        return WorkflowRunMonitorListResponse(runs=runs)
    except (
        WorkflowRunNotFound,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)


@router.post(
    "/api/workflow-runs",
    response_model=WorkflowRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow_run(
    body: WorkflowRunCreateRequest,
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=16,
            max_length=128,
            pattern=_IDEMPOTENCY_PATTERN,
        ),
    ],
) -> WorkflowRunResponse:
    try:
        return _run_response(
            _store(request).create_run(
                body.definition_id,
                body.definition_version,
                owner_id=principal.owner_sub,
                idempotency_key=idempotency_key,
            )
        )
    except (
        WorkflowRunNotFound,
        WorkflowRunConflict,
        WorkflowRunCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)



@router.post(
    "/api/workflow-runs/{workflow_run_id}/queue",
    response_model=WorkflowRunResponse,
)
def queue_workflow_run(
    workflow_run_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    body: EmptyWorkflowRunRequest,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowRunResponse:
    try:
        store = _store(request)
        record = store.get_run_for_owner(workflow_run_id, principal.owner_sub)
        definition = WorkflowDefinition.model_validate_json(
            json.dumps(record["definition_snapshot"], ensure_ascii=False, allow_nan=False)
        )
        # Validate the complete graph and every fixed node implementation before
        # changing CREATED to QUEUED. Unsupported capability nodes fail closed.
        build_execution_plan(definition)
        return _run_response(
            store.transition_run_state(
                workflow_run_id,
                WorkflowRunState.QUEUED,
                owner_id=principal.owner_sub,
                expected_version=record["workflow_run"]["version"],
            )
        )
    except NodeRegistryError:
        raise HTTPException(
            status_code=409,
            detail="Workflow contains unsupported or invalid node definitions.",
        ) from None
    except (
        WorkflowRunNotFound,
        WorkflowRunConflict,
        WorkflowRunCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)


@router.post(
    "/api/workflow-runs/{workflow_run_id}/cancel",
    response_model=WorkflowRunResponse,
)
def cancel_workflow_run(
    workflow_run_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    body: EmptyWorkflowRunRequest,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowRunResponse:
    try:
        return _run_response(
            _store(request).request_run_cancellation(
                workflow_run_id, owner_id=principal.owner_sub
            )
        )
    except (
        WorkflowRunNotFound,
        WorkflowRunConflict,
        WorkflowRunCommittedButUnverified,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)

@router.get(
    "/api/workflow-runs/{workflow_run_id}",
    response_model=WorkflowRunResponse,
)
def get_workflow_run(
    workflow_run_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowRunResponse:
    try:
        return _run_response(
            _store(request).get_run_for_owner(workflow_run_id, principal.owner_sub)
        )
    except (
        WorkflowRunNotFound,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)


@router.get(
    "/api/workflow-runs/{workflow_run_id}/monitor",
    response_model=WorkflowRunMonitorDetailResponse,
)
def get_workflow_run_monitor_detail(
    workflow_run_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowRunMonitorDetailResponse:
    try:
        record = _store(request).get_run_for_owner(workflow_run_id, principal.owner_sub)
        definition = WorkflowDefinition.model_validate_json(
            json.dumps(record["definition_snapshot"], ensure_ascii=False, allow_nan=False)
        )
        workflow_run = record["workflow_run"]
        node_runs = [
            NodeRunRecord.model_validate_json(
                json.dumps(item, ensure_ascii=False, allow_nan=False)
            )
            for item in record["node_runs"]
        ]
        node_run_ids = {item.node_run_id for item in node_runs}
        diagnostic_payload = record.get("failure_diagnostic")
        failure_diagnostic = None
        if diagnostic_payload is not None:
            try:
                diagnostic = WorkflowFailureDiagnostic.model_validate_json(
                    json.dumps(diagnostic_payload, ensure_ascii=False, allow_nan=False)
                )
            except ValueError:
                raise HTTPException(
                    status_code=503,
                    detail="Workflow run monitor data is unavailable.",
                ) from None
            if (
                diagnostic.workflow_run_id != workflow_run_id
                or (
                    diagnostic.node_id is not None
                    and diagnostic.node_id not in {node.node_id for node in definition.nodes}
                )
            ):
                raise HTTPException(
                    status_code=503,
                    detail="Workflow run monitor data is unavailable.",
                )
            failure_diagnostic = WorkflowRunMonitorFailureDiagnostic(
                failure_code=diagnostic.failure_code,
                stage=diagnostic.stage,
                node_id=diagnostic.node_id,
                remediation_code=diagnostic.remediation_code,
                occurred_at=diagnostic.occurred_at.isoformat(),
                expires_at=diagnostic.expires_at.isoformat(),
            )
        events = [
            WorkflowRunEvent.model_validate_json(
                json.dumps(item, ensure_ascii=False, allow_nan=False)
            )
            for item in record["events"]
        ]
        if (
            {item.node_id for item in node_runs} != {node.node_id for node in definition.nodes}
            or any(item.workflow_run_id != workflow_run_id for item in node_runs)
            or any(
                event.workflow_run_id != workflow_run_id
                or event.event_type not in _MONITOR_EVENT_MESSAGES
                or event.message != _MONITOR_EVENT_MESSAGES.get(event.event_type)
                or (event.event_type.startswith("node.") and event.node_run_id is None)
                or (event.event_type.startswith("workflow.") and event.node_run_id is not None)
                or (event.node_run_id is not None and event.node_run_id not in node_run_ids)
                for event in events
            )
        ):
            raise HTTPException(
                status_code=503,
                detail="Workflow run monitor data is unavailable.",
            )
        event_limit = 100
        events_truncated = len(events) > event_limit
        return WorkflowRunMonitorDetailResponse(
            workflow_run=WorkflowRunMonitorSummary(
                workflow_run_id=workflow_run["workflow_run_id"],
                definition_id=workflow_run["definition_id"],
                definition_version=workflow_run["definition_version"],
                state=workflow_run["state"],
                version=workflow_run["version"],
                created_at=workflow_run["created_at"],
                updated_at=workflow_run["updated_at"],
            ),
            definition=WorkflowRunMonitorDefinition(
                definition_id=definition.definition_id,
                version=definition.version,
                name=definition.name,
                nodes=[
                    WorkflowRunMonitorNode(
                        node_id=node.node_id,
                        type_id=node.type_id,
                        label=node.label,
                    )
                    for node in definition.nodes
                ],
            ),
            node_runs=[
                WorkflowRunMonitorNodeRun(
                    node_run_id=item.node_run_id,
                    workflow_run_id=item.workflow_run_id,
                    node_id=item.node_id,
                    state=item.state.value,
                    version=item.version,
                )
                for item in node_runs
            ],
            events=events[-event_limit:],
            events_truncated=events_truncated,
            failure_diagnostic=failure_diagnostic,
        )
    except (
        WorkflowRunNotFound,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)


@router.get(
    "/api/workflow-runs/{workflow_run_id}/nodes",
    response_model=WorkflowRunNodesResponse,
)
def list_workflow_run_nodes(
    workflow_run_id: Annotated[str, Path(pattern=_DEFINITION_ID_PATTERN)],
    request: Request,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkflowRunNodesResponse:
    try:
        return WorkflowRunNodesResponse(
            node_runs=[
                NodeRunRecord.model_validate_json(
                    json.dumps(node_run, ensure_ascii=False, allow_nan=False)
                )
                for node_run in _store(request).list_node_runs_for_owner(
                    workflow_run_id,
                    principal.owner_sub,
                )
            ]
        )
    except (
        WorkflowRunNotFound,
        WorkflowDefinitionStoreUnavailable,
        ValueError,
    ) as exc:
        _raise_run_store_error(exc)
