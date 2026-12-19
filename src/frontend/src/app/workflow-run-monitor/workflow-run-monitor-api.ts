import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export type WorkflowRunState =
  | 'CREATED'
  | 'QUEUED'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED'
  | 'UNKNOWN';

export type WorkflowNodeRunState =
  | 'PENDING'
  | 'READY'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'SKIPPED'
  | 'UNKNOWN';

export type WorkflowNodeType =
  | 'core.start'
  | 'core.end'
  | 'core.condition'
  | 'capability.request';

export type WorkflowRunEventType =
  | 'workflow.created'
  | 'workflow.queued'
  | 'workflow.running'
  | 'workflow.succeeded'
  | 'workflow.failed'
  | 'workflow.cancelled'
  | 'workflow.cancel_requested'
  | 'workflow.unknown'
  | 'node.ready'
  | 'node.running'
  | 'node.succeeded'
  | 'node.failed'
  | 'node.skipped'
  | 'node.unknown';

export interface WorkflowRunMonitorListItem {
  workflow_run_id: string;
  definition_id: string;
  definition_version: number;
  definition_name: string;
  state: WorkflowRunState;
  version: number;
  created_at: string;
  updated_at: string;
  node_count: number;
}

export interface WorkflowRunMonitorListResponse {
  runs: WorkflowRunMonitorListItem[];
}

export interface WorkflowRunMonitorNode {
  node_id: string;
  type_id: WorkflowNodeType;
  label: string;
}

export interface WorkflowRunMonitorDefinition {
  definition_id: string;
  version: number;
  name: string;
  nodes: WorkflowRunMonitorNode[];
}

export interface WorkflowRunMonitorSummary {
  workflow_run_id: string;
  definition_id: string;
  definition_version: number;
  state: WorkflowRunState;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRunMonitorNodeRun {
  node_run_id: string;
  workflow_run_id: string;
  node_id: string;
  state: WorkflowNodeRunState;
  version: number;
  correlated_job_id: string | null;
}

export interface WorkflowRunMonitorEvent {
  sequence: number;
  event_id: string;
  workflow_run_id: string;
  node_run_id: string | null;
  occurred_at: string;
  event_type: WorkflowRunEventType;
  message: string;
}

export interface WorkflowRunMonitorDetail {
  workflow_run: WorkflowRunMonitorSummary;
  definition: WorkflowRunMonitorDefinition;
  node_runs: WorkflowRunMonitorNodeRun[];
  events: WorkflowRunMonitorEvent[];
  events_truncated: boolean;
}

@Injectable({ providedIn: 'root' })
export class WorkflowRunMonitorApi {
  private readonly http = inject(HttpClient);

  listRuns(limit = 25): Observable<WorkflowRunMonitorListResponse> {
    return this.http.get<WorkflowRunMonitorListResponse>('/api/workflow-runs', {
      params: { limit },
    });
  }

  getRunMonitor(workflowRunId: string): Observable<WorkflowRunMonitorDetail> {
    return this.http.get<WorkflowRunMonitorDetail>(
      `/api/workflow-runs/${encodeURIComponent(workflowRunId)}/monitor`,
    );
  }
}
