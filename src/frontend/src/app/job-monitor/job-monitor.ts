import { Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, catchError, exhaustMap, filter, finalize, of, switchMap, tap, timer } from 'rxjs';
import { ChatApi, JobState, JobSummary, SoftwareInstallJobSummary, SoftwareUninstallJob, UiLanguage } from '../chat/chat-api';
import { WorkflowRunMonitorComponent } from '../workflow-run-monitor/workflow-run-monitor';

type InstalledInventoryReconciliation = {
  status: 'loading' | 'found' | 'not-listed' | 'ambiguous' | 'unavailable';
  version: string | null;
  matchCount: number;
};

const ACTIVE_STATES = new Set<JobState>([
  'QUEUED',
  'STARTING',
  'RUNNING',
  'VERIFYING',
  'REBOOT_REQUIRED',
  'CANCEL_REQUESTED',
]);

@Component({
  selector: 'app-job-monitor',
  standalone: true,
  templateUrl: './job-monitor.html',
  imports: [WorkflowRunMonitorComponent],
  styles: [`
    .jm-workspace-tabs { display:flex; gap:7px; margin:0 0 14px; border-bottom:1px solid var(--border,#dfe8e3); }
    .jm-workspace-tabs button { padding:9px 12px; border:0; border-bottom:2px solid transparent; background:transparent; color:var(--text-secondary,#68736d); font:inherit; font-size:12px; font-weight:600; cursor:pointer; }
    .jm-workspace-tabs button[aria-selected="true"] { border-bottom-color:var(--accent,#28734d); color:var(--text-primary,#1d302d); }
    .jm-result-code { display:flex; align-items:center; flex-wrap:wrap; gap:7px; min-width:0; color:var(--text-secondary,#68736d); font-size:11px; }
    .jm-result-code code { display:inline-block; max-width:100%; padding:3px 7px; border:1px solid var(--border-strong,#dfe8e3); border-radius:6px; color:var(--text-primary,#1d302d); background:var(--bg-surface-elevated,#f6f8f6); font:600 10px/1.4 ui-monospace, SFMono-Regular, Consolas, monospace; overflow-wrap:anywhere; }
    .jm-uninstall-item .status.queued, .jm-uninstall-item .status.claimed, .jm-uninstall-item .status.verifying { color:var(--status-warning,#9a6a16); }
    .jm-uninstall-item .status.running, .jm-uninstall-item .status.succeeded { color:var(--status-success,#28734d); }
    .jm-uninstall-item .status.failed, .jm-uninstall-item .status.unknown { color:var(--status-error,#b33b32); }
  `],
})
export class JobMonitorComponent implements OnInit {
  @Input() language: UiLanguage = 'th';

  private readonly api = inject(ChatApi);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly monitorTab = signal<'jobs' | 'workflows'>('jobs');
  protected readonly workflowMonitorOpened = signal(false);
  protected readonly tab = signal<'active' | 'history'>('active');
  protected readonly query = signal('');
  protected readonly selectedId = signal<string | null>(null);
  protected readonly jobs = signal<JobSummary[]>([]);
  protected readonly apiStatus = signal<'loading' | 'connected' | 'unavailable'>('loading');
  protected readonly lastCheckedAt = signal<string | null>(null);
  protected readonly installJobs = signal<SoftwareInstallJobSummary[]>([]);
  protected readonly installApiAvailable = signal<boolean | null>(null);
  protected readonly uninstallJobs = signal<SoftwareUninstallJob[]>([]);
  protected readonly uninstallApiAvailable = signal<boolean | null>(null);
  protected readonly uninstallRefreshing = signal(false);
  protected readonly installLastCheckedAt = signal<string | null>(null);
  protected readonly installRefreshing = signal(false);
  protected readonly installReconciliations = signal<Record<string, InstalledInventoryReconciliation>>({});

  protected readonly activeJobs = computed(() =>
    this.jobs().filter((job) => ACTIVE_STATES.has(job.state)),
  );
  protected readonly historyJobs = computed(() =>
    this.jobs().filter((job) => !ACTIVE_STATES.has(job.state)),
  );
  protected readonly visibleJobs = computed(() => {
    const rows = this.tab() === 'active' ? this.activeJobs() : this.historyJobs();
    const query = this.query().trim().toLowerCase();
    return rows.filter((job) =>
      !query || [job.job_id, job.tool_id].some((value) => value.toLowerCase().includes(query)),
    );
  });
  protected readonly selected = computed(() => {
    const rows = this.visibleJobs();
    return rows.find((job) => job.job_id === this.selectedId()) ?? rows[0] ?? null;
  });
  protected readonly totalCount = computed(() => this.jobs().length);
  protected readonly runningCount = computed(() =>
    this.jobs().filter((job) => job.state === 'RUNNING' || job.state === 'STARTING').length,
  );
  protected readonly queuedCount = computed(() =>
    this.jobs().filter((job) => job.state === 'QUEUED').length,
  );
  protected readonly verifyingCount = computed(() =>
    this.jobs().filter((job) => job.state === 'VERIFYING' || job.state === 'REBOOT_REQUIRED').length,
  );
  protected readonly failedCount = computed(() =>
    this.jobs().filter((job) => job.state === 'FAILED' || job.state === 'UNKNOWN').length,
  );

  ngOnInit(): void {
    let uninstallStatusChecked = false;
    timer(0, 5000)
      .pipe(
        filter(() => !uninstallStatusChecked || this.hasActiveUninstallJobs()),
        exhaustMap(() => this.api.getSoftwareUninstallJobs(50).pipe(catchError(() => of(null)))),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((response) => {
        uninstallStatusChecked = response !== null;
        if (response === null) {
          this.uninstallApiAvailable.set(false);
          return;
        }
        this.uninstallJobs.set(response.jobs);
        this.uninstallApiAvailable.set(true);
      });

    let installStatusChecked = false;
    timer(0, 5000)
      .pipe(
        filter(() => !installStatusChecked || this.hasActiveInstallJobs()),
        exhaustMap(() => this.api.getSoftwareInstallJobs(50).pipe(catchError(() => of(null)))),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((response) => {
        installStatusChecked = response !== null;
        if (response === null) {
          this.installApiAvailable.set(false);
          return;
        }
        this.installJobs.set(response.jobs);
        this.installLastCheckedAt.set(response.checked_at);
        this.installApiAvailable.set(true);
      });

    timer(0, 5000)
      .pipe(
        switchMap(() =>
          this.api.getJobs(25).pipe(
            tap((response) => {
              this.jobs.set(response.jobs);
              this.lastCheckedAt.set(response.checked_at);
              this.apiStatus.set('connected');
              if (!this.selectedId() && response.jobs.length > 0) {
                this.selectedId.set(response.jobs[0].job_id);
              }
            }),
            catchError(() => {
              this.jobs.set([]);
              this.selectedId.set(null);
              this.lastCheckedAt.set(null);
              this.apiStatus.set('unavailable');
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe();
  }

  private hasActiveUninstallJobs(): boolean {
    return this.uninstallJobs().some((job) =>
      ['QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING'].includes(job.state),
    );
  }

  protected uninstallStateLabel(state: SoftwareUninstallJob['state']): string {
    const th: Record<SoftwareUninstallJob['state'], string> = {
      QUEUED: 'รอ Worker รับงานถอนการติดตั้ง',
      CLAIMED: 'Worker รับงานถอนการติดตั้งแล้ว',
      RUNNING: 'กำลังถอนการติดตั้ง',
      VERIFYING: 'กำลังตรวจสอบผลการถอนการติดตั้ง',
      SUCCEEDED: 'ถอนการติดตั้งสำเร็จ',
      FAILED: 'ถอนการติดตั้งไม่สำเร็จ',
      UNKNOWN: 'ไม่สามารถยืนยันผลการถอนการติดตั้งได้',
    };
    const en: Record<SoftwareUninstallJob['state'], string> = {
      QUEUED: 'Queued for uninstall worker',
      CLAIMED: 'Claimed by uninstall worker',
      RUNNING: 'Uninstalling',
      VERIFYING: 'Verifying uninstall',
      SUCCEEDED: 'Uninstalled successfully',
      FAILED: 'Uninstall failed',
      UNKNOWN: 'Uninstall outcome unknown',
    };
    return (this.isThai() ? th : en)[state];
  }

  protected uninstallStateClass(state: SoftwareUninstallJob['state']): string {
    return state.toLowerCase();
  }

  protected refreshUninstallJobs(): void {
    if (this.uninstallRefreshing()) return;
    this.uninstallRefreshing.set(true);
    this.api.getSoftwareUninstallJobs(50).pipe(
      catchError(() => {
        this.uninstallApiAvailable.set(false);
        return of(null);
      }),
      finalize(() => this.uninstallRefreshing.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((response) => {
      if (!response) return;
      this.uninstallJobs.set(response.jobs);
      this.uninstallApiAvailable.set(true);
    });
  }

  private hasActiveInstallJobs(): boolean {
    return this.installJobs().some((job) =>
      ['QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING'].includes(job.state),
    );
  }

  protected installStateLabel(state: SoftwareInstallJobSummary['state']): string {
    const th: Record<SoftwareInstallJobSummary['state'], string> = {
      QUEUED: 'รอ Worker รับงาน',
      CLAIMED: 'Worker รับงานแล้ว',
      RUNNING: 'กำลังติดตั้ง',
      VERIFYING: 'กำลังตรวจสอบผลติดตั้ง',
      SUCCEEDED: 'ติดตั้งสำเร็จ',
      FAILED: 'ติดตั้งไม่สำเร็จ',
      REBOOT_REQUIRED: 'ต้องรีสตาร์ต',
      UNKNOWN: 'ไม่สามารถยืนยันผลได้',
    };
    const en: Record<SoftwareInstallJobSummary['state'], string> = {
      QUEUED: 'Queued for worker',
      CLAIMED: 'Claimed by worker',
      RUNNING: 'Installing',
      VERIFYING: 'Verifying installation',
      SUCCEEDED: 'Installed successfully',
      FAILED: 'Installation failed',
      REBOOT_REQUIRED: 'Restart required',
      UNKNOWN: 'Outcome unknown',
    };
    return (this.isThai() ? th : en)[state];
  }

  protected installNextStep(state: SoftwareInstallJobSummary['state']): string {
    const th: Partial<Record<SoftwareInstallJobSummary['state'], string>> = {
      SUCCEEDED: 'ตรวจสอบรายการโปรแกรมและเวอร์ชันที่ติดตั้งให้ตรงกับแผนที่อนุมัติ',
      FAILED: 'ตรวจสอบรหัสผลลัพธ์และเหตุการณ์ล่าสุด แล้วตรวจสอบสถานะโปรแกรมในเครื่องก่อนสร้างแผนใหม่ ระบบจะไม่ลองซ้ำอัตโนมัติ',
      REBOOT_REQUIRED: 'รีสตาร์ต Windows แล้วกดรีเฟรชสถานะเพื่อตรวจสอบอีกครั้ง งานยังไม่ถือว่าสำเร็จจนกว่าการตรวจสอบจะผ่าน',
      UNKNOWN: 'กดรีเฟรชเพื่ออ่านสถานะล่าสุด แล้วตรวจสอบรายการโปรแกรมแบบอ่านอย่างเดียว ห้ามส่งคำสั่งติดตั้งซ้ำจนกว่าจะยืนยันผลได้',
    };
    const en: Partial<Record<SoftwareInstallJobSummary['state'], string>> = {
      SUCCEEDED: 'Verify the installed package and version against the approved plan.',
      FAILED: 'Review the result code and recent events, then verify the installed state before creating a new plan. This job will not be retried automatically.',
      REBOOT_REQUIRED: 'Restart Windows, then refresh this status and verify again. The job is not complete until verification passes.',
      UNKNOWN: 'Refresh the latest status and inspect the installed-software inventory using read-only checks. Do not resubmit the install until the outcome is confirmed.',
    };
    return (this.isThai() ? th : en)[state] ?? '';
  }

  protected reconciliationFor(reservationId: string): InstalledInventoryReconciliation | null {
    return this.installReconciliations()[reservationId] ?? null;
  }

  protected reconcileInstalledState(job: SoftwareInstallJobSummary): void {
    const reservationId = job.reservation_id;
    if (this.reconciliationFor(reservationId)?.status === 'loading') return;
    this.installReconciliations.update((current) => ({
      ...current,
      [reservationId]: { status: 'loading', version: null, matchCount: 0 },
    }));

    this.api.getSoftwareUninstallInventory().pipe(
      catchError(() => of(null)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((inventory) => {
      let result: InstalledInventoryReconciliation;
      if (
        !inventory
        || inventory.read_only !== true
        || inventory.completeness !== 'WINGET_EXPORT_SOURCE_MATCHED_ONLY'
        || !Array.isArray(inventory.candidates)
      ) {
        result = { status: 'unavailable', version: null, matchCount: 0 };
      } else {
        const matches = inventory.candidates.filter((candidate) =>
          typeof candidate.package_id === 'string'
          && candidate.package_id.trim().toLowerCase() === job.package_id.trim().toLowerCase(),
        );
        if (matches.length === 1) {
          result = {
            status: 'found',
            version: matches[0].installed_version,
            matchCount: 1,
          };
        } else if (matches.length > 1) {
          result = { status: 'ambiguous', version: null, matchCount: matches.length };
        } else {
          result = { status: 'not-listed', version: null, matchCount: 0 };
        }
      }
      this.installReconciliations.update((current) => ({
        ...current,
        [reservationId]: result,
      }));
    });
  }

  protected refreshInstallJobs(): void {
    if (this.installRefreshing()) return;
    this.installRefreshing.set(true);
    this.api.getSoftwareInstallJobs(50).pipe(
      catchError(() => {
        this.installApiAvailable.set(false);
        return of(null);
      }),
      finalize(() => this.installRefreshing.set(false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((response) => {
      if (!response) return;
      this.installJobs.set(response.jobs);
      this.installLastCheckedAt.set(response.checked_at);
      this.installApiAvailable.set(true);
    });
  }

  protected installStateClass(state: SoftwareInstallJobSummary['state']): string {
    return state.toLowerCase();
  }

  protected isInstallActive(state: SoftwareInstallJobSummary['state']): boolean {
    return ['QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING', 'REBOOT_REQUIRED'].includes(state);
  }

  protected isThai(): boolean {
    return this.language === 'th';
  }

  protected stateLabel(state: JobState): string {
    const th: Record<JobState, string> = {
      QUEUED: 'รอคิว',
      STARTING: 'กำลังเริ่มงาน',
      RUNNING: 'กำลังทำงาน',
      VERIFYING: 'กำลังตรวจสอบผล',
      REBOOT_REQUIRED: 'รอรีสตาร์ต',
      CANCEL_REQUESTED: 'กำลังยกเลิก',
      SUCCEEDED: 'สำเร็จ',
      FAILED: 'ล้มเหลว',
      CANCELLED: 'ยกเลิกแล้ว',
      UNKNOWN: 'ไม่ทราบผล',
    };
    const en: Record<JobState, string> = {
      QUEUED: 'Queued',
      STARTING: 'Starting',
      RUNNING: 'Running',
      VERIFYING: 'Verifying',
      REBOOT_REQUIRED: 'Reboot required',
      CANCEL_REQUESTED: 'Cancelling',
      SUCCEEDED: 'Succeeded',
      FAILED: 'Failed',
      CANCELLED: 'Cancelled',
      UNKNOWN: 'Unknown',
    };
    return (this.isThai() ? th : en)[state];
  }

  protected jobNextStep(state: JobState): string {
    const th: Partial<Record<JobState, string>> = {
      SUCCEEDED: 'ตรวจสอบผลลัพธ์และเวอร์ชันที่ติดตั้งให้ตรงกับรายการที่อนุมัติ',
      FAILED: 'ตรวจสอบรหัสผลลัพธ์และเหตุการณ์ล่าสุด แล้วตรวจสอบสถานะโปรแกรมในเครื่องก่อนสร้างคำขอใหม่ ระบบจะไม่ลองซ้ำอัตโนมัติ',
      CANCELLED: 'ยืนยันว่า Process ที่เกี่ยวข้องหยุดทำงานแล้ว ก่อนสร้างคำขอใหม่',
      UNKNOWN: 'ตรวจสอบสถานะจริงแบบอ่านอย่างเดียวก่อน ห้ามส่งคำสั่งเดิมซ้ำจนกว่าจะยืนยันผลได้',
    };
    const en: Partial<Record<JobState, string>> = {
      SUCCEEDED: 'Verify the result and installed version against the approved request.',
      FAILED: 'Review the result code and recent events, then verify the installed state before creating a new request. This job will not be retried automatically.',
      CANCELLED: 'Confirm that related processes have stopped before creating a new request.',
      UNKNOWN: 'Reconcile the actual state using read-only checks. Do not resubmit the same command until its outcome is confirmed.',
    };
    return (this.isThai() ? th : en)[state] ?? '';
  }

  protected stateClass(state: JobState): string {
    return state.toLowerCase();
  }

  protected jobTitle(toolId: string): string {
    const known: Record<string, string> = {
      'software.install': this.isThai() ? 'ติดตั้งซอฟต์แวร์' : 'Install software',
      'software.remove': this.isThai() ? 'ถอนการติดตั้งซอฟต์แวร์' : 'Remove software',
    };
    return known[toolId] ?? toolId;
  }

  protected formatTime(value: string | null): string {
    if (!value) return this.isThai() ? '—' : '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString(this.isThai() ? 'th-TH' : 'en-US');
  }

  protected setMonitorTab(tab: 'jobs' | 'workflows'): void {
    this.monitorTab.set(tab);
    if (tab === 'workflows') this.workflowMonitorOpened.set(true);
  }

  protected setTab(tab: 'active' | 'history'): void {
    this.tab.set(tab);
    this.selectedId.set(null);
  }

  protected selectJob(jobId: string): void {
    this.selectedId.set(jobId);
  }

  protected refresh(): void {
    this.api.getJobs(25).subscribe({
      next: (response) => {
        this.jobs.set(response.jobs);
        this.lastCheckedAt.set(response.checked_at);
        this.apiStatus.set('connected');
      },
      error: () => {
        this.jobs.set([]);
        this.selectedId.set(null);
        this.lastCheckedAt.set(null);
        this.apiStatus.set('unavailable');
      },
    });
  }
}
