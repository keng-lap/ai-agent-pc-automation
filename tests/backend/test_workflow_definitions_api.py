import json
import uuid
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event

from fastapi.testclient import TestClient

from agent_backend.auth_api import require_session
from agent_backend.config import load_settings
from agent_backend.main import create_app
from agent_backend.oidc import SessionPrincipal
from agent_backend.workflow_contract import (
    NodeDefinition,
    NodeType,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowPort,
)
from agent_backend.workflow_definition_store import (
    SQLiteWorkflowDefinitionStore,
    WorkflowDefinitionStoreUnavailable,
)
from agent_backend.workflow_definitions_api import (
    WorkflowDraftRequest,
    WorkflowVersionRequest,
    _version_response,
)
from agent_backend.workflow_executor import WorkflowRuntimeWorker

HEADERS = {
    "origin": "http://127.0.0.1:4200",
    "x-local-agent-token": "a" * 64,
}
OWNER = "google-owner-sub"


class _TestLease:
    def __init__(self, path):
        self.path = path

    def verify(self):
        if not self.path.is_file():
            raise AssertionError("workflow database disappeared while leased")


class _TestSecureStorage:
    @contextmanager
    def protect_database(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        lease = _TestLease(path)
        try:
            yield lease
        finally:
            lease.verify()


class _JobStoreSpy:
    def __init__(self):
        self.calls = 0

    def list_for_owner(self, *_args, **_kwargs):
        self.calls += 1
        return []


def _graph_payload():
    return {
        "nodes": [
            {
                "node_id": "start",
                "type_id": "core.start",
                "label": "Start",
                "ports": [{"port_id": "out", "direction": "output"}],
            },
            {
                "node_id": "finish",
                "type_id": "core.end",
                "label": "Finish",
                "ports": [{"port_id": "in", "direction": "input"}],
            },
        ],
        "edges": [
            {
                "edge_id": "edge-1",
                "source_node_id": "start",
                "source_port_id": "out",
                "target_node_id": "finish",
                "target_port_id": "in",
            }
        ],
    }


def build_client(tmp_path, *, authenticated=True):
    settings = replace(
        load_settings(load_env_file=False),
        app_env="test",
        workflow_store_path=tmp_path / "workflow-state" / "workflows.sqlite3",
    )
    if not authenticated:
        settings = replace(
            settings,
            google_oidc_client_id=None,
            google_oidc_client_secret=None,
            google_oidc_redirect_uri=None,
            master_google_sub=None,
            app_session_ttl_seconds=None,
            authenticator_secret_path=None,
        )
    store = SQLiteWorkflowDefinitionStore(
        settings.workflow_store_path,
        secure_storage=_TestSecureStorage(),
    )
    job_store = _JobStoreSpy()
    app = create_app(
        settings,
        auth_services=None,
        job_store=job_store,
        workflow_store=store,
    )
    if authenticated:
        app.dependency_overrides[require_session] = lambda: SessionPrincipal(
            owner_sub=OWNER,
            session_id="session-1",
        )
    return TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers=HEADERS,
    ), store, job_store


def _create(client, *, name="Example"):
    payload = {"name": name, **_graph_payload()}
    response = client.post(
        "/api/workflows",
        json=payload,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert response.status_code == 201
    return response.json()





def _activate(client, definition_id):
    published = client.post(
        f"/api/workflows/{definition_id}/versions/1/publish",
        json={"expected_lifecycle_version": 0},
    )
    assert published.status_code == 200
    activated = client.post(
        f"/api/workflows/{definition_id}/versions/1/activate",
        json={"expected_lifecycle_version": 1},
    )
    assert activated.status_code == 200
    return activated.json()


def test_version_request_model_accepts_json_graph_arrays():
    body = WorkflowVersionRequest.model_validate(
        {"expected_version": 1, "name": "Version two", **_graph_payload()}
    )

    assert body.nodes[0].type_id is NodeType.START
    assert body.edges[0].edge_id == "edge-1"




def test_store_accepts_nodes_from_version_request_model(tmp_path):
    _client, store, _jobs = build_client(tmp_path)
    created = _create(_client)
    definition_id = created["definition"]["definition_id"]
    body = WorkflowVersionRequest.model_validate(
        {"expected_version": 1, "name": "Version two", **_graph_payload()}
    )

    result = store.create_version(
        definition_id,
        owner_id=OWNER,
        expected_version=body.expected_version,
        name=body.name,
        nodes=body.nodes,
        edges=body.edges,
        idempotency_key=uuid.uuid4().hex,
    )

    assert result["definition"]["version"] == 2


def test_version_response_model_accepts_second_draft_version(tmp_path):
    _client, store, _jobs = build_client(tmp_path)
    created = _create(_client)
    definition_id = created["definition"]["definition_id"]
    nodes = (
        NodeDefinition(
            node_id="start",
            type_id=NodeType.START,
            label="Start",
            ports=(WorkflowPort(port_id="out", direction="output"),),
        ),
        NodeDefinition(
            node_id="finish",
            type_id=NodeType.END,
            label="Finish",
            ports=(WorkflowPort(port_id="in", direction="input"),),
        ),
    )
    edges = (
        WorkflowEdge(
            edge_id="edge-1",
            source_node_id="start",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    record = store.create_version(
        definition_id,
        owner_id=OWNER,
        expected_version=1,
        name="Version two",
        nodes=nodes,
        edges=edges,
        idempotency_key=uuid.uuid4().hex,
    )

    response = _version_response(record)

    assert response.definition.version == 2
    assert response.events[-1].event_type == "VERSION_CREATED"


def test_workflow_api_creates_lists_reopens_and_versions(tmp_path):
    client, _store, _jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]

    assert created["lifecycle_status"] == "DRAFT"
    assert created["definition"]["owner_id"] == OWNER
    assert created["definition"]["version"] == 1

    listing = client.get("/api/workflows")
    assert listing.status_code == 200
    assert listing.json()["workflows"][0]["definition_id"] == definition_id

    detail = client.get(f"/api/workflows/{definition_id}")
    assert detail.status_code == 200
    assert detail.json()["definition"]["name"] == "Example"

    version_body = {
        "expected_version": 1,
        "name": "Example revised",
        **_graph_payload(),
    }
    version = client.post(
        f"/api/workflows/{definition_id}/versions",
        json=version_body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert version.status_code == 201, version.text
    assert version.json()["definition"]["version"] == 2
    assert version.json()["lifecycle_status"] == "DRAFT"

    old = client.get(f"/api/workflows/{definition_id}?version=1")
    latest = client.get(f"/api/workflows/{definition_id}")
    assert old.json()["definition"]["name"] == "Example"
    assert latest.json()["definition"]["name"] == "Example revised"


def test_workflow_api_requires_explicit_publish_activate_and_rollback(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]

    published = client.post(
        f"/api/workflows/{definition_id}/versions/1/publish",
        json={"expected_lifecycle_version": 0},
    )
    assert published.status_code == 200
    assert published.json()["lifecycle_status"] == "PUBLISHED"

    active = client.post(
        f"/api/workflows/{definition_id}/versions/1/activate",
        json={"expected_lifecycle_version": 1},
    )
    assert active.status_code == 200
    assert active.json()["lifecycle_status"] == "ACTIVE"

    second = client.post(
        f"/api/workflows/{definition_id}/versions",
        json={"expected_version": 1, "name": "Version two", **_graph_payload()},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert second.status_code == 201, second.text
    assert client.post(
        f"/api/workflows/{definition_id}/versions/2/publish",
        json={"expected_lifecycle_version": 0},
    ).status_code == 200
    second_active = client.post(
        f"/api/workflows/{definition_id}/versions/2/activate",
        json={"expected_lifecycle_version": 1},
    )
    assert second_active.status_code == 200
    assert second_active.json()["active_version"] == 2

    old = client.get(f"/api/workflows/{definition_id}?version=1").json()
    rollback = client.post(
        f"/api/workflows/{definition_id}/versions/1/activate",
        json={"expected_lifecycle_version": old["lifecycle_version"]},
    )
    assert rollback.status_code == 200
    assert rollback.json()["active_version"] == 1
    assert rollback.json()["lifecycle_status"] == "ACTIVE"

    deactivated = client.post(
        f"/api/workflows/{definition_id}/versions/1/deactivate",
        json={"expected_lifecycle_version": rollback.json()["lifecycle_version"]},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["lifecycle_status"] == "PUBLISHED"
    assert deactivated.json()["active_version"] is None

    # Workflow lifecycle is metadata-only and must not call the Job Store.
    assert jobs.calls == 0


def test_workflow_api_hides_foreign_owner_resources(tmp_path):
    client, store, _jobs = build_client(tmp_path)
    nodes = (
        NodeDefinition(
            node_id="start",
            type_id=NodeType.START,
            label="Start",
            ports=(WorkflowPort(port_id="out", direction="output"),),
        ),
        NodeDefinition(
            node_id="finish",
            type_id=NodeType.END,
            label="Finish",
            ports=(WorkflowPort(port_id="in", direction="input"),),
        ),
    )
    edges = (
        WorkflowEdge(
            edge_id="edge-1",
            source_node_id="start",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    foreign = store.create_draft(
        owner_id="different-owner",
        name="Foreign workflow",
        nodes=nodes,
        edges=edges,
        idempotency_key="foreign-key-000001",
    )
    definition_id = foreign["definition"]["definition_id"]

    assert client.get(f"/api/workflows/{definition_id}").status_code == 404
    assert client.post(
        f"/api/workflows/{definition_id}/versions/1/publish",
        json={"expected_lifecycle_version": 0},
    ).status_code == 404
    assert client.get("/api/workflows").json()["workflows"] == []


def test_workflow_api_fails_closed_without_authentication(tmp_path):
    client, _store, _jobs = build_client(tmp_path, authenticated=False)

    response = client.get("/api/workflows")

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is not configured."}


def test_workflow_api_rejects_missing_idempotency_and_invalid_graph(tmp_path):
    client, _store, _jobs = build_client(tmp_path)
    payload = {"name": "Example", **_graph_payload()}

    missing_key = client.post("/api/workflows", json=payload)
    assert missing_key.status_code == 422

    forged_owner = client.post(
        "/api/workflows",
        json={**payload, "owner_id": "different-owner"},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert forged_owner.status_code == 422

    invalid = {
        "name": "Unsafe",
        "nodes": [
            {
                "node_id": "bad",
                "type_id": "shell.execute",
                "label": "Unsafe",
                "ports": [{"port_id": "out", "direction": "output"}],
            }
        ],
        "edges": [],
    }
    response = client.post(
        "/api/workflows",
        json=invalid,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert response.status_code == 422

    malformed_ports = {
        "name": "Malformed",
        "nodes": [
            {
                "node_id": "start",
                "type_id": "core.start",
                "label": "Start",
                "ports": None,
            },
            {
                "node_id": "finish",
                "type_id": "core.end",
                "label": "Finish",
                "ports": [{"port_id": "in", "direction": "input"}],
            },
        ],
        "edges": [],
    }
    malformed = client.post(
        "/api/workflows",
        json=malformed_ports,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert malformed.status_code == 422


def test_workflow_api_rejects_stale_definition_and_lifecycle_versions(tmp_path):
    client, _store, _jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]

    current = client.post(
        f"/api/workflows/{definition_id}/versions",
        json={"expected_version": 1, "name": "Version two", **_graph_payload()},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert current.status_code == 201, current.text

    stale = client.post(
        f"/api/workflows/{definition_id}/versions",
        json={"expected_version": 1, "name": "Stale", **_graph_payload()},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert stale.status_code == 409

    published = client.post(
        f"/api/workflows/{definition_id}/versions/1/publish",
        json={"expected_lifecycle_version": 0},
    )
    assert published.status_code == 200
    stale_publish = client.post(
        f"/api/workflows/{definition_id}/versions/1/publish",
        json={"expected_lifecycle_version": 0},
    )
    assert stale_publish.status_code == 409


def test_workflow_run_api_requires_active_version_and_persists_snapshot(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    headers = {"Idempotency-Key": uuid.uuid4().hex}

    draft_attempt = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers=headers,
    )
    assert draft_attempt.status_code == 409

    _activate(client, definition_id)
    created_run = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers=headers,
    )
    assert created_run.status_code == 201, created_run.text
    payload = created_run.json()
    run_id = payload["workflow_run"]["workflow_run_id"]

    assert payload["workflow_run"]["state"] == "CREATED"
    expected_definition = WorkflowDefinition.model_validate_json(
        json.dumps(created["definition"])
    )
    assert payload["snapshot"]["definition_digest"] == expected_definition.definition_digest
    assert len(payload["snapshot"]["edges"]) == 1
    assert payload["events"][0]["event_type"] == "workflow.created"

    replay = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers=headers,
    )
    assert replay.status_code == 201
    assert replay.json()["workflow_run"]["workflow_run_id"] == run_id

    detail = client.get(f"/api/workflow-runs/{run_id}")
    assert detail.status_code == 200
    assert detail.json()["snapshot"] == payload["snapshot"]

    nodes = client.get(f"/api/workflow-runs/{run_id}/nodes")
    assert nodes.status_code == 200
    assert len(nodes.json()["node_runs"]) == 2
    assert all(item["state"] == "PENDING" for item in nodes.json()["node_runs"])
    assert len({item["node_run_id"] for item in nodes.json()["node_runs"]}) == 2
    assert run_id not in {item["node_run_id"] for item in nodes.json()["node_runs"]}
    assert jobs.calls == 0


def test_workflow_run_api_hides_foreign_owner_and_requires_authentication(tmp_path):
    client, store, _jobs = build_client(tmp_path)
    foreign = store.create_draft(
        owner_id="another-owner",
        name="Foreign workflow",
        nodes=tuple(
            NodeDefinition(
                node_id=node_id,
                type_id=node_type,
                label=label,
                ports=(WorkflowPort(port_id=port_id, direction=direction),),
            )
            for node_id, node_type, label, port_id, direction in (
                ("start", NodeType.START, "Start", "out", "output"),
                ("finish", NodeType.END, "Finish", "in", "input"),
            )
        ),
        edges=(
            WorkflowEdge(
                edge_id="edge-1",
                source_node_id="start",
                source_port_id="out",
                target_node_id="finish",
                target_port_id="in",
            ),
        ),
        idempotency_key="foreign-run-definition-1",
    )
    foreign_id = foreign["definition"]["definition_id"]
    client2, _store2, _jobs2 = build_client(tmp_path / "unauthenticated", authenticated=False)

    assert client.post(
        "/api/workflow-runs",
        json={"definition_id": foreign_id, "definition_version": 1},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    ).status_code == 404
    assert client2.post(
        "/api/workflow-runs",
        json={"definition_id": foreign_id, "definition_version": 1},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    ).status_code == 503
    assert client2.get(f"/api/workflow-runs/{uuid.uuid4().hex}").status_code == 503


def test_workflow_run_api_rejects_forged_fields_and_missing_idempotency(tmp_path):
    client, _store, _jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]

    missing_key = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
    )
    assert missing_key.status_code == 422

    forged = client.post(
        "/api/workflow-runs",
        json={
            "definition_id": definition_id,
            "definition_version": 1,
            "owner_id": "another-owner",
            "state": "RUNNING",
        },
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert forged.status_code == 422




def test_workflow_queue_endpoint_executes_only_explicitly_queued_control_nodes(tmp_path):
    client, store, jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    _activate(client, definition_id)
    run_response = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": "explicit-run-queue-key-01"},
    )
    assert run_response.status_code == 201
    run_id = run_response.json()["workflow_run"]["workflow_run_id"]

    queued = client.post(f"/api/workflow-runs/{run_id}/queue", json={})
    assert queued.status_code == 200, queued.text
    assert queued.json()["workflow_run"]["state"] == "QUEUED"

    worker = WorkflowRuntimeWorker(store, stop_event=Event())
    assert worker.run_once() is True
    completed = client.get(f"/api/workflow-runs/{run_id}")
    assert completed.status_code == 200
    assert completed.json()["workflow_run"]["state"] == "SUCCEEDED"
    assert jobs.calls == 0


def test_workflow_queue_endpoint_rejects_capability_nodes_without_side_effects(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    payload = {
        "name": "Capability must remain unavailable",
        "nodes": [
            {
                "node_id": "start",
                "type_id": "core.start",
                "label": "Start",
                "ports": [{"port_id": "out", "direction": "output"}],
            },
            {
                "node_id": "capability",
                "type_id": "capability.request",
                "label": "Capability",
                "ports": [
                    {"port_id": "in", "direction": "input"},
                    {"port_id": "out", "direction": "output"},
                ],
            },
            {
                "node_id": "finish",
                "type_id": "core.end",
                "label": "Finish",
                "ports": [{"port_id": "in", "direction": "input"}],
            },
        ],
        "edges": [
            {
                "edge_id": "edge-1",
                "source_node_id": "start",
                "source_port_id": "out",
                "target_node_id": "capability",
                "target_port_id": "in",
            },
            {
                "edge_id": "edge-2",
                "source_node_id": "capability",
                "source_port_id": "out",
                "target_node_id": "finish",
                "target_port_id": "in",
            },
        ],
    }
    created = client.post(
        "/api/workflows",
        json=payload,
        headers={"Idempotency-Key": "capability-definition-01"},
    )
    assert created.status_code == 201, created.text
    definition_id = created.json()["definition"]["definition_id"]
    _activate(client, definition_id)
    run = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": "capability-run-create-01"},
    )
    assert run.status_code == 201
    run_id = run.json()["workflow_run"]["workflow_run_id"]

    rejected = client.post(f"/api/workflow-runs/{run_id}/queue", json={})
    assert rejected.status_code == 409
    unchanged = client.get(f"/api/workflow-runs/{run_id}")
    assert unchanged.json()["workflow_run"]["state"] == "CREATED"
    assert jobs.calls == 0


def test_workflow_cancel_endpoint_cancels_unstarted_run_and_is_owner_scoped(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    _activate(client, definition_id)
    run = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": "cancel-run-create-key-01"},
    )
    assert run.status_code == 201
    run_id = run.json()["workflow_run"]["workflow_run_id"]

    cancelled = client.post(f"/api/workflow-runs/{run_id}/cancel", json={})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["workflow_run"]["state"] == "CANCELLED"
    node_runs = client.get(f"/api/workflow-runs/{run_id}/nodes")
    assert node_runs.status_code == 200
    assert all(node["state"] == "SKIPPED" for node in node_runs.json()["node_runs"])
    assert jobs.calls == 0




def test_workflow_cancel_endpoint_hides_foreign_owner_run(tmp_path):
    client, store, _jobs = build_client(tmp_path)
    foreign = store.create_draft(
        owner_id="another-owner",
        name="Foreign workflow",
        nodes=tuple(
            NodeDefinition(
                node_id=node_id,
                type_id=node_type,
                label=label,
                ports=(WorkflowPort(port_id=port_id, direction=direction),),
            )
            for node_id, node_type, label, port_id, direction in (
                ("start", NodeType.START, "Start", "out", "output"),
                ("finish", NodeType.END, "Finish", "in", "input"),
            )
        ),
        edges=(
            WorkflowEdge(
                edge_id="edge-1",
                source_node_id="start",
                source_port_id="out",
                target_node_id="finish",
                target_port_id="in",
            ),
        ),
        idempotency_key="foreign-cancel-definition-01",
    )
    definition_id = foreign["definition"]["definition_id"]
    store.publish(
        definition_id, 1, owner_id="another-owner", expected_lifecycle_version=0
    )
    store.activate(
        definition_id, 1, owner_id="another-owner", expected_lifecycle_version=1
    )
    run = store.create_run(
        definition_id,
        1,
        owner_id="another-owner",
        idempotency_key="foreign-cancel-run-0001",
    )
    run_id = run["workflow_run"]["workflow_run_id"]

    response = client.post(f"/api/workflow-runs/{run_id}/cancel", json={})
    assert response.status_code == 404
    assert store.get_run_for_owner(run_id, "another-owner")["workflow_run"]["state"] == "CREATED"



def test_workflow_queue_rechecks_active_version_atomically(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    _activate(client, definition_id)
    run = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": "deactivated-run-create-01"},
    )
    assert run.status_code == 201
    run_id = run.json()["workflow_run"]["workflow_run_id"]

    deactivated = client.post(
        f"/api/workflows/{definition_id}/versions/1/deactivate",
        json={"expected_lifecycle_version": 2},
    )
    assert deactivated.status_code == 200
    rejected = client.post(f"/api/workflow-runs/{run_id}/queue", json={})
    assert rejected.status_code == 409
    assert client.get(f"/api/workflow-runs/{run_id}").json()["workflow_run"]["state"] == "CREATED"
    assert jobs.calls == 0


def test_workflow_run_monitor_lists_bounded_owner_scoped_safe_summaries(tmp_path):
    client, store, jobs = build_client(tmp_path)
    run_ids = []
    for name, hour in (("Earlier", 10), ("Later", 11)):
        created = _create(client, name=name)
        definition_id = created["definition"]["definition_id"]
        _activate(client, definition_id)
        record = store.create_run(
            definition_id,
            1,
            owner_id=OWNER,
            idempotency_key=f"monitor-list-key-{hour:02d}",
            now=datetime(2026, 12, 20, hour, 0, tzinfo=UTC),
        )
        run_ids.append(record["workflow_run"]["workflow_run_id"])

    response = client.get("/api/workflow-runs?limit=2")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert [item["workflow_run_id"] for item in payload["runs"]] == list(reversed(run_ids))
    assert payload["runs"][0]["definition_name"] == "Later"
    assert len(payload["runs"]) == 2
    assert set(payload["runs"][0]) == {
        "workflow_run_id",
        "definition_id",
        "definition_version",
        "definition_name",
        "state",
        "version",
        "created_at",
        "updated_at",
        "node_count",
    }
    assert jobs.calls == 0


def test_workflow_run_monitor_rejects_invalid_limits_and_preserves_unavailable(tmp_path, monkeypatch):
    client, store, _jobs = build_client(tmp_path)

    assert client.get("/api/workflow-runs?limit=0").status_code == 422
    assert client.get("/api/workflow-runs?limit=26").status_code == 422

    def unavailable(_owner_id, *, limit=25):
        raise WorkflowDefinitionStoreUnavailable("private storage failure")

    monkeypatch.setattr(store, "list_runs_for_owner", unavailable)
    response = client.get("/api/workflow-runs")

    assert response.status_code == 503
    assert response.json() == {"detail": "Workflow run storage is unavailable."}


def test_workflow_run_monitor_detail_excludes_config_and_returns_nodes_and_events(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    payload = {
        "nodes": [
            {
                "node_id": "start",
                "type_id": "core.start",
                "label": "Start",
                "ports": [{"port_id": "out", "direction": "output"}],
            },
            {
                "node_id": "condition",
                "type_id": "core.condition",
                "label": "Condition",
                "config": {
                    "left": "private_note",
                    "operator": "equals",
                    "right": "private_note",
                },
                "ports": [
                    {"port_id": "in", "direction": "input"},
                    {"port_id": "true", "direction": "output"},
                    {"port_id": "false", "direction": "output"},
                ],
            },
            {
                "node_id": "finish-true",
                "type_id": "core.end",
                "label": "Finish true",
                "ports": [{"port_id": "in", "direction": "input"}],
            },
            {
                "node_id": "finish-false",
                "type_id": "core.end",
                "label": "Finish false",
                "ports": [{"port_id": "in", "direction": "input"}],
            },
        ],
        "edges": [
            {
                "edge_id": "edge-start",
                "source_node_id": "start",
                "source_port_id": "out",
                "target_node_id": "condition",
                "target_port_id": "in",
            },
            {
                "edge_id": "edge-true",
                "source_node_id": "condition",
                "source_port_id": "true",
                "target_node_id": "finish-true",
                "target_port_id": "in",
            },
            {
                "edge_id": "edge-false",
                "source_node_id": "condition",
                "source_port_id": "false",
                "target_node_id": "finish-false",
                "target_port_id": "in",
            },
        ],
    }
    created = client.post(
        "/api/workflows",
        json={"name": "Monitor detail", **payload},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert created.status_code == 201, created.text
    definition_id = created.json()["definition"]["definition_id"]
    _activate(client, definition_id)
    run_response = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert run_response.status_code == 201, run_response.text
    run_id = run_response.json()["workflow_run"]["workflow_run_id"]

    response = client.get(f"/api/workflow-runs/{run_id}/monitor")

    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["workflow_run"]["state"] == "CREATED"
    assert detail["definition"]["name"] == "Monitor detail"
    assert {node["node_id"] for node in detail["definition"]["nodes"]} == {
        "start",
        "condition",
        "finish-true",
        "finish-false",
    }
    assert all("config" not in node for node in detail["definition"]["nodes"])
    assert all(item["state"] == "PENDING" for item in detail["node_runs"])
    assert all("correlated_job_id" not in item for item in detail["node_runs"])
    assert [event["sequence"] for event in detail["events"]] == sorted(
        event["sequence"] for event in detail["events"]
    )
    assert detail["events_truncated"] is False
    assert "private_note" not in response.text
    assert "owner_id" not in detail["workflow_run"]
    assert "definition_digest" not in detail["workflow_run"]
    assert jobs.calls == 0

def test_workflow_run_monitor_hides_foreign_run_as_not_found(tmp_path):
    client, store, _jobs = build_client(tmp_path)
    nodes = (
        NodeDefinition(
            node_id="start",
            type_id=NodeType.START,
            label="Start",
            ports=(WorkflowPort(port_id="out", direction="output"),),
        ),
        NodeDefinition(
            node_id="finish",
            type_id=NodeType.END,
            label="Finish",
            ports=(WorkflowPort(port_id="in", direction="input"),),
        ),
    )
    edges = (
        WorkflowEdge(
            edge_id="edge-1",
            source_node_id="start",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    foreign = store.create_draft(
        owner_id="another-owner",
        name="Foreign monitor run",
        nodes=nodes,
        edges=edges,
        idempotency_key="foreign-monitor-definition-01",
    )
    definition_id = foreign["definition"]["definition_id"]
    store.publish(definition_id, 1, owner_id="another-owner", expected_lifecycle_version=0)
    store.activate(definition_id, 1, owner_id="another-owner", expected_lifecycle_version=1)
    foreign_run = store.create_run(
        definition_id,
        1,
        owner_id="another-owner",
        idempotency_key="foreign-monitor-run-0001",
    )
    foreign_id = foreign_run["workflow_run"]["workflow_run_id"]
    missing_id = uuid.uuid4().hex

    foreign_response = client.get(f"/api/workflow-runs/{foreign_id}/monitor")
    missing_response = client.get(f"/api/workflow-runs/{missing_id}/monitor")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.json() == missing_response.json()
    assert client.get("/api/workflow-runs").json()["runs"] == []


def test_workflow_run_monitor_rejects_unknown_event_types_and_truncates_history(tmp_path, monkeypatch):
    client, store, _jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    _activate(client, definition_id)
    run_response = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    run_id = run_response.json()["workflow_run"]["workflow_run_id"]
    original = store.get_run_for_owner(run_id, OWNER)

    expanded = dict(original)
    expanded["events"] = []
    for sequence in range(1, 106):
        event = dict(original["events"][0])
        event["sequence"] = sequence
        event["event_id"] = uuid.uuid4().hex
        expanded["events"].append(event)
    monkeypatch.setattr(
        store,
        "get_run_for_owner",
        lambda _workflow_run_id, _owner_id: expanded,
    )
    response = client.get(f"/api/workflow-runs/{run_id}/monitor")
    assert response.status_code == 200
    assert len(response.json()["events"]) == 100
    assert response.json()["events"][0]["sequence"] == 6
    assert response.json()["events"][-1]["sequence"] == 105
    assert response.json()["events_truncated"] is True

    expanded["events"][0]["event_type"] = "workflow.untrusted"
    rejected = client.get(f"/api/workflow-runs/{run_id}/monitor")
    assert rejected.status_code == 503
    assert rejected.json() == {"detail": "Workflow run monitor data is unavailable."}

    expanded["events"][0]["event_type"] = "workflow.created"
    expanded["events"][0]["message"] = "sensitive prompt or raw log"
    rejected_message = client.get(f"/api/workflow-runs/{run_id}/monitor")
    assert rejected_message.status_code == 503
    assert "sensitive prompt" not in rejected_message.text


def test_workflow_run_monitor_requires_authentication(tmp_path):
    client, _store, _jobs = build_client(tmp_path, authenticated=False)

    assert client.get("/api/workflow-runs").status_code == 503
    assert client.get(f"/api/workflow-runs/{uuid.uuid4().hex}/monitor").status_code == 503


def test_workflow_run_monitor_exposes_only_allowlisted_failure_diagnostic(tmp_path):
    client, store, jobs = build_client(tmp_path)
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    _activate(client, definition_id)
    run_response = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": "diagnostic-monitor-run-01"},
    )
    assert run_response.status_code == 201, run_response.text
    run_id = run_response.json()["workflow_run"]["workflow_run_id"]
    diagnostic_time = datetime.now(UTC)
    diagnostic_time = diagnostic_time.replace(
        microsecond=(diagnostic_time.microsecond // 1000) * 1000
    )
    store.record_run_failure_diagnostic(
        run_id,
        owner_id=OWNER,
        failure_code="NODE_EXECUTION_REJECTED",
        stage="NODE_EXECUTION",
        remediation_code="CHECK_NODE_CONFIGURATION",
        node_id="finish",
        now=diagnostic_time,
    )

    run_detail = client.get(f"/api/workflow-runs/{run_id}")
    assert run_detail.status_code == 200, run_detail.text
    assert "failure_diagnostic" not in run_detail.json()

    response = client.get(f"/api/workflow-runs/{run_id}/monitor")

    assert response.status_code == 200, response.text
    diagnostic = response.json()["failure_diagnostic"]
    assert diagnostic == {
        "failure_code": "NODE_EXECUTION_REJECTED",
        "stage": "NODE_EXECUTION",
        "node_id": "finish",
        "remediation_code": "CHECK_NODE_CONFIGURATION",
        "occurred_at": diagnostic_time.isoformat(timespec="milliseconds"),
        "expires_at": (diagnostic_time + timedelta(days=7)).isoformat(timespec="milliseconds"),
    }
    assert "workflow_run_id" not in diagnostic
    assert "owner_id" not in diagnostic
    assert "private_note" not in response.text
    assert jobs.calls == 0



def _create_monitor_run(client):
    created = _create(client)
    definition_id = created["definition"]["definition_id"]
    _activate(client, definition_id)
    run = client.post(
        "/api/workflow-runs",
        json={"definition_id": definition_id, "definition_version": 1},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert run.status_code == 201, run.text
    return run.json()["workflow_run"]["workflow_run_id"]


def test_workflow_monitor_groups_api_persists_crud_and_returns_safe_owner_dto(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    run_id = _create_monitor_run(client)

    created = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "Needs review", "kind": "manual", "run_ids": [run_id], "state": None},
        headers={"Idempotency-Key": "monitor-api-create-0001"},
    )
    assert created.status_code == 201, created.text
    group = created.json()
    assert group["name"] == "Needs review"
    assert group["kind"] == "manual"
    assert group["run_ids"] == [run_id]
    assert group["state"] is None
    assert group["version"] == 1
    assert set(group) == {
        "group_id", "name", "kind", "run_ids", "state",
        "version", "created_at", "updated_at",
    }

    replay = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "Needs review", "kind": "manual", "run_ids": [run_id], "state": None},
        headers={"Idempotency-Key": "monitor-api-create-0001"},
    )
    assert replay.status_code == 201
    assert replay.json()["group_id"] == group["group_id"]

    listed = client.get("/api/workflow-monitor-groups")
    assert listed.status_code == 200
    assert listed.json() == {"groups": [group]}

    updated = client.put(
        f"/api/workflow-monitor-groups/{group['group_id']}",
        json={
            "name": "Failed runs",
            "kind": "state",
            "run_ids": [],
            "state": "FAILED",
            "expected_version": 1,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert updated.json()["state"] == "FAILED"
    assert updated.json()["run_ids"] == []

    stale = client.put(
        f"/api/workflow-monitor-groups/{group['group_id']}",
        json={
            "name": "Stale update",
            "kind": "state",
            "run_ids": [],
            "state": "FAILED",
            "expected_version": 1,
        },
    )
    assert stale.status_code == 409

    deleted = client.request("DELETE", f"/api/workflow-monitor-groups/{group['group_id']}", json={})
    assert deleted.status_code == 204
    assert client.get("/api/workflow-monitor-groups").json() == {"groups": []}
    assert jobs.calls == 0


def test_workflow_monitor_groups_api_rejects_foreign_group_and_run_ids(tmp_path):
    client, store, jobs = build_client(tmp_path)
    foreign_group = store.create_monitor_group(
        owner_id="another-owner",
        name="Private group",
        kind="state",
        run_ids=[],
        state="FAILED",
        idempotency_key="monitor-api-foreign-group-01",
    )
    graph = _graph_payload()
    foreign_request = WorkflowDraftRequest.model_validate(
        {"name": "Foreign workflow", **graph}
    )
    foreign_definition = store.create_draft(
        owner_id="another-owner",
        name=foreign_request.name,
        nodes=foreign_request.nodes,
        edges=foreign_request.edges,
        idempotency_key="monitor-api-foreign-def-01",
    )
    foreign_definition_id = foreign_definition["definition"]["definition_id"]
    store.publish(
        foreign_definition_id, 1, owner_id="another-owner", expected_lifecycle_version=0
    )
    store.activate(
        foreign_definition_id, 1, owner_id="another-owner", expected_lifecycle_version=1
    )
    foreign_run = store.create_run(
        foreign_definition_id,
        1,
        owner_id="another-owner",
        idempotency_key="monitor-api-foreign-run-01",
    )
    foreign_run_id = foreign_run["workflow_run"]["workflow_run_id"]

    foreign_response = client.put(
        f"/api/workflow-monitor-groups/{foreign_group['group_id']}",
        json={
            "name": "Attempted edit",
            "kind": "state",
            "run_ids": [],
            "state": "FAILED",
            "expected_version": 1,
        },
    )
    missing_response = client.put(
        f"/api/workflow-monitor-groups/{uuid.uuid4().hex}",
        json={
            "name": "Attempted edit",
            "kind": "state",
            "run_ids": [],
            "state": "FAILED",
            "expected_version": 1,
        },
    )
    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.json() == missing_response.json()

    rejected = client.post(
        "/api/workflow-monitor-groups",
        json={
            "name": "Foreign membership",
            "kind": "manual",
            "run_ids": [foreign_run_id],
            "state": None,
        },
        headers={"Idempotency-Key": "monitor-api-foreign-member-01"},
    )
    assert rejected.status_code == 404
    assert client.get("/api/workflow-monitor-groups").json() == {"groups": []}

    assert client.put(
        f"/api/workflow-monitor-groups/{foreign_group['group_id']}",
        json={
            "name": "Attempted edit",
            "kind": "state",
            "run_ids": [],
            "state": "FAILED",
            "expected_version": 1,
        },
    ).status_code == 404
    assert client.request(
        "DELETE", f"/api/workflow-monitor-groups/{foreign_group['group_id']}", json={}
    ).status_code == 404
    assert jobs.calls == 0


def test_workflow_monitor_groups_api_rejects_unknown_fields_invalid_shapes_and_duplicate_names(tmp_path):
    client, _store, _jobs = build_client(tmp_path)
    unknown = client.post(
        "/api/workflow-monitor-groups",
        json={
            "name": "Invalid",
            "kind": "state",
            "run_ids": [],
            "state": "FAILED",
            "owner_id": "attacker",
        },
        headers={"Idempotency-Key": "monitor-api-invalid-0001"},
    )
    assert unknown.status_code == 422

    empty_manual = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "Empty", "kind": "manual", "run_ids": [], "state": None},
        headers={"Idempotency-Key": "monitor-api-invalid-0002"},
    )
    assert empty_manual.status_code == 422

    too_many_members = client.post(
        "/api/workflow-monitor-groups",
        json={
            "name": "Too many members",
            "kind": "manual",
            "run_ids": [f"{index:032x}" for index in range(101)],
            "state": None,
        },
        headers={"Idempotency-Key": "monitor-api-boundary-0001"},
    )
    assert too_many_members.status_code == 422

    too_long_name = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "x" * 61, "kind": "state", "run_ids": [], "state": "FAILED"},
        headers={"Idempotency-Key": "monitor-api-boundary-0002"},
    )
    assert too_long_name.status_code == 422

    state_group = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "Failed", "kind": "state", "run_ids": [], "state": "FAILED"},
        headers={"Idempotency-Key": "monitor-api-invalid-0003"},
    )
    assert state_group.status_code == 201

    duplicate = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "  FAILED  ", "kind": "state", "run_ids": [], "state": "FAILED"},
        headers={"Idempotency-Key": "monitor-api-invalid-0004"},
    )
    assert duplicate.status_code == 409

    changed_replay = client.post(
        "/api/workflow-monitor-groups",
        json={"name": "Different", "kind": "state", "run_ids": [], "state": "FAILED"},
        headers={"Idempotency-Key": "monitor-api-invalid-0003"},
    )
    assert changed_replay.status_code == 409



def test_workflow_monitor_groups_api_never_reports_storage_failure_as_empty(tmp_path, monkeypatch):
    client, store, jobs = build_client(tmp_path)

    def unavailable(_owner_id):
        raise WorkflowDefinitionStoreUnavailable("synthetic storage failure")

    monkeypatch.setattr(store, "list_monitor_groups_for_owner", unavailable)
    response = client.get("/api/workflow-monitor-groups")
    assert response.status_code == 503
    assert response.json() == {
        "detail": "Workflow Monitor group storage is unavailable."
    }
    assert jobs.calls == 0

def test_workflow_node_registry_api_returns_fixed_catalog_and_requires_authentication(tmp_path):
    client, _store, jobs = build_client(tmp_path)
    response = client.get("/api/workflow-node-registry")

    assert response.status_code == 200
    payload = response.json()
    assert payload["registry_version"] == "1.0"
    entries = {entry["type_id"]: entry for entry in payload["nodes"]}
    assert set(entries) == {
        "core.start",
        "core.end",
        "core.condition",
        "capability.request",
    }
    assert entries["core.condition"]["node_version"] == "1.0"
    assert entries["core.condition"]["input_schema"]["required"] == [
        "left",
        "operator",
        "right",
    ]
    assert entries["core.start"]["supported_platforms"] == [
        "windows",
        "macos",
        "linux",
    ]
    assert entries["capability.request"]["implementation_status"] == "UNAVAILABLE"
    assert entries["capability.request"]["input_schema"] is None
    assert all("handler" not in entry for entry in payload["nodes"])
    assert jobs.calls == 0

    unauthenticated, _store, _jobs = build_client(
        tmp_path / "unauthenticated", authenticated=False
    )
    denied = unauthenticated.get("/api/workflow-node-registry")
    assert denied.status_code == 503
    assert denied.json() == {"detail": "Authentication is not configured."}
