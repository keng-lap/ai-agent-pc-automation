import { Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, Subject, Subscription, catchError, exhaustMap, filter, merge, tap, timer } from 'rxjs';
import { UiLanguage } from '../chat/chat-api';
import {
  WorkflowNodeRunState,
  WorkflowRunMonitorApi,
  WorkflowRunMonitorDetail,
  WorkflowRunMonitorListItem,
  WorkflowRunState,
} from './workflow-run-monitor-api';

type MonitorStatus = 'loading' | 'connected' | 'stale' | 'unavailable';
type GroupKind = 'manual' | 'state';

interface MonitorGroup {
  id: number;
  name: string;
  kind: GroupKind;
  runIds: string[];
  state: WorkflowRunState | null;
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
  styles: [`
    :host { display:block; color:var(--text-primary,#e7ece9); }
    .wrm { display:grid; gap:14px; min-width:0; }
    .wrm-head,.wrm-panel-head,.wrm-detail-head { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; flex-wrap:wrap; }
    .wrm-head h3 { margin:0; font-size:16px; }
    .wrm-head p,.wrm-subtle,.wrm-note { margin:4px 0 0; color:var(--text-secondary,#a3ada7); font-size:12px; line-height:1.5; }
    .wrm-connection,.wrm-empty,.wrm-notice { border:1px solid var(--border,#34413a); border-radius:10px; padding:12px; color:var(--text-secondary,#a3ada7); font-size:12px; }
    .wrm-connection[role="alert"] { border-color:var(--status-error,#b54747); }
    .wrm-grid { display:grid; grid-template-columns:minmax(250px,0.9fr) minmax(0,1.5fr); gap:14px; align-items:start; }
    .wrm-panel { min-width:0; border:1px solid var(--border,#34413a); border-radius:12px; padding:12px; background:var(--bg-surface,#17211c); }
    .wrm-panel h4 { margin:0; font-size:13px; }
    .wrm-list { display:grid; gap:7px; margin-top:10px; }
    .wrm-run { display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:9px; width:100%; padding:10px; border:1px solid var(--border,#34413a); border-radius:9px; background:transparent; color:inherit; text-align:left; cursor:pointer; }
    .wrm-run[aria-pressed="true"] { border-color:var(--accent,#4b9874); background:var(--bg-surface-elevated,#202d26); }
    .wrm-run-main { display:grid; gap:3px; min-width:0; }
    .wrm-run-main strong { overflow-wrap:anywhere; font-size:12px; }
    .wrm-run-main small { color:var(--text-secondary,#a3ada7); font-size:10px; overflow-wrap:anywhere; }
    .wrm-run-check { width:16px; height:16px; accent-color:var(--accent,#4b9874); }
    .wrm-state { display:inline-flex; align-items:center; width:max-content; max-width:100%; border:1px solid var(--border,#34413a); border-radius:999px; padding:3px 8px; font-size:10px; font-weight:700; overflow-wrap:anywhere; }
    .wrm-state.succeeded { color:var(--status-success,#68bd8b); }
    .wrm-state.failed,.wrm-state.unknown { color:var(--status-error,#ef7770); }
    .wrm-state.queued,.wrm-state.created,.wrm-state.ready,.wrm-state.pending { color:var(--status-warning,#e0b45f); }
    .wrm-state.cancelled,.wrm-state.skipped { color:var(--text-secondary,#a3ada7); }
    .wrm-group-tools { display:grid; gap:8px; margin-top:10px; }
    .wrm-field { display:grid; gap:4px; min-width:0; color:var(--text-secondary,#a3ada7); font-size:11px; }
    .wrm-field input,.wrm-field select { width:100%; min-width:0; padding:8px; border:1px solid var(--border,#34413a); border-radius:7px; background:var(--bg-surface-elevated,#202d26); color:inherit; font:inherit; }
    .wrm-group-actions { display:flex; align-items:center; flex-wrap:wrap; gap:7px; }
    .wrm-button { border:1px solid var(--border,#45544b); border-radius:7px; padding:7px 10px; background:var(--bg-surface-elevated,#202d26); color:inherit; font:inherit; font-size:11px; cursor:pointer; }
    .wrm-button:disabled { opacity:.5; cursor:not-allowed; }
    .wrm-button.primary { border-color:var(--accent,#4b9874); }
    .wrm-detail { display:grid; gap:14px; min-width:0; }
    .wrm-detail-meta { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; margin-top:12px; }
    .wrm-meta-item { min-width:0; padding:9px; border-radius:8px; background:var(--bg-surface-elevated,#202d26); }
    .wrm-meta-item small { display:block; color:var(--text-secondary,#a3ada7); font-size:10px; }
    .wrm-meta-item strong,.wrm-meta-item code { display:block; margin-top:3px; font-size:11px; overflow-wrap:anywhere; }
    .wrm-node-list,.wrm-events { display:grid; gap:7px; margin:10px 0 0; padding:0; list-style:none; }
    .wrm-node { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:8px; align-items:center; padding:8px; border:1px solid var(--border,#34413a); border-radius:8px; }
    .wrm-node-main { display:grid; gap:3px; min-width:0; }
    .wrm-node-main strong { font-size:11px; overflow-wrap:anywhere; }
    .wrm-node-main small { color:var(--text-secondary,#a3ada7); font-size:10px; }
    .wrm-events li { display:grid; grid-template-columns:1fr auto; gap:4px 8px; padding:9px; border-radius:8px; background:var(--bg-surface-elevated,#202d26); }
    .wrm-events time,.wrm-events p { grid-column:1/-1; margin:0; }
    .wrm-events time { color:var(--text-secondary,#a3ada7); font-size:10px; }
    .wrm-events strong { font-size:11px; }
    .wrm-events p { color:var(--text-secondary,#a3ada7); font-size:11px; line-height:1.45; overflow-wrap:anywhere; }
    .wrm-toolbar { display:flex; align-items:center; flex-wrap:wrap; gap:8px; }
    .wrm-toolbar small { color:var(--text-secondary,#a3ada7); font-size:10px; }
    @media (max-width:760px) {
      .wrm-grid { grid-template-columns:minmax(0,1fr); }
      .wrm-detail-meta { grid-template-columns:minmax(0,1fr); }
      .wrm-run { grid-template-columns:auto minmax(0,1fr); }
      .wrm-run > .wrm-state { grid-column:2; }
    }
  `],
})
export class WorkflowRunMonitorComponent implements OnInit {
  @Input() language: UiLanguage = 'th';

  private readonly api = inject(WorkflowRunMonitorApi);
  private readonly destroyRef = inject(DestroyRef);
  private readonly listRefresh$ = new Subject<void>();
  private readonly detailRefresh$ = new Subject<void>();
  private detailSubscription?: Subscription;
  private nextGroupId = 1;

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
  protected readonly groupName = signal('');
  protected readonly groupKind = signal<GroupKind>('manual');
  protected readonly groupState = signal<WorkflowRunState>('RUNNING');
  protected readonly selectedGroupId = signal<string | null>(null);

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
    if (!name || name.length > 60 || this.groups().some((group) => group.name.toLowerCase() === name.toLowerCase())) {
      return false;
    }
    return this.groupKind() === 'state' || this.selectedForGroup().length > 0;
  });

  ngOnInit(): void {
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
  }

  protected toggleManualGroupEditing(): void {
    if (this.selectedGroup()?.kind === 'manual') {
      this.editingManualGroup.update((editing) => !editing);
    }
  }

  protected createGroup(): void {
    if (!this.canCreateGroup()) return;
    const group: MonitorGroup = {
      id: this.nextGroupId++,
      name: this.groupName().trim(),
      kind: this.groupKind(),
      runIds: this.groupKind() === 'manual' ? [...this.selectedForGroup()] : [],
      state: this.groupKind() === 'state' ? this.groupState() : null,
    };
    this.groups.update((current) => [...current, group]);
    this.selectedGroupId.set(String(group.id));
    this.editingManualGroup.set(false);
    this.groupName.set('');
    this.selectedForGroup.set([]);
  }

  protected deleteSelectedGroup(): void {
    const id = this.selectedGroupId();
    if (id === null) return;
    this.groups.update((current) => current.filter((group) => String(group.id) !== id));
    this.selectedGroupId.set(null);
    this.editingManualGroup.set(false);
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
