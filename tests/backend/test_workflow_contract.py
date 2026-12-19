from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from agent_backend.workflow_contract import (
    NodeDefinition,
    NodeRunRecord,
    NodeRunState,
    NodeType,
    WorkflowConflictError,
    WorkflowContractError,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNotFoundError,
    WorkflowPort,
    WorkflowRunEvent,
    WorkflowRunSnapshot,
    WorkflowRunState,
    append_run_event,
    create_run_snapshot,
    ensure_owner_access,
    transition_node_run,
    transition_workflow_run,
)

NOW = datetime(2026, 12, 15, tzinfo=UTC)


def node(node_id, type_id, ports, **changes):
    return NodeDefinition(
        node_id=node_id,
        type_id=type_id,
        label=node_id,
        ports=tuple(WorkflowPort(port_id=port, direction=direction) for direction, port in ports),
        **changes,
    )


def definition(**changes):
    values = {
        "definition_id": uuid4().hex,
        "owner_id": "owner-1",
        "version": 1,
        "name": "Example workflow",
        "nodes": (
            node("start", NodeType.START, (("output", "out"),)),
            node("finish", NodeType.END, (("input", "in"),)),
        ),
        "edges": (
            WorkflowEdge(
                edge_id="edge-1",
                source_node_id="start",
                source_port_id="out",
                target_node_id="finish",
                target_port_id="in",
            ),
        ),
        "updated_at": NOW,
    }
    values.update(changes)
    return WorkflowDefinition(**values)


def test_definition_is_versioned_immutable_and_draft_only():
    item = definition()
    assert item.schema_version == "1.0"
    assert item.status == "DRAFT"
    assert len(item.definition_digest) == 64
    with pytest.raises(ValidationError):
        item.status = "PUBLISHED"


def test_definition_rejects_unknown_node_ports_and_execution_config():
    with pytest.raises(ValidationError):
        node("bad", "shell.execute", (("output", "out"),))
    with pytest.raises(ValidationError):
        node(
            "bad",
            NodeType.CAPABILITY,
            (("input", "in"), ("output", "out")),
            config={"command": "whoami"},
        )


def test_definition_rejects_duplicate_nodes_dangling_edges_and_cycles():
    start = node("start", NodeType.START, (("output", "out"),))
    finish = node("finish", NodeType.END, (("input", "in"),))
    with pytest.raises(ValidationError):
        definition(nodes=(start, start, finish))
    with pytest.raises(ValidationError):
        definition(edges=(WorkflowEdge(
            edge_id="dangling", source_node_id="missing", source_port_id="out",
            target_node_id="finish", target_port_id="in",
        ),))
    with pytest.raises(ValidationError, match="acyclic"):
        definition(
            nodes=(
                start,
                finish,
                node("left", NodeType.CAPABILITY, (("input", "in"), ("output", "out"))),
                node("right", NodeType.CAPABILITY, (("input", "in"), ("output", "out"))),
            ),
            edges=(
                WorkflowEdge(edge_id="a", source_node_id="left", source_port_id="out", target_node_id="right", target_port_id="in"),
                WorkflowEdge(edge_id="b", source_node_id="right", source_port_id="out", target_node_id="left", target_port_id="in"),
            ),
        )


def test_definition_rejects_multiple_incoming_edges_to_single_input():
    with pytest.raises(ValidationError):
        definition(
            nodes=(
                node("start", NodeType.START, (("output", "out"),)),
                node("left", NodeType.CAPABILITY, (("input", "in"), ("output", "out"))),
                node("right", NodeType.CAPABILITY, (("input", "in"), ("output", "out"))),
                node("finish", NodeType.END, (("input", "in"),)),
            ),
            edges=(
                WorkflowEdge(edge_id="a", source_node_id="start", source_port_id="out", target_node_id="left", target_port_id="in"),
                WorkflowEdge(edge_id="b", source_node_id="start", source_port_id="out", target_node_id="right", target_port_id="in"),
                WorkflowEdge(edge_id="c", source_node_id="left", source_port_id="out", target_node_id="finish", target_port_id="in"),
                WorkflowEdge(edge_id="d", source_node_id="right", source_port_id="out", target_node_id="finish", target_port_id="in"),
            ),
        )


def test_run_snapshot_has_its_own_identity_and_immutable_definition_digest():
    item = definition()
    first = create_run_snapshot(item, now=NOW)
    second = create_run_snapshot(item, now=NOW)
    assert first.workflow_run_id != item.definition_id
    assert first.workflow_run_id != second.workflow_run_id
    assert first.definition_digest == item.definition_digest
    assert first.definition_version == item.version
    assert first.nodes == item.nodes
    assert first.edges == item.edges
    assert first.owner_id == item.owner_id
    assert first.state == WorkflowRunState.CREATED


def test_run_and_node_ids_cannot_be_reused_as_each_other_or_job_or_bundle():
    run_id = uuid4().hex
    with pytest.raises(ValidationError):
        WorkflowRunSnapshot(
            workflow_run_id=run_id, owner_id="owner-1", definition_id=uuid4().hex,
            definition_version=1, definition_digest="a" * 64,
            nodes=definition().nodes, created_at=NOW, correlated_job_ids=(run_id,),
        )


def test_workflow_run_transitions_require_valid_edges_and_optimistic_version():
    run = create_run_snapshot(definition(), now=NOW)
    queued = transition_workflow_run(run, WorkflowRunState.QUEUED, expected_version=0)
    running = transition_workflow_run(queued, WorkflowRunState.RUNNING, expected_version=1)
    assert running.version == 2
    with pytest.raises(WorkflowConflictError):
        transition_workflow_run(running, WorkflowRunState.SUCCEEDED, expected_version=1)
    with pytest.raises(WorkflowContractError):
        transition_workflow_run(running, WorkflowRunState.CREATED, expected_version=2)
    unknown = transition_workflow_run(running, WorkflowRunState.UNKNOWN, expected_version=2)
    with pytest.raises(WorkflowContractError):
        transition_workflow_run(unknown, WorkflowRunState.RUNNING, expected_version=3)


def test_node_run_rejects_reused_workflow_or_job_identity():
    shared_id = uuid4().hex
    with pytest.raises(ValidationError):
        NodeRunRecord(
            node_run_id=shared_id,
            workflow_run_id=shared_id,
            node_id="node-1",
        )
    with pytest.raises(ValidationError):
        NodeRunRecord(
            node_run_id=uuid4().hex,
            workflow_run_id=shared_id,
            node_id="node-1",
            correlated_job_id=shared_id,
        )


def test_node_run_transitions_are_independent_and_version_checked():
    item = NodeRunRecord(
        node_run_id=uuid4().hex,
        workflow_run_id=uuid4().hex,
        node_id="node-1",
    )
    ready = transition_node_run(item, NodeRunState.READY, expected_version=0)
    running = transition_node_run(ready, NodeRunState.RUNNING, expected_version=1)
    done = transition_node_run(running, NodeRunState.SUCCEEDED, expected_version=2)
    assert done.state == NodeRunState.SUCCEEDED
    with pytest.raises(WorkflowContractError):
        transition_node_run(done, NodeRunState.RUNNING, expected_version=3)


def test_owner_scope_hides_resources_owned_by_another_principal():
    ensure_owner_access("owner-1", "owner-1")
    with pytest.raises(WorkflowNotFoundError):
        ensure_owner_access("owner-1", "owner-2")


def test_events_require_contiguous_order_same_run_and_unique_ids():
    run_id = uuid4().hex
    first = WorkflowRunEvent(
        sequence=1, event_id=uuid4().hex, workflow_run_id=run_id,
        occurred_at=NOW, event_type="workflow.created", message="Created",
    )
    events = append_run_event((), first)
    second = WorkflowRunEvent(
        sequence=2, event_id=uuid4().hex, workflow_run_id=run_id,
        occurred_at=NOW, event_type="workflow.queued", message="Queued",
    )
    assert len(append_run_event(events, second)) == 2
    with pytest.raises(WorkflowConflictError):
        append_run_event(events, second.model_copy(update={"sequence": 3}))
    with pytest.raises(WorkflowContractError):
        append_run_event(events, second.model_copy(update={"workflow_run_id": uuid4().hex}))


def test_contract_models_reject_unknown_fields_and_unbounded_logs():
    with pytest.raises(ValidationError):
        WorkflowEdge(
            edge_id="x", source_node_id="a", source_port_id="out",
            target_node_id="b", target_port_id="in", command="unsafe",
        )
    with pytest.raises(ValidationError):
        WorkflowRunEvent(
            sequence=1, event_id=uuid4().hex, workflow_run_id=uuid4().hex,
            occurred_at=NOW, event_type="workflow.created", message="x" * 241,
        )
