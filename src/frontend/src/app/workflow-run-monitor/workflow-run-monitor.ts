import { Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, Subject, Subscription, catchError, exhaustMap, filter, finalize, merge, tap, timer } from 'rxjs';
import { UiLanguage } from '../chat/chat-api';
import {
  WorkflowNodeRunState,
  WorkflowRunMonitorApi,
  WorkflowRunMonitorDetail,
  WorkflowRunMonitorListItem,
  WorkflowMonitorGroup as ApiMonitorGroup,
  WorkflowMonitorGroupWriteRequest,
  WorkflowRunState,
} from './workflow-run-monitor-api';

type MonitorStatus = 'loading' | 'connected' | 'stale' | 'unavailable';
type GroupKind = 'manual' | 'state';

interface MonitorGroup {
  id: string;
  name: string;
  kind: GroupKind;
  runIds: string[];
  state: WorkflowRunState | null;
  version: number;
}

const RUN_STATES: WorkflowRunState[] = [
  'CREATED',
  'QUEUED',
  'RUNNING',
  'SUCCEEDED',
  'FAILED',
  'CANCELLED',
  'UNKNOWN',
];
const ACTIVE_RUN_STATES = new Set<WorkflowRunState>(['CREATED', 'QUEUED', 'RUNNING']);
@Component({
  selector: 'app-workflow-run-monitor',
  standalone: true,
  templateUrl: './workflow-run-monitor.html',
  styles: [`:host { display:block; color:var(--text-primary); }
    .wrm { display:grid; gap:14px; min-width:0; }
    .wrm-head,.wrm-panel-head,.wrm-detail-head { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; flex-wrap:wrap; }
    .wrm-head h3 { margin:0; font-size:16px; }
    .wrm-head p,.wrm-subtle,.wrm-note { margin:4px 0 0; color:var(--text-secondary); font-size:12px; line-height:1.5; }
    .wrm-connection,.wrm-empty,.wrm-notice { padding:12px; border:1px solid var(--border-subtle); border-radius:10px; color:var(--text-secondary); font-size:12px; }
    .wrm-connection[role="alert"] { border-color:var(--status-error); }
    .wrm-grid { display:grid; grid-template-columns:minmax(250px,.9fr) minmax(0,1.5fr); gap:14px; align-items:start; }
    .wrm-panel { min-width:0; padding:12px; border:1px solid var(--border-subtle); border-radius:12px; background:var(--bg-surface); }
    .wrm-panel h4 { margin:0; font-size:13px; }
    .wrm-list { display:grid; gap:7px; margin-top:10px; }
    .wrm-run-row { display:grid; grid-template-columns:auto minmax(0,1fr); align-items:center; gap:9px; }
    .wrm-run { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; gap:9px; width:100%; padding:10px; border:1px solid var(--border-subtle); border-radius:9px; background:transparent; color:inherit; text-align:left; cursor:pointer; }
    .wrm-run[aria-pressed="true"] { border-color:var(--action-primary); background:var(--bg-surface-elevated); }
    .wrm-run:focus-visible,.wrm-button:focus-visible { outline:2px solid var(--focus-ring); outline-offset:2px; }
    .wrm-run-main { display:grid; gap:3px; min-width:0; }
    .wrm-run-main strong { overflow-wrap:anywhere; font-size:12px; }
.wrm-run-check { width:16px; height:16px; accent-color:var(--action-primary); }
    .wrm-state { display:inline-flex; align-items:center; border:1px solid var(--border-subtle); border-radius:999px; padding:3px 8px; font-size:10px; font-weight:700; }
    .wrm-state.succeeded { color:var(--status-success); }
    .wrm-state.failed,.wrm-state.unknown { color:var(--status-error); }
    .wrm-state.queued,.wrm-state.created,.wrm-state.ready,.wrm-state.pending { color:var(--status-warning); }
    .wrm-state.cancelled,.wrm-state.skipped { color:var(--text-secondary); }
    .wrm-group-tools { display:grid; gap:8px; margin-top:10px; }
    .wrm-group-actions,.wrm-toolbar { display:flex; align-items:center; flex-wrap:wrap; gap:8px; }
    .wrm-field { display:grid; gap:4px; min-width:0; color:var(--text-secondary); font-size:11px; }
    .wrm-field input,.wrm-field select { width:100%; padding:8px; border:1px solid var(--border-subtle); border-radius:7px; background:var(--bg-surface-elevated); color:inherit; font:inherit; }
    .wrm-button { padding:7px 10px; border:1px solid var(--border-subtle); border-radius:7px; background:var(--bg-surface-elevated); color:inherit; font:inherit; font-size:11px; cursor:pointer; }
    .wrm-button:disabled { opacity:.5; cursor:not-allowed; }
    .wrm-button.primary { border-color:var(--action-primary); }
    .wrm-detail { display:grid; gap:14px; min-width:0; }
    .wrm-diagnostic { display:grid; gap:6px; padding:12px; border:1px solid var(--status-error); border-radius:9px; background:var(--bg-surface-elevated); }
    .wrm-diagnostic h4 { margin:0; font-size:13px; }
    .wrm-diagnostic p { margin:0; font-size:12px; line-height:1.5; }
    .wrm-diagnostic small { color:var(--text-secondary); font-size:10px; }
    .wrm-detail-meta { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; margin-top:12px; }
    .wrm-meta-item { min-width:0; padding:9px; border-radius:8px; background:var(--bg-surface-elevated); }
    .wrm-meta-item small { display:block; color:var(--text-secondary); font-size:10px; }
.wrm-node-list,.wrm-events { display:grid; gap:7px; margin:10px 0 0; padding:0; list-style:none; }
    .wrm-node { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; gap:8px; padding:8px; border:1px solid var(--border-subtle); border-radius:8px; }
    .wrm-node-main { display:grid; gap:3px; min-width:0; }
    .wrm-node-main strong { font-size:11px; overflow-wrap:anywhere; }
.wrm-events li { padding:9px; border-radius:8px; background:var(--bg-surface-elevated); }
    .wrm-events time { display:block; color:var(--text-secondary); font-size:10px; }
    .wrm-events strong { display:block; margin-top:4px; font-size:11px; }
@media (max-width:760px) {
      .wrm-grid { grid-template-columns:minmax(0,1fr); }
      .wrm-detail-meta { grid-template-columns:minmax(0,1fr); }
    }`],
})
export class WorkflowRunMonitorComponent implements OnInit {
  @Input() language: UiLanguage = 'th';

  private readonly api = inject(WorkflowRunMonitorApi);
  private readonly destroyRef = inject(DestroyRef);
  private readonly listRefresh$ = new Subject<void>();
  private readonly detailRefresh$ = new Subject<void>();
  private detailSubscription?: Subscription;

  protected readonly runs = signal<WorkflowRunMonitorListItem[]>([]);
  protected readonly listHasSnapshot = signal(false);
  protected readonly listStatus = signal<MonitorStatus>('loading');
  protected readonly listCheckedAt = signal<string | null>(null);
  protected readonly selectedRunId = signal<string | null>(null);
  protected readonly detail = signal<WorkflowRunMonitorDetail | null>(null);
  protected readonly detailStatus = signal<MonitorStatus>('loading');
  protected readonly detailCheckedAt = signal<string | null>(null);
  protected readonly selectedForGroup = signal<string[]>([]);
  protected readonly editingManualGroup = signal(false);
  protected readonly groups = signal<MonitorGroup[]>([]);
  protected readonly groupsStatus = signal<MonitorStatus>('loading');
  protected readonly groupsError = signal<string | null>(null);
  protected readonly groupWritePending = signal(false);
  protected readonly groupName = signal('');
  protected readonly groupKind = signal<GroupKind>('manual');
  protected readonly groupState = signal<WorkflowRunState>('RUNNING');
  protected readonly selectedGroupId = signal<string | null>(null);
  protected readonly editingStateGroupId = signal<string | null>(null);

  protected readonly visibleRuns = computed(() => {
    const group = this.groups().find((item) => String(item.id) === this.selectedGroupId());
    if (!group) return this.runs();
    if (group.kind === 'manual') {
      if (this.editingManualGroup()) return this.runs();
      const ids = new Set(group.runIds);
      return this.runs().filter((run) => ids.has(run.workflow_run_id));
    }
    return this.runs().filter((run) => run.state === group.state);
  });

  protected readonly selectedGroup = computed(() =>
    this.groups().find((group) => String(group.id) === this.selectedGroupId()) ?? null,
  );

  protected readonly canCreateGroup = computed(() => {
    const name = this.groupName().trim();
    if (
      this.groupsStatus() !== 'connected'
      || this.groupWritePending()
      || this.groups().length >= 50
      || !name
      || name.length > 60
      || this.groups().some((group) => group.name.normalize('NFC').toLowerCase() === name.normalize('NFC').toLowerCase())
    ) {
      return false;
    }
    return this.groupKind() === 'state' || this.selectedForGroup().length > 0;
  });

  protected readonly selectedGroupMissingMemberCount = computed(() => {
    const group = this.selectedGroup();
    if (group?.kind !== 'manual') return 0;
    const visibleIds = new Set(this.runs().map((run) => run.workflow_run_id));
    return group.runIds.filter((runId) => !visibleIds.has(runId)).length;
  });

  protected readonly canSaveStateGroup = computed(() => {
    const editingId = this.editingStateGroupId();
    const name = this.groupName().trim();
    const group = this.selectedGroup();
    return !!editingId
      && group?.id === editingId
      && group.kind === 'state'
      && this.groupsStatus() === 'connected'
      && !this.groupWritePending()
      && !!name
      && name.length <= 60
      && !this.groups().some((item) =>
        item.id !== editingId
        && item.name.normalize('NFC').toLowerCase() === name.normalize('NFC').toLowerCase()
      );
  });

  ngOnInit(): void {
    this.loadGroups();
    merge(
      timer(0, 5000).pipe(
        filter((_, index) => this.hasActiveRuns() || index % 6 === 0),
      ),
      this.listRefresh$,
    ).pipe(
      exhaustMap(() => this.api.listRuns(25).pipe(
        tap((response) => {
          this.runs.set(response.runs);
          this.listHasSnapshot.set(true);
          this.listStatus.set('connected');
          this.listCheckedAt.set(new Date().toISOString());
        }),
        catchError(() => {
          this.listStatus.set(this.listHasSnapshot() ? 'stale' : 'unavailable');
          return EMPTY;
        }),
      )),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  protected isThai(): boolean {
    return this.language === 'th';
  }

  protected failureCodeLabel(code: NonNullable<WorkflowRunMonitorDetail['failure_diagnostic']>['failure_code']): string {
    const labels = {
      EXECUTION_PLAN_INVALID: ['โครงสร้าง Workflow ไม่ถูกต้อง', 'Workflow definition is invalid'],
      NODE_EXECUTION_REJECTED: ['Node ไม่ผ่านการตรวจสอบหรือทำงานไม่สำเร็จ', 'Node execution was rejected'],
      NODE_TIMEOUT: ['Node ใช้เวลานานเกินกำหนด', 'Node exceeded its execution limit'],
      WORKFLOW_TIMEOUT: ['Workflow ใช้เวลานานเกินกำหนด', 'Workflow exceeded its execution limit'],
      WORKER_INTERRUPTED: ['Worker หยุดก่อนยืนยันผล', 'Worker stopped before confirming the outcome'],
      WORKER_FAILURE: ['Runtime เกิดข้อผิดพลาด', 'Runtime encountered an operational failure'],
    } as const;
    return labels[code][this.isThai() ? 0 : 1];
  }

  protected failureStageLabel(stage: NonNullable<WorkflowRunMonitorDetail['failure_diagnostic']>['stage']): string {
    const labels = {
      WORKFLOW_VALIDATION: ['ตรวจสอบ Workflow', 'Workflow validation'],
      NODE_EXECUTION: ['ประมวลผล Node', 'Node execution'],
      WORKFLOW_EXECUTION: ['ประมวลผล Workflow', 'Workflow execution'],
      RECOVERY: ['กู้คืน Runtime', 'Runtime recovery'],
    } as const;
    return labels[stage][this.isThai() ? 0 : 1];
  }

  protected remediationLabel(code: NonNullable<WorkflowRunMonitorDetail['failure_diagnostic']>['remediation_code']): string {
    const labels = {
      REVIEW_WORKFLOW_DEFINITION: ['ตรวจสอบโครงสร้างและเส้นทางของ Workflow', 'Review the workflow graph and node registrations'],
      CHECK_NODE_CONFIGURATION: ['ตรวจสอบการตั้งค่าของ Node ที่ระบุ', 'Review the affected node configuration'],
      REDUCE_NODE_WORK: ['ลดงานของ Node และตรวจสอบขอบเขตเวลา', 'Reduce node work and review its time bound'],
      INSPECT_WORKFLOW_DURATION: ['ตรวจสอบจำนวนขั้นตอนและเวลารวมของ Workflow', 'Review workflow steps and total execution time'],
      REVIEW_UNKNOWN_RUN: ['ตรวจสอบ Run ก่อนดำเนินการใด ๆ ต่อ', 'Inspect the run before taking further action'],
      RETRY_AFTER_INSPECTION: ['ตรวจสอบสาเหตุก่อนสร้าง Run ใหม่', 'Inspect the cause before creating a new run'],
    } as const;
    return labels[code][this.isThai() ? 0 : 1];
  }

  protected refreshRuns(): void {
    this.listRefresh$.next();
  }

  protected refreshDetail(): void {
    this.detailRefresh$.next();
  }

  protected selectRun(runId: string): void {
    if (this.selectedRunId() === runId) return;
    this.detailSubscription?.unsubscribe();
    this.selectedRunId.set(runId);
    this.detail.set(null);
    this.detailStatus.set('loading');
    this.detailCheckedAt.set(null);

    this.detailSubscription = merge(
      timer(0, 5000).pipe(
        filter((_, index) => index === 0 || this.isSelectedRunActive()),
      ),
      this.detailRefresh$,
    ).pipe(
      exhaustMap(() => this.api.getRunMonitor(runId).pipe(
        tap((response) => {
          if (this.selectedRunId() !== runId) return;
          this.detail.set(response);
          this.detailStatus.set('connected');
          this.detailCheckedAt.set(new Date().toISOString());
        }),
        catchError(() => {
          if (this.selectedRunId() === runId) {
            this.detailStatus.set(this.detail() ? 'stale' : 'unavailable');
          }
          return EMPTY;
        }),
      )),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  protected isRunSelectedForGroup(runId: string): boolean {
    const group = this.selectedGroup();
    if (group?.kind === 'manual' && this.editingManualGroup()) {
      return group.runIds.includes(runId);
    }
    if (group?.kind === 'manual') return group.runIds.includes(runId);
    return this.selectedForGroup().includes(runId);
  }

  protected toggleRunForGroup(runId: string, checked: boolean): void {
    const group = this.selectedGroup();
    if (group?.kind === 'manual' && this.editingManualGroup()) {
      this.groups.update((current) => current.map((item) => {
        if (item.id !== group.id) return item;
        const runIds = new Set(item.runIds);
        if (checked) runIds.add(runId);
        else runIds.delete(runId);
        return { ...item, runIds: [...runIds] };
      }));
      return;
    }
    this.selectedForGroup.update((current) => {
      const next = new Set(current);
      if (checked) next.add(runId);
      else next.delete(runId);
      return [...next];
    });
  }

  protected updateGroupName(value: string): void {
    this.groupName.set(value.slice(0, 60));
  }

  protected updateGroupKind(value: string): void {
    if (value === 'manual' || value === 'state') this.groupKind.set(value);
  }

  protected updateGroupState(value: string): void {
    if (RUN_STATES.includes(value as WorkflowRunState)) this.groupState.set(value as WorkflowRunState);
  }

  protected selectGroup(value: string): void {
    this.selectedGroupId.set(value || null);
    this.editingManualGroup.set(false);
    this.editingStateGroupId.set(null);
    this.groupName.set('');
  }

  protected startStateGroupEditing(): void {
    const group = this.selectedGroup();
    if (!group || group.kind !== 'state' || this.groupWritePending()) return;
    this.editingStateGroupId.set(group.id);
    this.groupName.set(group.name);
    this.groupKind.set('state');
    this.groupState.set(group.state ?? 'RUNNING');
    this.groupsError.set(null);
  }

  protected saveStateGroup(): void {
    const group = this.selectedGroup();
    if (!group || group.kind !== 'state' || !this.canSaveStateGroup()) return;
    this.persistGroup({
      ...group,
      name: this.groupName().trim(),
      state: this.groupState(),
    }, true);
  }

  protected cancelStateGroupEditing(): void {
    this.editingStateGroupId.set(null);
    this.groupName.set('');
    this.groupsError.set(null);
  }

  protected toggleManualGroupEditing(): void {
    const group = this.selectedGroup();
    if (!group || group.kind !== 'manual' || this.groupWritePending()) return;
    if (this.editingManualGroup()) {
      this.persistGroup(group);
      return;
    }
    this.editingManualGroup.set(true);
    this.groupsError.set(null);
  }

  protected createGroup(): void {
    if (!this.canCreateGroup()) return;
    const body: WorkflowMonitorGroupWriteRequest = {
      name: this.groupName().trim(),
      kind: this.groupKind(),
      run_ids: this.groupKind() === 'manual' ? [...this.selectedForGroup()] : [],
      state: this.groupKind() === 'state' ? this.groupState() : null,
    };
    this.groupWritePending.set(true);
    this.groupsError.set(null);
    this.api.createGroup(body).pipe(
      tap((created) => {
        const group = this.mapGroup(created);
        this.groups.update((current) => [...current, group]);
        this.groupsStatus.set('connected');
        this.selectedGroupId.set(group.id);
        this.editingManualGroup.set(false);
        this.editingStateGroupId.set(null);
        this.groupName.set('');
        this.selectedForGroup.set([]);
      }),
      catchError((error: { status?: number }) => {
        this.groupsError.set(this.groupErrorMessage(error.status));
        if (error.status === 409) this.loadGroups();
        return EMPTY;
      }),
      finalize(() => this.groupWritePending.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  protected refreshGroups(): void {
    if (!this.groupWritePending()) this.loadGroups();
  }

  protected deleteSelectedGroup(): void {
    const id = this.selectedGroupId();
    if (id === null || this.groupWritePending()) return;
    this.groupWritePending.set(true);
    this.groupsError.set(null);
    this.api.deleteGroup(id).pipe(
      tap(() => {
        this.groups.update((current) => current.filter((group) => group.id !== id));
        this.selectedGroupId.set(null);
        this.editingManualGroup.set(false);
        this.editingStateGroupId.set(null);
      }),
      catchError((error: { status?: number }) => {
        this.groupsError.set(this.groupErrorMessage(error.status));
        if (error.status === 404 || error.status === 409) this.loadGroups();
        return EMPTY;
      }),
      finalize(() => this.groupWritePending.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  private loadGroups(): void {
    this.api.listGroups().pipe(
      tap((response) => {
        const groups = response.groups.map((group) => this.mapGroup(group));
        this.groups.set(groups);
        this.groupsStatus.set('connected');
        this.groupsError.set(null);
        if (this.selectedGroupId() && !groups.some((group) => group.id === this.selectedGroupId())) {
          this.selectedGroupId.set(null);
          this.editingManualGroup.set(false);
          this.editingStateGroupId.set(null);
        }
      }),
      catchError((error: { status?: number }) => {
        this.groupsStatus.set(this.groups().length > 0 ? 'stale' : 'unavailable');
        this.groupsError.set(this.groupErrorMessage(error.status));
        return EMPTY;
      }),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  private persistGroup(group: MonitorGroup, resetForm = false): void {
    this.groupWritePending.set(true);
    this.groupsError.set(null);
    this.api.updateGroup(group.id, {
      name: group.name,
      kind: group.kind,
      run_ids: group.kind === 'manual' ? [...group.runIds] : [],
      state: group.kind === 'state' ? group.state : null,
      expected_version: group.version,
    }).pipe(
      tap((updated) => {
        const next = this.mapGroup(updated);
        this.groups.update((current) => current.map((item) => item.id === next.id ? next : item));
        this.editingManualGroup.set(false);
        if (resetForm) {
          this.editingStateGroupId.set(null);
          this.groupName.set('');
        }
      }),
      catchError((error: { status?: number }) => {
        this.groupsError.set(this.groupErrorMessage(error.status));
        if (error.status === 409 || error.status === 404) {
          this.editingManualGroup.set(false);
          this.editingStateGroupId.set(null);
          this.groupName.set('');
          this.loadGroups();
        }
        return EMPTY;
      }),
      finalize(() => this.groupWritePending.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  private mapGroup(group: ApiMonitorGroup): MonitorGroup {
    return {
      id: group.group_id,
      name: group.name,
      kind: group.kind,
      runIds: [...group.run_ids],
      state: group.state,
      version: group.version,
    };
  }

  private groupErrorMessage(status?: number): string {
    if (status === 409) {
      return this.isThai()
        ? 'กลุ่มถูกแก้ไขจากที่อื่นหรือชื่อซ้ำ โปรดโหลดข้อมูลล่าสุดแล้วลองอีกครั้ง'
        : 'The group changed elsewhere or the name is already used. Reload and try again.';
    }
    if (status === 404) {
      return this.isThai()
        ? 'ไม่พบกลุ่มหรือ Run บางรายการ โปรดโหลดข้อมูลล่าสุด'
        : 'The group or one of its runs was not found. Reload the latest data.';
    }
    if (status === 503) {
      return this.isThai()
        ? 'พื้นที่จัดเก็บกลุ่มไม่พร้อมใช้งาน การบันทึกอาจสำเร็จแล้ว โปรดโหลดกลุ่มใหม่ก่อนลองซ้ำ'
        : 'Group storage is unavailable. The change may have committed; reload saved groups before retrying.';
    }
    return this.isThai()
      ? 'บันทึกกลุ่มไม่สำเร็จ โปรดลองอีกครั้ง'
      : 'Could not save the group. Please try again.';
  }

  protected stateLabel(state: WorkflowRunState): string {
    const th: Record<WorkflowRunState, string> = {
      CREATED: 'สร้างแล้ว · ยังไม่เข้าคิว',
      QUEUED: 'รอคิว',
      RUNNING: 'กำลังทำงาน',
      SUCCEEDED: 'สำเร็จ',
      FAILED: 'ล้มเหลว',
      CANCELLED: 'ยกเลิกแล้ว',
      UNKNOWN: 'ไม่ทราบผล',
    };
    const en: Record<WorkflowRunState, string> = {
      CREATED: 'Created · not queued',
      QUEUED: 'Queued',
      RUNNING: 'Running',
      SUCCEEDED: 'Succeeded',
      FAILED: 'Failed',
      CANCELLED: 'Cancelled',
      UNKNOWN: 'Unknown outcome',
    };
    return (this.isThai() ? th : en)[state];
  }

  protected nodeStateLabel(state: WorkflowNodeRunState): string {
    const th: Record<WorkflowNodeRunState, string> = {
      PENDING: 'รอดำเนินการ',
      READY: 'พร้อมทำงาน',
      RUNNING: 'กำลังทำงาน',
      SUCCEEDED: 'สำเร็จ',
      FAILED: 'ล้มเหลว',
      SKIPPED: 'ข้าม',
      UNKNOWN: 'ไม่ทราบผล',
    };
    const en: Record<WorkflowNodeRunState, string> = {
      PENDING: 'Pending',
      READY: 'Ready',
      RUNNING: 'Running',
      SUCCEEDED: 'Succeeded',
      FAILED: 'Failed',
      SKIPPED: 'Skipped',
      UNKNOWN: 'Unknown',
    };
    return (this.isThai() ? th : en)[state];
  }

  protected eventLabel(eventType: string): string {
    const labels: Record<string, [string, string]> = {
      'workflow.created': ['สร้าง Workflow Run', 'Workflow run created'],
      'workflow.queued': ['เข้าคิว Workflow Run', 'Workflow run queued'],
      'workflow.running': ['เริ่ม Workflow Run', 'Workflow run started'],
      'workflow.succeeded': ['Workflow Run สำเร็จ', 'Workflow run succeeded'],
      'workflow.failed': ['Workflow Run ล้มเหลว', 'Workflow run failed'],
      'workflow.cancelled': ['ยกเลิก Workflow Run', 'Workflow run cancelled'],
      'workflow.cancel_requested': ['ส่งคำขอยกเลิกแล้ว', 'Cancellation requested'],
      'workflow.unknown': ['ไม่สามารถยืนยันผล Workflow Run', 'Workflow run outcome unknown'],
      'node.ready': ['Node พร้อมทำงาน', 'Node ready'],
      'node.running': ['Node เริ่มทำงาน', 'Node started'],
      'node.succeeded': ['Node สำเร็จ', 'Node succeeded'],
      'node.failed': ['Node ล้มเหลว', 'Node failed'],
      'node.skipped': ['ข้าม Node', 'Node skipped'],
      'node.unknown': ['ไม่สามารถยืนยันผล Node', 'Node outcome unknown'],
    };
    return labels[eventType]?.[this.isThai() ? 0 : 1] ?? eventType;
  }

  protected nodeLabel(nodeId: string): string {
    return this.detail()?.definition.nodes.find((node) => node.node_id === nodeId)?.label ?? nodeId;
  }

  protected nodeType(nodeId: string): string {
    return this.detail()?.definition.nodes.find((node) => node.node_id === nodeId)?.type_id ?? '';
  }

  protected stateClass(state: string): string {
    return state.toLowerCase();
  }

  protected nodeTypeLabel(typeId: string): string {
    const labels: Record<string, [string, string]> = {
      'core.start': ['เริ่มต้น', 'Start'],
      'core.end': ['สิ้นสุด', 'End'],
      'core.condition': ['เงื่อนไข', 'Condition'],
      'capability.request': ['คำขอความสามารถ', 'Capability request'],
    };
    return labels[typeId]?.[this.isThai() ? 0 : 1] ?? typeId;
  }

  protected formatTime(value: string | null): string {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? '—'
      : date.toLocaleString(this.isThai() ? 'th-TH' : 'en-US');
  }

  protected isCancelRequested(): boolean {
    return this.detail()?.events.some((event) => event.event_type === 'workflow.cancel_requested') ?? false;
  }

  protected hasActiveRuns(): boolean {
    return this.runs().some((run) => ACTIVE_RUN_STATES.has(run.state));
  }

  protected isSelectedRunActive(): boolean {
    const state = this.detail()?.workflow_run.state;
    return state ? ACTIVE_RUN_STATES.has(state) : true;
  }

  protected get selectedForGroupCount(): number {
    return this.selectedForGroup().length;
  }

  protected get groupStateOptions(): WorkflowRunState[] {
    return RUN_STATES;
  }
}
