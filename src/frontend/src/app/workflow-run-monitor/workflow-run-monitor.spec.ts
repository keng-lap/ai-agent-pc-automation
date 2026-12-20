import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WorkflowRunMonitorComponent } from './workflow-run-monitor';

const RUN_A = 'a'.repeat(32);
const RUN_B = 'b'.repeat(32);
const DEFINITION_A = 'c'.repeat(32);
const NODE_RUN_START = 'd'.repeat(32);
const NODE_RUN_END = 'e'.repeat(32);

function listPayload() {
  return {
    runs: [
      {
        workflow_run_id: RUN_A,
        definition_id: DEFINITION_A,
        definition_version: 1,
        definition_name: 'Example workflow',
        state: 'CREATED',
        version: 0,
        created_at: '2026-12-20T10:00:00Z',
        updated_at: '2026-12-20T10:00:00Z',
        node_count: 2,
      },
      {
        workflow_run_id: RUN_B,
        definition_id: 'f'.repeat(32),
        definition_version: 2,
        definition_name: 'Failed workflow',
        state: 'FAILED',
        version: 4,
        created_at: '2026-12-20T09:00:00Z',
        updated_at: '2026-12-20T09:05:00Z',
        node_count: 2,
      },
    ],
  };
}

function detailPayload() {
  return {
    workflow_run: {
      workflow_run_id: RUN_A,
      definition_id: DEFINITION_A,
      definition_version: 1,
      state: 'RUNNING',
      version: 2,
      created_at: '2026-12-20T10:00:00Z',
      updated_at: '2026-12-20T10:01:00Z',
    },
    definition: {
      definition_id: DEFINITION_A,
      version: 1,
      name: 'Example workflow',
      nodes: [
        { node_id: 'start', type_id: 'core.start', label: 'Start node' },
        { node_id: 'finish', type_id: 'core.end', label: 'Finish node' },
      ],
    },
    node_runs: [
      {
        node_run_id: NODE_RUN_START,
        workflow_run_id: RUN_A,
        node_id: 'start',
        state: 'SUCCEEDED',
        version: 2,
      },
      {
        node_run_id: NODE_RUN_END,
        workflow_run_id: RUN_A,
        node_id: 'finish',
        state: 'READY',
        version: 1,
        correlated_job_id: null,
      },
    ],
    events: [
      {
        sequence: 1,
        event_id: '1'.repeat(32),
        workflow_run_id: RUN_A,
        node_run_id: null,
        occurred_at: '2026-12-20T10:00:00Z',
        event_type: 'workflow.created',
        message: 'Workflow run created',
      },
      {
        sequence: 2,
        event_id: '2'.repeat(32),
        workflow_run_id: RUN_A,
        node_run_id: NODE_RUN_START,
        occurred_at: '2026-12-20T10:01:00Z',
        event_type: 'node.succeeded',
        message: 'Workflow node succeeded',
      },
    ],
    events_truncated: false,
    failure_diagnostic: null,
  };
}

describe('WorkflowRunMonitorComponent', () => {
  let fixture: ComponentFixture<WorkflowRunMonitorComponent>;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [WorkflowRunMonitorComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(WorkflowRunMonitorComponent);
    fixture.detectChanges();
    const groupsRequest = http.expectOne('/api/workflow-monitor-groups');
    expect(groupsRequest.request.method).toBe('GET');
    groupsRequest.flush({ groups: [] });
  });

  afterEach(() => {
    fixture.destroy();
    http.verify();
  });

  async function loadRuns(): Promise<void> {
    await new Promise((resolve) => setTimeout(resolve, 0));
    const request = http.expectOne('/api/workflow-runs?limit=25');
    expect(request.request.method).toBe('GET');
    request.flush(listPayload());
    fixture.detectChanges();
  }

  it('shows backend Workflow Run states without inventing a run-level WAITING state', async () => {
    await loadRuns();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Example workflow');
    expect(text).toContain('สร้างแล้ว · ยังไม่เข้าคิว');
    expect(text).toContain('ล้มเหลว');
    expect(text).not.toContain('WAITING');
    expect(http.match((request) => request.method !== 'GET')).toHaveLength(0);
  });

  it('loads safe node states and chronological lifecycle events for a selected run', async () => {
    await loadRuns();
    const select = Array.from(fixture.nativeElement.querySelectorAll('button.wrm-run') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes(RUN_A)) as HTMLButtonElement;
    select.click();
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const request = http.expectOne(`/api/workflow-runs/${RUN_A}/monitor`);
    expect(request.request.method).toBe('GET');
    request.flush(detailPayload());
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Example workflow');
    expect(text).toContain('Start node');
    expect(text).toContain('Finish node');
    expect(text).toContain('สำเร็จ');
    expect(text).toContain('พร้อมทำงาน');
    expect(text).toContain('Workflow run created');
    expect(text).toContain('Workflow node succeeded');
    expect(text).toContain('ยังไม่บันทึก Node Inputs/Outputs หรือ Raw Logs');
    expect(text).not.toContain('private_note');
    expect(text).not.toContain('correlated_job_id');
    expect(fixture.nativeElement.querySelectorAll('.wrm-events li')).toHaveLength(2);
  });


  it('shows fixed localized failure details without exposing free-text diagnostics', async () => {
    await loadRuns();
    const select = Array.from(fixture.nativeElement.querySelectorAll('button.wrm-run') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes(RUN_A)) as HTMLButtonElement;
    select.click();
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const payload = {
      ...detailPayload(),
      workflow_run: { ...detailPayload().workflow_run, state: 'FAILED' as const },
      failure_diagnostic: {
        failure_code: 'NODE_EXECUTION_REJECTED' as const,
        stage: 'NODE_EXECUTION' as const,
        node_id: 'finish',
        remediation_code: 'CHECK_NODE_CONFIGURATION' as const,
        occurred_at: '2026-12-20T10:01:00Z',
        expires_at: '2026-12-27T10:01:00Z',
      },
    };
    http.expectOne(`/api/workflow-runs/${RUN_A}/monitor`).flush(payload);
    fixture.detectChanges();

    const diagnostic = fixture.nativeElement.querySelector('[data-testid="workflow-failure-diagnostic"]') as HTMLElement;
    expect(diagnostic).not.toBeNull();
    expect(diagnostic.textContent).toContain('รายละเอียดความล้มเหลว');
    expect(diagnostic.textContent).toContain('Node ไม่ผ่านการตรวจสอบหรือทำงานไม่สำเร็จ');
    expect(diagnostic.textContent).toContain('ตรวจสอบการตั้งค่าของ Node ที่ระบุ');
    expect(diagnostic.textContent).toContain('ลบเมื่อครบกำหนด');
    expect(diagnostic.textContent).not.toContain('exception');
    expect(diagnostic.textContent).not.toContain('private_note');
  });

  it('persists manual groups and state filters through the owner-scoped API', async () => {
    await loadRuns();
    const checks = fixture.nativeElement.querySelectorAll('input.wrm-run-check') as NodeListOf<HTMLInputElement>;
    checks[0].checked = true;
    checks[0].dispatchEvent(new Event('change'));
    fixture.detectChanges();

    const name = fixture.nativeElement.querySelector('input[placeholder="เช่น งานที่ต้องตรวจสอบ"]') as HTMLInputElement;
    name.value = 'กลุ่มของฉัน';
    name.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    const create = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('สร้างกลุ่ม')) as HTMLButtonElement;
    expect(create.disabled).toBe(false);
    create.click();
    fixture.detectChanges();

    const createRequest = http.expectOne('/api/workflow-monitor-groups');
    expect(createRequest.request.method).toBe('POST');
    expect(createRequest.request.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f]{32}$/);
    expect(createRequest.request.body).toEqual({
      name: 'กลุ่มของฉัน',
      kind: 'manual',
      run_ids: [RUN_A],
      state: null,
    });
    const manualGroup = {
      group_id: '1'.repeat(32),
      name: 'กลุ่มของฉัน',
      kind: 'manual',
      run_ids: [RUN_A],
      state: null,
      version: 1,
      created_at: '2026-12-20T10:00:00Z',
      updated_at: '2026-12-20T10:00:00Z',
    };
    createRequest.flush(manualGroup);
    fixture.detectChanges();

    let groupSelects = fixture.nativeElement.querySelectorAll('select') as NodeListOf<HTMLSelectElement>;
    let groupSelect = groupSelects[groupSelects.length - 1];
    expect(groupSelect.textContent).toContain('กลุ่มของฉัน');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('บันทึกใน Workflow SQLite');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Example workflow');
    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('Failed workflow');

    const editMembers = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('แก้ไขสมาชิก')) as HTMLButtonElement;
    editMembers.click();
    fixture.detectChanges();
    const editChecks = fixture.nativeElement.querySelectorAll('input.wrm-run-check') as NodeListOf<HTMLInputElement>;
    expect(editChecks).toHaveLength(2);
    expect(editChecks[0].checked).toBe(true);
    expect(editChecks[1].checked).toBe(false);
    editChecks[1].checked = true;
    editChecks[1].dispatchEvent(new Event('change'));
    fixture.detectChanges();
    const saveMembers = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('บันทึกสมาชิก')) as HTMLButtonElement;
    saveMembers.click();
    fixture.detectChanges();

    const updateRequest = http.expectOne('/api/workflow-monitor-groups/' + manualGroup.group_id);
    expect(updateRequest.request.method).toBe('PUT');
    expect(updateRequest.request.body).toEqual({
      name: 'กลุ่มของฉัน',
      kind: 'manual',
      run_ids: [RUN_A, RUN_B],
      state: null,
      expected_version: 1,
    });
    updateRequest.flush({ ...manualGroup, run_ids: [RUN_A, RUN_B], version: 2 });
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Failed workflow');

    const kindSelect = fixture.nativeElement.querySelectorAll('select')[0] as HTMLSelectElement;
    kindSelect.value = 'state';
    kindSelect.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    const stateSelect = fixture.nativeElement.querySelectorAll('select')[1] as HTMLSelectElement;
    stateSelect.value = 'FAILED';
    stateSelect.dispatchEvent(new Event('change'));
    const ruleName = fixture.nativeElement.querySelector('input[placeholder="เช่น งานที่ต้องตรวจสอบ"]') as HTMLInputElement;
    ruleName.value = 'Failed only';
    ruleName.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    const createRule = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('สร้างกลุ่ม')) as HTMLButtonElement;
    createRule.click();
    fixture.detectChanges();

    const ruleRequest = http.expectOne('/api/workflow-monitor-groups');
    expect(ruleRequest.request.method).toBe('POST');
    expect(ruleRequest.request.body).toEqual({
      name: 'Failed only',
      kind: 'state',
      run_ids: [],
      state: 'FAILED',
    });
    const stateGroup = {
      group_id: '2'.repeat(32),
      name: 'Failed only',
      kind: 'state',
      run_ids: [],
      state: 'FAILED',
      version: 1,
      created_at: '2026-12-20T10:02:00Z',
      updated_at: '2026-12-20T10:02:00Z',
    };
    ruleRequest.flush(stateGroup);
    fixture.detectChanges();

    const editFilter = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('แก้ไขตัวกรอง')) as HTMLButtonElement;
    editFilter.click();
    fixture.detectChanges();
    const editStateSelect = fixture.nativeElement.querySelectorAll('select')[1] as HTMLSelectElement;
    editStateSelect.value = 'CREATED';
    editStateSelect.dispatchEvent(new Event('change'));
    const editRuleName = fixture.nativeElement.querySelector('input[placeholder="เช่น งานที่ต้องตรวจสอบ"]') as HTMLInputElement;
    editRuleName.value = 'Created only';
    editRuleName.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    const saveFilter = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('บันทึกตัวกรอง')) as HTMLButtonElement;
    saveFilter.click();
    fixture.detectChanges();

    const updateFilterRequest = http.expectOne('/api/workflow-monitor-groups/' + stateGroup.group_id);
    expect(updateFilterRequest.request.method).toBe('PUT');
    expect(updateFilterRequest.request.body).toEqual({
      name: 'Created only',
      kind: 'state',
      run_ids: [],
      state: 'CREATED',
      expected_version: 1,
    });
    updateFilterRequest.flush({ ...stateGroup, name: 'Created only', state: 'CREATED', version: 2 });
    fixture.detectChanges();

    groupSelects = fixture.nativeElement.querySelectorAll('select') as NodeListOf<HTMLSelectElement>;
    groupSelect = groupSelects[groupSelects.length - 1];
    expect(groupSelect.textContent).toContain('Created only');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Example workflow');
    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('Failed workflow');

    const deleteGroup = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('ลบกลุ่ม')) as HTMLButtonElement;
    deleteGroup.click();
    fixture.detectChanges();
    const deleteRequest = http.expectOne('/api/workflow-monitor-groups/' + stateGroup.group_id);
    expect(deleteRequest.request.method).toBe('DELETE');
    deleteRequest.flush(null);
    fixture.detectChanges();

    groupSelects = fixture.nativeElement.querySelectorAll('select') as NodeListOf<HTMLSelectElement>;
    groupSelect = groupSelects[groupSelects.length - 1];
    expect(groupSelect.value).toBe('');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Example workflow');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Failed workflow');
  });

  it('reloads groups after an ambiguous storage write before allowing a retry', async () => {
    await loadRuns();
    const kindSelect = fixture.nativeElement.querySelectorAll('select')[0] as HTMLSelectElement;
    kindSelect.value = 'state';
    kindSelect.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    const stateSelect = fixture.nativeElement.querySelectorAll('select')[1] as HTMLSelectElement;
    stateSelect.value = 'FAILED';
    stateSelect.dispatchEvent(new Event('change'));
    const name = fixture.nativeElement.querySelector('input[placeholder="เช่น งานที่ต้องตรวจสอบ"]') as HTMLInputElement;
    name.value = 'May have saved';
    name.dispatchEvent(new Event('input'));
    fixture.detectChanges();

    const create = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('สร้างกลุ่ม')) as HTMLButtonElement;
    create.click();
    fixture.detectChanges();
    const createRequest = http.expectOne('/api/workflow-monitor-groups');
    createRequest.flush(
      { detail: 'Workflow Monitor group write may have committed.' },
      { status: 503, statusText: 'Service Unavailable' },
    );
    fixture.detectChanges();

    expect((fixture.nativeElement as HTMLElement).textContent).toContain('การบันทึกอาจสำเร็จแล้ว');
    const reload = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('โหลดกลุ่มอีกครั้ง')) as HTMLButtonElement;
    expect(reload.disabled).toBe(false);
    reload.click();
    fixture.detectChanges();

    const reloadRequest = http.expectOne('/api/workflow-monitor-groups');
    expect(reloadRequest.request.method).toBe('GET');
    reloadRequest.flush({
      groups: [{
        group_id: '3'.repeat(32),
        name: 'May have saved',
        kind: 'state',
        run_ids: [],
        state: 'FAILED',
        version: 1,
        created_at: '2026-12-20T11:00:00Z',
        updated_at: '2026-12-20T11:00:00Z',
      }],
    });
    fixture.detectChanges();

    const groupSelect = fixture.nativeElement.querySelectorAll('select')[
      fixture.nativeElement.querySelectorAll('select').length - 1
    ] as HTMLSelectElement;
    expect(groupSelect.textContent).toContain('May have saved');
    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('การบันทึกอาจสำเร็จแล้ว');
  });

  it('keeps the last successful list visible with a stale marker after a refresh failure', async () => {
    await loadRuns();
    const refresh = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('รีเฟรชรายการ')) as HTMLButtonElement;
    refresh.click();
    fixture.detectChanges();

    const request = http.expectOne('/api/workflow-runs?limit=25');
    request.flush({}, { status: 503, statusText: 'Service Unavailable' });
    fixture.detectChanges();

    expect((fixture.nativeElement as HTMLElement).textContent).toContain('ข้อมูลอาจล้าสมัย');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Example workflow');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('รีเฟรชไม่สำเร็จ');
  });

  it('retains the last successful detail with a stale marker after a refresh failure', async () => {
    await loadRuns();
    const select = Array.from(fixture.nativeElement.querySelectorAll('button.wrm-run') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes(RUN_A)) as HTMLButtonElement;
    select.click();
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 0));
    http.expectOne(`/api/workflow-runs/${RUN_A}/monitor`).flush(detailPayload());
    fixture.detectChanges();

    const refresh = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('รีเฟรชรายละเอียด')) as HTMLButtonElement;
    refresh.click();
    fixture.detectChanges();
    http.expectOne(`/api/workflow-runs/${RUN_A}/monitor`).flush(
      {},
      { status: 503, statusText: 'Service Unavailable' },
    );
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('รีเฟรชรายละเอียดไม่สำเร็จ');
    expect(text).toContain('Start node');
    expect(text).toContain('Workflow run created');
  });

  it('does not overlap list requests when refresh is triggered repeatedly', async () => {
    await loadRuns();
    const refresh = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('รีเฟรชรายการ')) as HTMLButtonElement;
    refresh.click();
    refresh.click();
    fixture.detectChanges();

    const request = http.expectOne('/api/workflow-runs?limit=25');
    expect(request.request.method).toBe('GET');
    request.flush(listPayload());
    fixture.detectChanges();
    http.expectNone('/api/workflow-runs?limit=25');
  });

  it('cancels the previous detail request when selection changes', async () => {
    await loadRuns();
    const runA = Array.from(fixture.nativeElement.querySelectorAll('button.wrm-run') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes(RUN_A)) as HTMLButtonElement;
    runA.click();
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 0));
    const requestA = http.expectOne(`/api/workflow-runs/${RUN_A}/monitor`);

    const runB = Array.from(fixture.nativeElement.querySelectorAll('button.wrm-run') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes(RUN_B)) as HTMLButtonElement;
    runB.click();
    fixture.detectChanges();
    expect(requestA.cancelled).toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
    const requestB = http.expectOne(`/api/workflow-runs/${RUN_B}/monitor`);
    const response = detailPayload();
    response.workflow_run.workflow_run_id = RUN_B;
    response.workflow_run.definition_id = 'f'.repeat(32);
    response.workflow_run.state = 'FAILED';
    response.definition.definition_id = 'f'.repeat(32);
    response.definition.name = 'Failed workflow';
    response.node_runs.forEach((nodeRun) => { nodeRun.workflow_run_id = RUN_B; });
    response.events.forEach((event) => { event.workflow_run_id = RUN_B; });
    requestB.flush(response);
    fixture.detectChanges();

    const detailHeading = (fixture.nativeElement.querySelector('.wrm-detail-head') as HTMLElement).textContent ?? '';
    expect(detailHeading).toContain('Failed workflow');
    expect(detailHeading).not.toContain('Example workflow');
  });

  it('marks an empty successful list stale rather than unavailable after refresh failure', async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    http.expectOne('/api/workflow-runs?limit=25').flush({ runs: [] });
    fixture.detectChanges();
    const refresh = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes('รีเฟรชรายการ')) as HTMLButtonElement;
    refresh.click();
    fixture.detectChanges();
    http.expectOne('/api/workflow-runs?limit=25').flush(
      {},
      { status: 503, statusText: 'Service Unavailable' },
    );
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('ข้อมูลอาจล้าสมัย');
    expect(text).not.toContain('อ่าน Workflow Runs ไม่สำเร็จ');
    expect(text).toContain('ยังไม่มี Workflow Run ในกลุ่มนี้');
  });

  it('shows unavailable instead of fabricated details when a selected run cannot be read', async () => {
    await loadRuns();
    const select = Array.from(fixture.nativeElement.querySelectorAll('button.wrm-run') as NodeListOf<HTMLButtonElement>)
      .find((button: Element) => button.textContent?.includes(RUN_A)) as HTMLButtonElement;
    select.click();
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const request = http.expectOne(`/api/workflow-runs/${RUN_A}/monitor`);
    request.flush({}, { status: 404, statusText: 'Not Found' });
    fixture.detectChanges();

    expect((fixture.nativeElement as HTMLElement).textContent).toContain('อ่านรายละเอียด Run ไม่สำเร็จ');
    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('Workflow run created');
  });
});
