import { Component, DestroyRef, Input, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, Subscription, catchError, exhaustMap, forkJoin, timer } from 'rxjs';
import { BundleExecutionEvent, BundleStatusResponse, UiLanguage } from '../chat/chat-api';
import { ChatApi } from '../chat/chat-api';

@Component({
  selector: 'app-bundle-monitor',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section class="monitor" aria-label="Bundle execution monitor" aria-live="polite">
      <header>
        <div>
          <p class="eyebrow">P6-612-F6 · BUNDLE MONITOR</p>
          <h4>{{ isThai() ? 'ติดตามการติดตั้งทั้งชุด' : 'Bundle execution monitor' }}</h4>
        </div>
        <span class="read-only">READ ONLY</span>
      </header>
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      @if (status(); as bundle) {
        <div class="summary">
          <span>{{ isThai() ? 'สถานะชุด' : 'Bundle state' }}</span>
          <strong [attr.data-state]="bundle.execution_state || bundle.state">{{ stateLabel(bundle.execution_state || bundle.state) }}</strong>
          @if (bundle.current_item_id) {
            <small>{{ isThai() ? 'กำลังดำเนินการรายการ' : 'Current item' }}: {{ shortId(bundle.current_item_id) }}</small>
          }
        </div>
        <div class="items">
          @for (item of bundle.items; track item.item_id) {
            <article class="item">
              <div class="item-head">
                <div class="package">
                  <strong>{{ item.package_name }}</strong>
                  <small>{{ item.package_id }} · {{ item.version }} · {{ item.architecture }} · {{ item.scope }}</small>
                </div>
                <span class="state" [attr.data-state]="item.state">{{ stateLabel(item.state) }}</span>
              </div>
              @if (item.depends_on.length) {
                <small class="dependency">{{ isThai() ? 'ขึ้นกับ' : 'Depends on' }}: {{ dependencyNames(bundle, item.depends_on) }}</small>
              }
              @if (item.result_code) {
                <small class="result">{{ isThai() ? 'รหัสผลลัพธ์' : 'Result code' }}: {{ item.result_code }}</small>
              }
            </article>
          }
        </div>
      }
      @if (events().length) {
        <div class="timeline">
          <h5>{{ isThai() ? 'ประวัติการทำงาน' : 'Execution history' }}</h5>
          <ol>
            @for (event of events(); track event.sequence) {
              <li>
                <span class="event-type">{{ eventLabel(event) }}</span>
                <span>{{ stateLabel(event.state) }}</span>
                <time>{{ event.occurred_at | date:'short' }}</time>
                @if (event.result_code) { <small>{{ event.result_code }}</small> }
              </li>
            }
          </ol>
        </div>
      }
      <p class="notice">{{ isThai()
        ? 'หน้านี้แสดงสถานะจาก Backend เท่านั้น ไม่มีการสั่งติดตั้งซ้ำหรือเปลี่ยนผลลัพธ์'
        : 'Read-only backend status. This view cannot retry work or change outcomes.' }}</p>
    </section>
  `,
  styles: [`
    :host{display:block;margin-top:12px}.monitor{border:1px solid var(--line);border-radius:12px;padding:13px;background:var(--surface)}
    header,.item-head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}.eyebrow{margin:0 0 4px;font-size:9px;font-weight:800;letter-spacing:.12em;color:var(--muted)}
    h4{margin:0;font-size:13px}.read-only{font-size:8px;font-weight:800;letter-spacing:.08em;border:1px solid var(--line);border-radius:5px;padding:4px 6px;color:var(--muted)}
    .summary{display:grid;gap:3px;margin-top:10px;padding:9px;border-radius:8px;background:var(--active);font-size:10px}
    .summary strong{font-size:12px}.summary small,.package small,.dependency,.result{color:var(--muted);font-size:9px;overflow-wrap:anywhere}
    .items{display:grid;gap:7px;margin-top:9px}.item{padding:9px;border:1px solid var(--line);border-radius:8px}
    .package{display:grid;gap:3px;min-width:0}.package strong{font-size:11px}.state{font-size:9px;font-weight:800;white-space:nowrap;color:var(--muted)}
    [data-state=SUCCEEDED]{color:#28734e}[data-state=FAILED],[data-state=UNKNOWN],[data-state=BLOCKED_DEPENDENCY]{color:#b54747}
    [data-state=PAUSED_REBOOT],[data-state=REBOOT_REQUIRED]{color:#9a681e}
    .dependency,.result{display:block;margin-top:5px}.timeline{margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}
    h5{margin:0 0 7px;font-size:11px}.timeline ol{list-style:none;padding:0;margin:0;display:grid;gap:7px}
    .timeline li{display:grid;grid-template-columns:1fr auto;gap:3px 8px;padding:7px 8px;background:var(--active);border-radius:7px;font-size:9px}
    .event-type{font-weight:700}.timeline time{grid-column:1/-1;color:var(--muted);font-size:8px}.timeline small{grid-column:1/-1;color:var(--muted)}
    .notice,.error{font-size:9px;line-height:1.5;margin:9px 0 0;color:var(--muted)}.error{color:#b54747}
  `],
})
export class BundleMonitorComponent {
  private readonly api = inject(ChatApi);
  private readonly destroyRef = inject(DestroyRef);
  private polling?: Subscription;
  private lastSequence = 0;
  @Input() language: UiLanguage = 'th';
  @Input() set bundleId(value: string | null) {
    this.polling?.unsubscribe();
    this.status.set(null);
    this.events.set([]);
    this.error.set('');
    this.lastSequence = 0;
    if (!value || !/^[0-9a-f]{32}$/.test(value)) return;
    this.polling = timer(0, 2000).pipe(
      exhaustMap(() => forkJoin({
        status: this.api.getSoftwareBundleStatus(value),
        page: this.api.getSoftwareBundleEvents(value, this.lastSequence, 50),
      }).pipe(catchError(() => {
        this.error.set(this.isThai() ? 'อ่านสถานะชุดติดตั้งไม่ได้ กำลังตรวจสอบอีกครั้ง' : 'Bundle status is unavailable; checking again.');
        return EMPTY;
      }))),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe(({ status, page }) => {
      this.status.set(status);
      this.events.update(current => [...current, ...page.events].slice(-100));
      this.lastSequence = page.next_after_sequence;
      this.error.set('');
      if (this.isTerminal(status)) this.polling?.unsubscribe();
    });
  }
  protected readonly status = signal<BundleStatusResponse | null>(null);
  protected readonly events = signal<BundleExecutionEvent[]>([]);
  protected readonly error = signal('');
  protected isThai(): boolean { return this.language === 'th'; }
  protected stateLabel(state: string): string {
    if (!this.isThai()) return state.replaceAll('_', ' ');
    const labels: Record<string, string> = {
      AWAITING_APPROVAL: 'รออนุมัติ', APPROVED: 'อนุมัติแล้ว', EXPIRED: 'หมดอายุ', REVOKED: 'เพิกถอน',
      RUNNING: 'กำลังทำงาน', PAUSED_REBOOT: 'รอตรวจสอบหลังรีสตาร์ต', SUCCEEDED: 'สำเร็จ',
      COMPLETED_WITH_FAILURES: 'เสร็จแล้ว แต่มีรายการล้มเหลว', COMPLETED_WITH_UNKNOWN: 'เสร็จแล้ว แต่มีผลลัพธ์ไม่แน่ชัด',
      FAILED: 'ล้มเหลว', BLOCKED: 'ถูกระงับ', NOT_STARTED: 'ยังไม่เริ่ม', QUEUED: 'เข้าคิวแล้ว',
      CLAIMED: 'Worker รับงานแล้ว', VERIFYING: 'กำลังตรวจสอบ', UNKNOWN: 'ไม่ทราบผล',
      REBOOT_REQUIRED: 'ต้องรีสตาร์ต', BLOCKED_DEPENDENCY: 'รอ Dependency',
    };
    return labels[state] || state;
  }
  protected eventLabel(event: BundleExecutionEvent): string {
    if (event.event_code === 'BUNDLE_APPROVED') return this.isThai() ? 'อนุมัติ Bundle' : 'Bundle approved';
    if (event.event_code === 'BUNDLE_STATE_CHANGED') return this.isThai() ? 'เปลี่ยนสถานะ Bundle' : 'Bundle state changed';
    return this.isThai() ? 'เปลี่ยนสถานะโปรแกรม' : 'Child state changed';
  }
  protected dependencyNames(bundle: BundleStatusResponse, dependencies: string[]): string {
    return dependencies.map(id => bundle.items.find(item => item.item_id === id)?.package_name || this.shortId(id)).join(', ');
  }
  protected shortId(value: string): string { return value.slice(0, 8); }
  private isTerminal(bundle: BundleStatusResponse): boolean {
    return ['EXPIRED', 'REVOKED'].includes(bundle.state)
      || ['PAUSED_REBOOT', 'SUCCEEDED', 'COMPLETED_WITH_FAILURES', 'COMPLETED_WITH_UNKNOWN', 'FAILED', 'BLOCKED'].includes(bundle.execution_state || '');
  }
}
