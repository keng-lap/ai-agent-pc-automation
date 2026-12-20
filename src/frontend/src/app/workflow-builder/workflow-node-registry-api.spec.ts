import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WorkflowNodeRegistryApi } from './workflow-node-registry-api';

describe('WorkflowNodeRegistryApi', () => {
  let http: HttpTestingController;
  let api: WorkflowNodeRegistryApi;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    api = TestBed.inject(WorkflowNodeRegistryApi);
  });

  afterEach(() => http.verify());

  it('reads the backend-owned versioned node catalog without implying execution authority', () => {
    const expected = {
      registry_version: '1.0',
      nodes: [{
        type_id: 'core.start',
        node_version: '1.0',
        display_name: 'Start',
        description: 'Pure workflow entry control node.',
        input_schema: { type: 'object', properties: {}, additionalProperties: false },
        output_schema: { type: 'object' },
        input_ports: [],
        output_ports: [{ port_id: 'out', direction: 'output' }],
        supported_platforms: ['windows', 'macos', 'linux'],
        implementation_status: 'IMPLEMENTED',
        side_effect_class: 'PURE',
        required_capabilities: [],
        availability_note: 'OS-neutral pure control logic; runtime storage must also be available.',
      }],
    };

    let received: typeof expected | undefined;
    api.getCatalog().subscribe((catalog) => { received = catalog as typeof expected; });

    const request = http.expectOne('/api/workflow-node-registry');
    expect(request.request.method).toBe('GET');
    request.flush(expected);

    expect(received).toEqual(expected);
  });
});
