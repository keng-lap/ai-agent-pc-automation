"""Deterministic sequential executor for explicitly queued pure-control workflows."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable

from .workflow_contract import (
    NodeRunState,
    NodeType,
    WorkflowDefinition,
    WorkflowRunState,
)
from .workflow_definition_store import (
    SQLiteWorkflowDefinitionStore,
    WorkflowRunConflict,
    WorkflowRunNotFound,
)
from .workflow_node_registry import (
    NodeRegistryError,
    build_execution_plan,
    execute_registered_node,
)

MAX_WORKFLOW_RUN_SECONDS = 30.0
MAX_NODE_EXECUTION_SECONDS = 1.0
MAX_QUEUED_RUNS_PER_POLL = 5
_RUNTIME_FAILURES = (
    OSError,
    RuntimeError,
    ValueError,
    TypeError,
    LookupError,
    ArithmeticError,
    StopIteration,
    sqlite3.Error,
)


class WorkflowRuntimeWorker:
    """Single-process, single-worker dispatcher; UNKNOWN work is never retried."""

    def __init__(
        self,
        store: SQLiteWorkflowDefinitionStore,
        *,
        stop_event: threading.Event | None = None,
        poll_interval: float = 0.5,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be positive")
        self.store = store
        self.stop_event = stop_event or threading.Event()
        self.poll_interval = poll_interval
        self._monotonic = monotonic

    def recover_interrupted_runs(self) -> int:
        """Convert RUNNING runs left by a crash into terminal UNKNOWN outcomes."""
        return self.store.recover_interrupted_runs()

    def run_once(self) -> bool:
        queued = self.store.list_queued_runs(limit=MAX_QUEUED_RUNS_PER_POLL)
        if not queued:
            return False
        had_error = False
        for item in queued:
            if self.stop_event.is_set():
                return False
            try:
                self._execute_queued_run(item["workflow_run_id"], item["owner_id"])
            except WorkflowRunConflict:
                # A conflict after this worker claimed the run is an uncertain
                # execution outcome. A conflict on the initial claim is handled below.
                try:
                    self.store.mark_run_unknown(
                        item["workflow_run_id"], owner_id=item["owner_id"]
                    )
                except (WorkflowRunConflict, WorkflowRunNotFound):
                    pass
                continue
            except WorkflowRunNotFound:
                continue
            except _RUNTIME_FAILURES:
                had_error = True
                try:
                    self.store.record_run_failure_diagnostic(
                        item["workflow_run_id"],
                        owner_id=item["owner_id"],
                        failure_code="WORKER_FAILURE",
                        stage="RECOVERY",
                        remediation_code="RETRY_AFTER_INSPECTION",
                    )
                except _RUNTIME_FAILURES:
                    pass
                try:
                    self.store.mark_run_unknown(
                        item["workflow_run_id"], owner_id=item["owner_id"]
                    )
                except _RUNTIME_FAILURES:
                    logging.getLogger(__name__).error(
                        "Workflow runtime recovery could not be persisted; startup reconciliation remains required."
                    )
                logging.getLogger(__name__).error(
                    "Workflow runtime cycle failed; unresolved runs will be reconciled as UNKNOWN."
                )
        return not had_error

    def run_forever(self) -> None:
        while not self.stop_event.is_set():
            try:
                worked = self.run_once()
            except _RUNTIME_FAILURES:
                logging.getLogger(__name__).error(
                    "Workflow runtime poll failed; queued work remains durable."
                )
                worked = False
            if not worked:
                self.stop_event.wait(self.poll_interval)

    def _execute_queued_run(self, workflow_run_id: str, owner_id: str) -> None:
        record = self.store.get_run_for_owner(workflow_run_id, owner_id)
        if record["workflow_run"]["state"] != WorkflowRunState.QUEUED.value:
            return
        try:
            self.store.transition_run_state(
                workflow_run_id,
                WorkflowRunState.RUNNING,
                owner_id=owner_id,
                expected_version=record["workflow_run"]["version"],
            )
        except WorkflowRunConflict:
            # Another worker or cancellation request won the claim; do not touch its run.
            return
        started_at = self._monotonic()
        try:
            definition = WorkflowDefinition.model_validate_json(
                json.dumps(record["definition_snapshot"], ensure_ascii=False, allow_nan=False)
            )
            plan = build_execution_plan(definition)
        except (ValueError, TypeError, LookupError, ArithmeticError, StopIteration):
            self.store.record_run_failure_diagnostic(
                workflow_run_id,
                owner_id=owner_id,
                failure_code="EXECUTION_PLAN_INVALID",
                stage="WORKFLOW_VALIDATION",
                remediation_code="REVIEW_WORKFLOW_DEFINITION",
            )
            self._mark_unknown(workflow_run_id, owner_id)
            return

        current_id = plan.start_node_id
        completed: set[str] = set()
        while current_id is not None:
            if self.stop_event.is_set():
                self.store.record_run_failure_diagnostic(
                    workflow_run_id,
                    owner_id=owner_id,
                    failure_code="WORKER_INTERRUPTED",
                    stage="RECOVERY",
                    remediation_code="REVIEW_UNKNOWN_RUN",
                )
                self._mark_unknown(workflow_run_id, owner_id)
                return
            if self._monotonic() - started_at > MAX_WORKFLOW_RUN_SECONDS:
                self.store.record_run_failure_diagnostic(
                    workflow_run_id,
                    owner_id=owner_id,
                    failure_code="WORKFLOW_TIMEOUT",
                    stage="WORKFLOW_EXECUTION",
                    remediation_code="INSPECT_WORKFLOW_DURATION",
                )
                self._mark_unknown(workflow_run_id, owner_id)
                return
            if self.store.is_run_cancellation_requested(workflow_run_id, owner_id):
                self._finish_cancelled(workflow_run_id, owner_id, completed)
                return

            node = plan.nodes_by_id[current_id]
            record = self.store.get_run_for_owner(workflow_run_id, owner_id)
            node_run = next(item for item in record["node_runs"] if item["node_id"] == current_id)
            ready = self.store.transition_node_run_state(
                workflow_run_id,
                node_run["node_run_id"],
                NodeRunState.READY,
                owner_id=owner_id,
                expected_version=node_run["version"],
            )
            current_node = next(
                item for item in ready["node_runs"] if item["node_run_id"] == node_run["node_run_id"]
            )
            running_node = self.store.transition_node_run_state(
                workflow_run_id,
                node_run["node_run_id"],
                NodeRunState.RUNNING,
                owner_id=owner_id,
                expected_version=current_node["version"],
            )
            active_node = next(
                item for item in running_node["node_runs"] if item["node_run_id"] == node_run["node_run_id"]
            )
            node_started_at = self._monotonic()
            try:
                result = execute_registered_node(node)
            except (NodeRegistryError, TypeError, ValueError):
                self.store.record_run_failure_diagnostic(
                    workflow_run_id,
                    owner_id=owner_id,
                    failure_code="NODE_EXECUTION_REJECTED",
                    stage="NODE_EXECUTION",
                    remediation_code="CHECK_NODE_CONFIGURATION",
                    node_id=current_id,
                )
                self._fail_node(workflow_run_id, owner_id, active_node, completed)
                return
            if self._monotonic() - node_started_at > MAX_NODE_EXECUTION_SECONDS:
                self.store.record_run_failure_diagnostic(
                    workflow_run_id,
                    owner_id=owner_id,
                    failure_code="NODE_TIMEOUT",
                    stage="NODE_EXECUTION",
                    remediation_code="REDUCE_NODE_WORK",
                    node_id=current_id,
                )
                self._mark_unknown(workflow_run_id, owner_id)
                return
            if self._monotonic() - started_at > MAX_WORKFLOW_RUN_SECONDS:
                self.store.record_run_failure_diagnostic(
                    workflow_run_id,
                    owner_id=owner_id,
                    failure_code="WORKFLOW_TIMEOUT",
                    stage="WORKFLOW_EXECUTION",
                    remediation_code="INSPECT_WORKFLOW_DURATION",
                    node_id=current_id,
                )
                self._mark_unknown(workflow_run_id, owner_id)
                return
            self.store.transition_node_run_state(
                workflow_run_id,
                node_run["node_run_id"],
                NodeRunState.SUCCEEDED,
                owner_id=owner_id,
                expected_version=active_node["version"],
            )
            completed.add(current_id)
            if node.type_id == NodeType.END:
                current_id = None
            else:
                selected = next(
                    edge
                    for edge in plan.outgoing_by_node[current_id]
                    if edge.source_port_id == result.output_port_id
                )
                current_id = selected.target_node_id

        self._skip_unselected_nodes(workflow_run_id, owner_id, completed)
        final = self.store.get_run_for_owner(workflow_run_id, owner_id)
        self.store.transition_run_state(
            workflow_run_id,
            WorkflowRunState.SUCCEEDED,
            owner_id=owner_id,
            expected_version=final["workflow_run"]["version"],
        )

    def _skip_unselected_nodes(
        self, workflow_run_id: str, owner_id: str, completed: set[str]
    ) -> None:
        record = self.store.get_run_for_owner(workflow_run_id, owner_id)
        for node_run in record["node_runs"]:
            if node_run["node_id"] in completed or node_run["state"] == NodeRunState.SKIPPED.value:
                continue
            if node_run["state"] not in {NodeRunState.PENDING.value, NodeRunState.READY.value}:
                continue
            self.store.transition_node_run_state(
                workflow_run_id,
                node_run["node_run_id"],
                NodeRunState.SKIPPED,
                owner_id=owner_id,
                expected_version=node_run["version"],
            )

    def _finish_cancelled(
        self, workflow_run_id: str, owner_id: str, completed: set[str]
    ) -> None:
        self._skip_unselected_nodes(workflow_run_id, owner_id, completed)
        record = self.store.get_run_for_owner(workflow_run_id, owner_id)
        self.store.transition_run_state(
            workflow_run_id,
            WorkflowRunState.CANCELLED,
            owner_id=owner_id,
            expected_version=record["workflow_run"]["version"],
        )

    def _fail_node(
        self,
        workflow_run_id: str,
        owner_id: str,
        active_node: dict,
        completed: set[str],
    ) -> None:
        self.store.transition_node_run_state(
            workflow_run_id,
            active_node["node_run_id"],
            NodeRunState.FAILED,
            owner_id=owner_id,
            expected_version=active_node["version"],
        )
        record = self.store.get_run_for_owner(workflow_run_id, owner_id)
        for node_run in record["node_runs"]:
            if node_run["node_id"] in completed or node_run["state"] in {
                NodeRunState.SUCCEEDED.value,
                NodeRunState.FAILED.value,
                NodeRunState.SKIPPED.value,
            }:
                continue
            if node_run["state"] in {NodeRunState.PENDING.value, NodeRunState.READY.value}:
                self.store.transition_node_run_state(
                    workflow_run_id,
                    node_run["node_run_id"],
                    NodeRunState.SKIPPED,
                    owner_id=owner_id,
                    expected_version=node_run["version"],
                )
        failed = self.store.get_run_for_owner(workflow_run_id, owner_id)
        self.store.transition_run_state(
            workflow_run_id,
            WorkflowRunState.FAILED,
            owner_id=owner_id,
            expected_version=failed["workflow_run"]["version"],
        )

    def _mark_unknown(self, workflow_run_id: str, owner_id: str) -> None:
        self.store.mark_run_unknown(workflow_run_id, owner_id=owner_id)
