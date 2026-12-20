import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export type WorkflowNodeRegistryPlatform = 'windows' | 'macos' | 'linux';
export type WorkflowNodeImplementationStatus = 'IMPLEMENTED' | 'UNAVAILABLE';
export type WorkflowNodeSideEffectClass = 'PURE' | 'CAPABILITY';

export interface WorkflowNodeRegistryPort {
  port_id: string;
  direction: 'input' | 'output';
}

export interface WorkflowNodeRegistryEntry {
  type_id: 'core.start' | 'core.end' | 'core.condition' | 'capability.request';
  node_version: string;
  display_name: string;
  description: string;
  input_schema: Record<string, unknown> | null;
  output_schema: Record<string, unknown> | null;
  input_ports: WorkflowNodeRegistryPort[];
  output_ports: WorkflowNodeRegistryPort[];
  supported_platforms: WorkflowNodeRegistryPlatform[];
  implementation_status: WorkflowNodeImplementationStatus;
  side_effect_class: WorkflowNodeSideEffectClass;
  required_capabilities: string[];
  availability_note: string;
}

export interface WorkflowNodeRegistryResponse {
  registry_version: string;
  nodes: WorkflowNodeRegistryEntry[];
}

/**
 * Read-only client for the authenticated backend-owned node catalog.
 *
 * This API exposes contract metadata only. It does not authorize execution,
 * report per-machine capability availability, or select node handlers.
 */
@Injectable({ providedIn: 'root' })
export class WorkflowNodeRegistryApi {
  private readonly http = inject(HttpClient);

  getCatalog(): Observable<WorkflowNodeRegistryResponse> {
    return this.http.get<WorkflowNodeRegistryResponse>('/api/workflow-node-registry');
  }
}
