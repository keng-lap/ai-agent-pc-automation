"""Versioned, non-executing Workflow Definition and Run contracts (AWF-C03).

This module defines validated domain contracts only. It does not persist data,
dispatch jobs, execute nodes, publish workflows, or authorize side effects.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

WORKFLOW_CONTRACT_VERSION = "1.0"
MAX_WORKFLOW_NODES = 100
MAX_WORKFLOW_EDGES = 200
MAX_EVENT_MESSAGE = 240
MAX_EVENTS_PER_RUN = 500
_FORBIDDEN_CONFIG_KEYS = frozenset(
    {"command", "commands", "executable", "script", "shell", "argv", "arguments",
     "secret", "token", "password", "credential", "publisher", "installer_path"}
)


class NodeType(StrEnum):
    START = "core.start"
    END = "core.end"
    CONDITION = "core.condition"
    CAPABILITY = "capability.request"


class WorkflowRunState(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class NodeRunState(StrEnum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    UNKNOWN = "UNKNOWN"


WORKFLOW_RUN_TRANSITIONS = {
    WorkflowRunState.CREATED: frozenset({WorkflowRunState.QUEUED, WorkflowRunState.CANCELLED}),
    WorkflowRunState.QUEUED: frozenset({WorkflowRunState.RUNNING, WorkflowRunState.CANCELLED, WorkflowRunState.UNKNOWN}),
    WorkflowRunState.RUNNING: frozenset({WorkflowRunState.SUCCEEDED, WorkflowRunState.FAILED, WorkflowRunState.CANCELLED, WorkflowRunState.UNKNOWN}),
    WorkflowRunState.SUCCEEDED: frozenset(),
    WorkflowRunState.FAILED: frozenset(),
    WorkflowRunState.CANCELLED: frozenset(),
    WorkflowRunState.UNKNOWN: frozenset(),
}
NODE_RUN_TRANSITIONS = {
    NodeRunState.PENDING: frozenset({NodeRunState.READY, NodeRunState.SKIPPED, NodeRunState.UNKNOWN}),
    NodeRunState.READY: frozenset({NodeRunState.RUNNING, NodeRunState.SKIPPED, NodeRunState.UNKNOWN}),
    NodeRunState.RUNNING: frozenset({NodeRunState.SUCCEEDED, NodeRunState.FAILED, NodeRunState.UNKNOWN}),
    NodeRunState.SUCCEEDED: frozenset(),
    NodeRunState.FAILED: frozenset(),
    NodeRunState.SKIPPED: frozenset(),
    NodeRunState.UNKNOWN: frozenset(),
}


class WorkflowContractError(RuntimeError):
    """A workflow contract operation was rejected."""


class WorkflowNotFoundError(LookupError):
    """The workflow or run is unavailable to the requesting owner."""


class WorkflowConflictError(RuntimeError):
    """A version or state precondition did not match."""


class WorkflowPort(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    port_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    direction: Literal["input", "output"]


class NodeDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    node_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    type_id: NodeType
    node_version: str = Field(default="1.0", pattern=r"^[1-9][0-9]*\.[0-9]+$")
    label: str = Field(min_length=1, max_length=120)
    config: dict[str, object] = Field(default_factory=dict, max_length=32)
    ports: tuple[WorkflowPort, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_registry_ports_and_config(self) -> NodeDefinition:
        expected = {
            NodeType.START: {("output", "out")},
            NodeType.END: {("input", "in")},
            NodeType.CONDITION: {("input", "in"), ("output", "true"), ("output", "false")},
            NodeType.CAPABILITY: {("input", "in"), ("output", "out")},
        }[self.type_id]
        actual = {(port.direction, port.port_id) for port in self.ports}
        if actual != expected:
            raise ValueError("node ports do not match the backend node registry")
        _validate_safe_config(self.config)
        return self


class WorkflowEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    edge_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    source_node_id: str = Field(min_length=1, max_length=64)
    source_port_id: str = Field(min_length=1, max_length=32)
    target_node_id: str = Field(min_length=1, max_length=64)
    target_port_id: str = Field(min_length=1, max_length=32)


class WorkflowDefinition(BaseModel):
    """Immutable draft definition. A new edit creates a new version."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    schema_version: Literal["1.0"] = WORKFLOW_CONTRACT_VERSION
    definition_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    owner_id: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    status: Literal["DRAFT"] = "DRAFT"
    nodes: tuple[NodeDefinition, ...] = Field(min_length=2, max_length=MAX_WORKFLOW_NODES)
    edges: tuple[WorkflowEdge, ...] = Field(max_length=MAX_WORKFLOW_EDGES)
    updated_at: datetime

    @model_validator(mode="after")
    def validate_graph(self) -> WorkflowDefinition:
        if self.updated_at.tzinfo is None or self.updated_at.utcoffset() != UTC.utcoffset(self.updated_at):
            raise ValueError("updated_at must be timezone-aware UTC")
        node_map = {node.node_id: node for node in self.nodes}
        if len(node_map) != len(self.nodes):
            raise ValueError("node IDs must be unique")
        if sum(node.type_id == NodeType.START for node in self.nodes) != 1:
            raise ValueError("a workflow must contain exactly one start node")
        if sum(node.type_id == NodeType.END for node in self.nodes) < 1:
            raise ValueError("a workflow must contain at least one end node")
        edge_ids = [edge.edge_id for edge in self.edges]
        if len(set(edge_ids)) != len(edge_ids):
            raise ValueError("edge IDs must be unique")
        occupied_inputs: set[tuple[str, str]] = set()
        adjacency = {node_id: [] for node_id in node_map}
        for edge in self.edges:
            source = node_map.get(edge.source_node_id)
            target = node_map.get(edge.target_node_id)
            if source is None or target is None:
                raise ValueError("edge references an unknown node")
            source_ports = {(p.port_id, p.direction) for p in source.ports}
            target_ports = {(p.port_id, p.direction) for p in target.ports}
            if (edge.source_port_id, "output") not in source_ports:
                raise ValueError("edge source port is not a registered output")
            if (edge.target_port_id, "input") not in target_ports:
                raise ValueError("edge target port is not a registered input")
            target_key = (edge.target_node_id, edge.target_port_id)
            if target_key in occupied_inputs:
                raise ValueError("an input port may have only one incoming edge")
            occupied_inputs.add(target_key)
            adjacency[edge.source_node_id].append(edge.target_node_id)
        _reject_cycles(adjacency)
        return self

    @property
    def definition_digest(self) -> str:
        payload = self.model_dump(mode="json")
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class WorkflowRunSnapshot(BaseModel):
    """Immutable run-time snapshot; never aliases a mutable editor draft."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    workflow_run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    owner_id: str = Field(min_length=1, max_length=128)
    definition_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    definition_version: int = Field(ge=1)
    definition_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    nodes: tuple[NodeDefinition, ...] = Field(min_length=2, max_length=MAX_WORKFLOW_NODES)
    edges: tuple[WorkflowEdge, ...] = Field(default=(), max_length=MAX_WORKFLOW_EDGES)
    created_at: datetime
    state: WorkflowRunState = WorkflowRunState.CREATED
    version: int = Field(default=0, ge=0)
    correlated_job_ids: tuple[str, ...] = Field(default=(), max_length=MAX_WORKFLOW_NODES)
    bundle_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_snapshot(self) -> WorkflowRunSnapshot:
        if self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        identifiers = {self.workflow_run_id, *self.correlated_job_ids}
        if self.bundle_id is not None:
            identifiers.add(self.bundle_id)
        if len(identifiers) != 1 + len(self.correlated_job_ids) + (self.bundle_id is not None):
            raise ValueError("Workflow Run, Job and Bundle identifiers must be distinct")
        return self


class NodeRunRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    node_run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    workflow_run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    node_id: str = Field(min_length=1, max_length=64)
    state: NodeRunState = NodeRunState.PENDING
    version: int = Field(default=0, ge=0)
    correlated_job_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_distinct_identity(self) -> NodeRunRecord:
        if self.node_run_id == self.workflow_run_id:
            raise ValueError("Node Run ID must differ from Workflow Run ID")
        if self.correlated_job_id in {self.node_run_id, self.workflow_run_id}:
            raise ValueError("Node Run, Workflow Run and Job IDs must be distinct")
        return self


def ensure_owner_access(resource_owner_id: str, requester_owner_id: str) -> None:
    """Hide cross-owner resources as not-found; do not disclose their existence."""
    if resource_owner_id != requester_owner_id:
        raise WorkflowNotFoundError("workflow resource not found")


class WorkflowRunEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    sequence: int = Field(ge=1)
    event_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    workflow_run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    node_run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    occurred_at: datetime
    event_type: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    message: str = Field(min_length=1, max_length=MAX_EVENT_MESSAGE)

    @model_validator(mode="after")
    def validate_time(self) -> WorkflowRunEvent:
        if self.occurred_at.tzinfo is None:
            raise ValueError("event timestamp must be timezone-aware")
        return self


def _validate_safe_config(value: object, depth: int = 0) -> None:
    if depth > 6:
        raise ValueError("node config nesting exceeds the limit")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str) or key.casefold() in _FORBIDDEN_CONFIG_KEYS:
                raise ValueError("node config contains a forbidden execution or secret field")
            _validate_safe_config(child, depth + 1)
    elif isinstance(value, list):
        if len(value) > 100:
            raise ValueError("node config list exceeds the limit")
        for child in value:
            _validate_safe_config(child, depth + 1)
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        raise ValueError("node config must contain JSON values only")
    elif isinstance(value, str) and len(value) > 2000:
        raise ValueError("node config string exceeds the limit")


def _reject_cycles(adjacency: dict[str, list[str]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            raise ValueError("workflow graph must be acyclic")
        if node_id in visited:
            return
        visiting.add(node_id)
        for child in adjacency[node_id]:
            visit(child)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in adjacency:
        visit(node_id)


def create_run_snapshot(definition: WorkflowDefinition, *, now: datetime | None = None) -> WorkflowRunSnapshot:
    """Create a distinct immutable Workflow Run identity from a validated draft."""
    if not isinstance(definition, WorkflowDefinition):
        raise TypeError("definition must be a validated WorkflowDefinition")
    created_at = now or datetime.now(UTC)
    if created_at.tzinfo is None:
        raise ValueError("run timestamp must be timezone-aware")
    return WorkflowRunSnapshot(
        workflow_run_id=uuid4().hex,
        owner_id=definition.owner_id,
        definition_id=definition.definition_id,
        definition_version=definition.version,
        definition_digest=definition.definition_digest,
        nodes=definition.nodes,
        edges=definition.edges,
        created_at=created_at,
    )


def transition_workflow_run(run: WorkflowRunSnapshot, next_state: WorkflowRunState, *, expected_version: int) -> WorkflowRunSnapshot:
    if run.version != expected_version:
        raise WorkflowConflictError("workflow run version does not match")
    if next_state not in WORKFLOW_RUN_TRANSITIONS[run.state]:
        raise WorkflowContractError(f"invalid workflow run transition: {run.state} -> {next_state}")
    return run.model_copy(update={"state": next_state, "version": run.version + 1})


def transition_node_run(node_run: NodeRunRecord, next_state: NodeRunState, *, expected_version: int) -> NodeRunRecord:
    if node_run.version != expected_version:
        raise WorkflowConflictError("node run version does not match")
    if next_state not in NODE_RUN_TRANSITIONS[node_run.state]:
        raise WorkflowContractError(f"invalid node run transition: {node_run.state} -> {next_state}")
    return node_run.model_copy(update={"state": next_state, "version": node_run.version + 1})


def append_run_event(events: tuple[WorkflowRunEvent, ...], event: WorkflowRunEvent) -> tuple[WorkflowRunEvent, ...]:
    if len(events) >= MAX_EVENTS_PER_RUN:
        raise WorkflowContractError("workflow run event limit reached")
    expected_sequence = len(events) + 1
    if event.sequence != expected_sequence:
        raise WorkflowConflictError("workflow event sequence must be contiguous and monotonic")
    if events and event.workflow_run_id != events[0].workflow_run_id:
        raise WorkflowContractError("workflow event belongs to a different run")
    if any(existing.event_id == event.event_id for existing in events):
        raise WorkflowConflictError("workflow event ID must be unique")
    return (*events, event)
