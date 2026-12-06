import { Component, Input, inject, signal } from '@angular/core';
import { BundleMonitorComponent } from './bundle-monitor/bundle-monitor';
import {
  ChatApi,
  SecondaryDiscoveryCandidate,
  SoftwareDiscoveryCandidate,
  SoftwareDiscoveryResponse,
  SoftwareMultiSourceSearchResponse,
  SoftwareInstallProposalResponse,
  BundleApprovalChallenge,
  StorageSnapshot,
  UiLanguage,
} from './chat/chat-api';

interface SetupProposal {
  name: string;
  version: string;
  purpose: string;
  suggested_source: string;
  suggested_method: string;
}
interface SetupRow {
  key: number;
  proposal: SetupProposal;
  status: 'PROPOSED' | 'SEARCHING' | 'NEEDS_SELECTION' | 'LOADING_VERSIONS' | 'VERSION_REQUIRED' | 'VERIFYING' | 'RESOLVED' | 'BLOCKED' | 'EXCLUDED';
  search?: SoftwareMultiSourceSearchResponse;
  selectedCandidate?: Extract<SoftwareDiscoveryCandidate, { source: 'microsoft-winget-source2' }>;
  secondaryCandidates: SecondaryDiscoveryCandidate[];
  versions: string[];
  selectedVersion: string;
  architecture: 'x86' | 'x64' | 'arm64';
  scope: 'user' | 'machine';
  result?: SoftwareDiscoveryResponse;
  error?: string;
  dependsOn: number[];
}

interface CreatedBundleChild {
  row: SetupRow;
  proposal: SoftwareInstallProposalResponse;
}

@Component({
  selector: 'app-setup-list',
  standalone: true,
  imports: [BundleMonitorComponent],
  template: `
    <section class="setup" aria-label="Setup List">
      <header class="setup-head">
        <div>
          <p class="eyebrow">P6-612-B · SETUP LIST</p>
          <h3>{{ isThai() ? 'รายการเตรียมเครื่อง' : 'Environment setup list' }}</h3>
          @if (environment) {
            <p class="muted"><strong>{{ environment.name }}</strong> · {{ environment.purpose }}</p>
            <p class="muted">{{ environment.development_type }} · {{ environment.framework_version }}</p>
          }
        </div>
        <span class="review-only">BUNDLE APPROVAL</span>
      </header>

      <section class="storage-panel" aria-label="พื้นที่จัดเก็บข้อมูล" aria-live="polite">
        <div class="storage-heading">
          <div>
            <strong>{{ isThai() ? 'พื้นที่ว่างในไดรฟ์' : 'Available drive space' }}</strong>
            <p class="muted">{{ isThai() ? 'ข้อมูลล่าสุดจากเครื่องนี้ · ไม่ใช่ขนาดที่โปรแกรมต้องใช้' : 'Live local capacity · not the package size requirement' }}</p>
          </div>
          <button type="button" class="secondary" (click)="refreshStorage()" [disabled]="storageLoading() || busy()">
            {{ storageLoading() ? (isThai() ? 'กำลังตรวจสอบ…' : 'Checking…') : (isThai() ? 'รีเฟรช' : 'Refresh') }}
          </button>
        </div>
        @if (storageSnapshot(); as snapshot) {
          @if (snapshot.available && snapshot.drives.length) {
            <div class="drive-list">
              @for (drive of snapshot.drives; track drive.drive) {
                <div class="drive-row">
                  <strong>{{ drive.drive }}</strong>
                  <span>{{ isThai() ? 'ว่าง' : 'Free' }} {{ formatStorageBytes(drive.free_bytes) }} / {{ formatStorageBytes(drive.total_bytes) }}</span>
                  @if (drive.is_staging_volume) {
                    <span class="staging-label">{{ isThai() ? 'ไดรฟ์เก็บไฟล์ติดตั้ง' : 'Installer staging drive' }}</span>
                  }
                </div>
              }
            </div>
            @if (!hasStagingVolume(snapshot)) {
              <p class="storage-note">{{ isThai() ? 'ไม่พบไดรฟ์เก็บไฟล์ติดตั้ง จึงยังอนุมัติชุดติดตั้งไม่ได้' : 'The installer staging drive could not be identified; bundle approval is unavailable.' }}</p>
            }
            @if (snapshot.reason === 'partial') {
              <p class="storage-note">{{ isThai() ? 'อ่านข้อมูลได้บางไดรฟ์ ไดรฟ์ที่เข้าถึงไม่ได้จะไม่แสดง' : 'Some drives could not be read and are omitted.' }}</p>
            }
          } @else {
            <p class="storage-note">{{ isThai() ? 'ไม่สามารถอ่านพื้นที่ไดรฟ์บนระบบนี้ได้' : 'Drive capacity is unavailable on this system.' }}</p>
          }
        } @else if (storageLoading()) {
          <p class="storage-note">{{ isThai() ? 'กำลังอ่านพื้นที่ไดรฟ์…' : 'Reading drive capacity…' }}</p>
        } @else {
          <p class="storage-note">{{ storageError() || (isThai() ? 'ยังไม่มีข้อมูลพื้นที่ไดรฟ์' : 'Drive capacity has not been loaded.') }}</p>
        }
        <p class="storage-note">{{ isThai() ? 'ขนาดดาวน์โหลด ขนาดหลังติดตั้ง และไดรฟ์ปลายทางอาจไม่เปิดเผย จะแสดงเป็นไม่ทราบแทนการคาดเดา' : 'Download size, installed size, and final destination may be unknown; the app will not guess.' }}</p>
      </section>

      @if (activeBundleId() || approvalChallenge() || bundleId) {
        <app-bundle-monitor [bundleId]="activeBundleId() || approvalChallenge()?.bundle_id || bundleId" [language]="language" />
      }

      <div class="rows">
        @for (row of rows(); track row.key) {
          <article class="setup-row">
            <div class="row-title">
              <div><strong>{{ row.proposal.name }}</strong><span>{{ isThai() ? 'เวอร์ชันที่เสนอ' : 'Requested version' }}: {{ row.proposal.version }}</span></div>
              <span class="state" [attr.data-state]="row.status">{{ statusLabel(row.status) }}</span>
            </div>
            <p class="muted">{{ row.proposal.purpose }}</p>
            <p class="hint">{{ isThai() ? 'ข้อเสนอจาก Gemini (ยังไม่ใช่ข้อมูลที่เชื่อถือได้)' : 'Gemini suggestion (untrusted proposal)' }} · {{ row.proposal.suggested_source }} / {{ row.proposal.suggested_method }}</p>

            @if (row.status !== 'EXCLUDED' && dependencyOptions(row.key).length) {
              <fieldset class="dependencies" [disabled]="locked() || busy()">
                <legend>{{ isThai() ? 'รายการที่ต้องติดตั้งให้สำเร็จก่อน' : 'Install only after these items succeed' }}</legend>
                @for (dependency of dependencyOptions(row.key); track dependency.key) {
                  <label><input type="checkbox" [checked]="row.dependsOn.includes(dependency.key)" (change)="setDependency(row.key, dependency.key, $any($event.target).checked)" /> {{ dependency.proposal.name }}</label>
                }
              </fieldset>
            }
            @if (row.status === 'EXCLUDED') {
              <p class="muted">{{ isThai() ? 'รายการนี้ถูกแยกออกจากชุดเตรียมเครื่อง' : 'This item is excluded from the setup list.' }}</p>
              <button type="button" class="secondary" [disabled]="busy() || locked()" (click)="restore(row.key)">{{ isThai() ? 'นำกลับเข้ารายการ' : 'Restore item' }}</button>
            } @else {
            @if (row.status === 'PROPOSED' || row.status === 'BLOCKED') {
              <button type="button" class="secondary" [disabled]="busy() || locked()" (click)="discover(row.key)">{{ isThai() ? 'ค้นหาแหล่งโปรแกรม' : 'Discover package' }}</button>
            }
            @if (row.error) { <p class="error" role="alert">{{ row.error }}</p> }

            @if (row.search; as search) {
              @if (search.candidates.length > 0) {
                <div class="candidate-list">
                  <strong>{{ isThai() ? 'เลือก Candidate จาก Backend' : 'Select a backend candidate' }}</strong>
                  @for (candidate of search.candidates; track $index) {
                    @if (candidate.source === 'microsoft-winget-source2') {
                      <button type="button" class="candidate" [disabled]="busy() || locked()" (click)="selectCandidate(row.key, candidate)">
                        <span><strong>{{ candidate.name }}</strong><small>{{ candidate.package_id }} · WinGet · {{ candidate.latest_version }}</small></span><span>เลือก</span>
                      </button>
                    } @else {
                      <div class="candidate informational">
                        <span><strong>{{ candidate.name }}</strong><small>{{ candidate.source }} · {{ candidate.source_id }} · {{ candidate.version }}</small><small>{{ isThai() ? 'ข้อมูลประกอบเท่านั้น — ยังไม่รองรับการติดตั้ง' : 'Informational only — installation is not supported' }}</small></span>
                        <span>CONDITIONAL</span>
                      </div>
                    }
                  }
                </div>
              } @else {
                <p class="muted">{{ isThai() ? 'ไม่พบ Candidate ที่ตรงกัน' : 'No matching candidates found' }}</p>
              }
            }

            @if (row.status === 'VERSION_REQUIRED' || row.status === 'RESOLVED') {
              <div class="selectors">
                <label>{{ isThai() ? 'เวอร์ชัน' : 'Version' }}
                  <select [disabled]="locked()" [value]="row.selectedVersion" (change)="setVersion(row.key, $any($event.target).value)">
                    <option value="">{{ isThai() ? 'เลือกเวอร์ชัน' : 'Select a version' }}</option>
                    @for (version of row.versions; track version) { <option [value]="version">{{ version }}</option> }
                  </select>
                </label>
                <label>{{ isThai() ? 'สถาปัตยกรรม' : 'Architecture' }}
                  <select [disabled]="locked()" [value]="row.architecture" (change)="setArchitecture(row.key, $any($event.target).value)">
                    <option value="x64">x64</option><option value="x86">x86</option><option value="arm64">ARM64</option>
                  </select>
                </label>
                <label>{{ isThai() ? 'ขอบเขต' : 'Scope' }}
                  <select [disabled]="locked()" [value]="row.scope" (change)="setScope(row.key, $any($event.target).value)">
                    <option value="user">{{ isThai() ? 'ผู้ใช้ปัจจุบัน' : 'Current user' }}</option>
                    <option value="machine">{{ isThai() ? 'ทั้งเครื่อง' : 'Machine-wide' }}</option>
                  </select>
                </label>
                <button type="button" [disabled]="busy() || locked() || !row.selectedVersion" (click)="verifyVersion(row.key)">{{ isThai() ? 'ตรวจสอบเวอร์ชันนี้' : 'Resolve this version' }}</button>
              </div>
            }

            @if (row.result?.candidate; as candidate) {
              <div class="evidence">
                <strong>{{ isThai() ? 'ข้อมูลที่ Backend ตรวจพบ' : 'Backend-resolved metadata' }}</strong>
                <span>WinGet · {{ candidate.package_id }} · {{ candidate.version }} · {{ candidate.architecture }} · {{ candidate.scope }}</span>
                <span>{{ isThai() ? 'Publisher' : 'Publisher' }}: {{ candidate.publisher }} — {{ candidate.publisher_verification }}</span>
                <span>{{ isThai() ? 'สถานะ' : 'Status' }}: {{ candidate.status }} · {{ candidate.limitations.join(', ') || (isThai() ? 'ไม่มีข้อจำกัดที่รายงาน' : 'No reported limitations') }}</span>
              </div>
            }
            <button type="button" class="remove" [disabled]="busy() || locked()" (click)="remove(row.key)">{{ isThai() ? 'แยกรายการนี้ออก' : 'Exclude from setup' }}</button>
            }
          </article>
        }
      </div>

      <div class="add-row">
        <label for="setup-add">{{ isThai() ? 'เพิ่มรายการเอง' : 'Add a package suggestion' }}</label>
        <div><input id="setup-add" maxlength="256" [disabled]="busy() || locked()" [value]="newName()" (input)="newName.set($any($event.target).value)" [placeholder]="isThai() ? 'ชื่อโปรแกรม' : 'Package name'" />
          <button type="button" class="secondary" [disabled]="busy() || locked() || rows().length >= 20 || !newName().trim()" (click)="add()">{{ isThai() ? 'เพิ่ม' : 'Add' }}</button></div>
      </div>
      <footer class="review-footer">
        <span class="muted">{{ isThai() ? 'ต้องตรวจสอบเวอร์ชันของทุกรายการก่อนสร้าง Bundle' : 'Resolve every included item before creating a bundle.' }}</span>
        <button type="button" (click)="reviewList()" [disabled]="busy() || locked() || activeRows().length < 2">{{ isThai() ? 'ตรวจทานรายการนี้' : 'Review this list' }}</button>
      </footer>
      @if (listError()) { <p class="error" role="alert">{{ listError() }}</p> }
      @if (reviewedRevision() === revision() && !approvalChallenge() && !activeBundleId()) {
        <p class="review-note" role="status">{{ isThai() ? 'ตรวจทานแล้ว — ยังไม่มีการอนุมัติหรือเริ่มติดตั้ง' : 'Reviewed — no approval or installation has started.' }}</p>
        <button type="button" class="approve-bundle" (click)="createBundleApproval()" [disabled]="busy() || locked()">{{ isThai() ? 'อนุมัติทั้งชุดและเริ่มดำเนินการ' : 'Approve bundle and start execution' }}</button>
      }
      @if (approvalNotice()) { <p class="partial-note" role="status">{{ approvalNotice() }}</p> }
      @if (approvalError()) { <p class="error" role="alert">{{ approvalError() }}</p> }
      @if (approvalChallenge(); as challenge) {
        <section class="approval-panel" aria-label="Bundle approval">
          <strong>{{ isThai() ? 'ยืนยันการอนุมัติทั้งชุด' : 'Confirm bundle-wide approval' }}</strong>
          <p>{{ isThai() ? 'รายการในชุด' : 'Programs in this bundle' }}: {{ challenge.item_count }} · {{ isThai() ? 'Digest' : 'Digest' }}: {{ challenge.bundle_digest.slice(0, 16) }}…</p>
          <label>{{ isThai() ? 'รหัส TOTP (ครั้งเดียวสำหรับทั้งชุด)' : 'TOTP (one code for the entire bundle)' }}
            <input inputmode="numeric" autocomplete="one-time-code" maxlength="8" [value]="totpCode()" (input)="setTotpCode($any($event.target).value)" />
          </label>
          <button type="button" class="approve-bundle" (click)="confirmBundleApproval()" [disabled]="busy() || totpCode().length < 6">{{ isThai() ? 'ยืนยัน TOTP และเริ่มชุดงาน' : 'Confirm TOTP and start bundle' }}</button>
        </section>
      }
      @if (activeBundleId()) {
        <p class="review-note" role="status">{{ isThai() ? 'อนุมัติชุดแล้ว — กำลังติดตามผลจาก Backend' : 'Bundle approved — monitoring backend execution.' }}</p>
      }
    </section>
  `,
  styles: [`
    :host{display:block;margin-top:14px}.setup{border:1px solid var(--line);border-radius:14px;padding:15px;background:var(--surface-raised)}
    .setup-head,.row-title,.review-footer{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}.eyebrow{margin:0 0 5px;font-size:9px;font-weight:800;letter-spacing:.13em;color:var(--muted)}
    h3{margin:0;font-size:15px}.muted,.hint{display:block;margin:5px 0;color:var(--muted);font-size:11px;line-height:1.5}.hint{font-size:10px}
    .review-only{border:1px solid #c8d8d0;padding:5px 8px;border-radius:6px;color:#28634b;background:#edf5ef;font-size:9px;font-weight:800;white-space:nowrap}
    .rows{display:grid;gap:10px;margin-top:12px}.setup-row{padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
    .row-title strong,.row-title span{display:block}.row-title>div>span{margin-top:3px;color:var(--muted);font-size:10px}
    .state{font-size:9px;font-weight:800;color:var(--muted);white-space:nowrap}.state[data-state=RESOLVED]{color:#28634b}
    button{border:0;border-radius:7px;padding:8px 10px;background:#285d50;color:white;font:inherit;font-size:10px;font-weight:700;cursor:pointer}
    button:disabled{opacity:.45;cursor:not-allowed}.secondary{background:var(--active);border:1px solid var(--line);color:var(--ink)}
    .candidate-list{display:grid;gap:6px;margin-top:10px}.candidate-list>strong{font-size:10px}.candidate{display:flex;justify-content:space-between;align-items:center;gap:10px;text-align:left;width:100%}
    .candidate span:first-child{min-width:0}.candidate small{display:block;overflow-wrap:anywhere;font-size:9px;font-weight:400;opacity:.8}.candidate.informational{background:var(--active);color:var(--ink);border:1px solid var(--line);cursor:default}
    .selectors{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:10px}.selectors label,.add-row label{display:grid;gap:4px;font-size:10px;font-weight:700}
    select,input{box-sizing:border-box;min-width:0;width:100%;padding:8px;border:1px solid var(--line-strong);border-radius:7px;background:var(--surface);color:var(--ink);font:inherit;font-size:10px}
    .selectors button{grid-column:1/-1}.evidence{display:grid;gap:4px;margin-top:10px;padding:10px;border:1px solid var(--line);border-radius:8px;font-size:10px;overflow-wrap:anywhere}.evidence strong{font-size:11px}
    .remove{margin-top:10px;background:transparent;color:var(--muted);padding:4px 0}.error{color:#b54747;font-size:10px}
    .add-row{margin-top:12px;padding-top:12px;border-top:1px solid var(--line)}.add-row>div{display:flex;gap:7px;margin-top:5px}.add-row input{flex:1}
    .review-footer{align-items:center;margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}.review-footer .muted{max-width:65%}.review-note{font-size:11px;color:#28634b}.partial-note{padding:8px 10px;border:1px solid var(--line);border-radius:8px;font-size:11px;color:var(--ink);background:var(--active)}
    .storage-panel{margin-top:12px;padding:11px 12px;border:1px solid var(--line);border-radius:9px;background:var(--surface)}
    .storage-heading{display:flex;justify-content:space-between;align-items:center;gap:10px}.storage-heading strong{font-size:12px}
    .drive-list{display:grid;gap:6px;margin-top:8px}.drive-row{display:grid;grid-template-columns:42px minmax(0,1fr) auto;align-items:center;gap:8px;font-size:11px}
    .staging-label{padding:3px 6px;border:1px solid var(--line);border-radius:5px;color:var(--muted);font-size:10px}
    .storage-note{margin:7px 0 0;color:var(--muted);font-size:11px;line-height:1.5}
    .dependencies{display:flex;flex-wrap:wrap;gap:8px;margin:9px 0 0;padding:8px;border:1px solid var(--line);border-radius:8px}.dependencies legend{font-size:9px;color:var(--muted);padding:0 4px}.dependencies label{display:flex;align-items:center;gap:4px;font-size:9px}.dependencies input{width:auto}
    .approval-panel{display:grid;gap:8px;margin-top:12px;padding:12px;border:1px solid var(--line-strong);border-radius:10px;background:var(--surface)}.approval-panel strong{font-size:12px}.approval-panel p{margin:0;font-size:10px;color:var(--muted);overflow-wrap:anywhere}.approval-panel label{display:grid;gap:5px;font-size:10px;font-weight:700}.approve-bundle{width:100%;margin-top:8px}
    @media(max-width:560px){.selectors{grid-template-columns:1fr}.selectors button{grid-column:auto}.setup-head{flex-direction:column}.review-footer{align-items:flex-start;flex-direction:column}.review-footer .muted{max-width:none}.storage-heading{align-items:stretch;flex-direction:column}.storage-heading button{width:100%;min-height:44px}.drive-row{grid-template-columns:36px minmax(0,1fr);align-items:start}.staging-label{grid-column:2;justify-self:start}}
    @media(prefers-color-scheme:dark){.review-only{border-color:#496a58;color:#bfe0cb;background:#2a4437}}
  `],
})
export class SetupListComponent {
  private readonly api = inject(ChatApi);
  @Input() language: UiLanguage = 'th';
  @Input() bundleId: string | null = null;
  @Input() environment: { name: string; purpose: string; development_type: string; framework_version: string } | null = null;
  private nextKey = 0;
  private bundleChildPlanIds: string[] = [];
  protected readonly activeBundleId = signal<string | null>(null);
  protected readonly approvalChallenge = signal<BundleApprovalChallenge | null>(null);
  protected readonly totpCode = signal('');
  protected readonly approvalError = signal('');
  protected readonly approvalNotice = signal('');
  protected readonly listError = signal('');
  protected readonly storageSnapshot = signal<StorageSnapshot | null>(null);
  protected readonly storageLoading = signal(false);
  protected readonly storageError = signal('');
  constructor() { this.loadStorageSnapshot(); }
  @Input({ required: true }) set proposals(value: SetupProposal[]) {
    if (this.locked()) return;
    const bounded = Array.isArray(value) ? value.slice(0, 20) : [];
    this.rows.set(bounded.map((proposal) => this.newRow(proposal)));
    this.revision.update((current) => current + 1);
    this.reviewedRevision.set(-1);
  }
  protected readonly rows = signal<SetupRow[]>([]);
  protected readonly revision = signal(0);
  protected readonly reviewedRevision = signal(-1);
  protected readonly busy = signal(false);
  protected readonly newName = signal('');
  protected isThai(): boolean { return this.language === 'th'; }
  protected activeRows(): SetupRow[] { return this.rows().filter((row) => row.status !== 'EXCLUDED'); }
  protected locked(): boolean { return !!this.approvalChallenge() || !!this.activeBundleId(); }
  protected dependencyOptions(key: number): SetupRow[] {
    return this.activeRows().filter((row) => row.key !== key && row.status === 'RESOLVED');
  }
  protected setTotpCode(value: string): void { this.totpCode.set(value.replace(/\D/g, '').slice(0, 8)); }
  protected setDependency(key: number, dependencyKey: number, checked: boolean): void {
    if (this.busy() || this.locked()) return;
    const row = this.rows().find((item) => item.key === key);
    const dependency = this.rows().find((item) => item.key === dependencyKey);
    if (!row || !dependency || dependency.status !== 'RESOLVED') return;
    const next = checked
      ? [...row.dependsOn.filter((id) => id !== dependencyKey), dependencyKey]
      : row.dependsOn.filter((id) => id !== dependencyKey);
    if (checked && this.dependsTransitivelyOn(dependencyKey, key, new Set())) {
      this.listError.set(this.isThai() ? 'Dependency นี้จะทำให้เกิดวงจร' : 'This dependency would create a cycle.');
      return;
    }
    this.patch(key, { dependsOn: next });
    this.invalidateReview();
    this.listError.set('');
  }
  private dependencyGraphHasCycle(rows: SetupRow[]): boolean {
    const byKey = new Map(rows.map((row) => [row.key, row]));
    const visiting = new Set<number>();
    const visited = new Set<number>();
    const visit = (key: number): boolean => {
      if (visiting.has(key)) return true;
      if (visited.has(key)) return false;
      visiting.add(key);
      const row = byKey.get(key);
      if (row?.dependsOn.some((dependency) => visit(dependency))) return true;
      visiting.delete(key);
      visited.add(key);
      return false;
    };
    return rows.some((row) => visit(row.key));
  }
  private dependsTransitivelyOn(from: number, target: number, visited: Set<number>): boolean {
    if (from === target) return true;
    if (visited.has(from)) return false;
    visited.add(from);
    const row = this.rows().find((item) => item.key === from);
    return !!row?.dependsOn.some((id) => this.dependsTransitivelyOn(id, target, visited));
  }
  protected reviewList(): void {
    const rows = this.activeRows();
    if (rows.length < 2 || rows.some((row) => row.status !== 'RESOLVED')) {
      this.listError.set(this.isThai() ? 'ต้องตรวจสอบเวอร์ชันของทุกรายการ และมีอย่างน้อย 2 รายการ' : 'Resolve every item and include at least two programs.');
      return;
    }
    if (rows.some((row) => row.dependsOn.some((id) => !rows.some((candidate) => candidate.key === id)))) {
      this.listError.set(this.isThai() ? 'Dependency อ้างถึงรายการที่ไม่ได้อยู่ในชุด' : 'A dependency points outside the bundle.');
      return;
    }
    if (this.dependencyGraphHasCycle(rows)) {
      this.listError.set(this.isThai() ? 'Dependency มีวงจร กรุณาแก้ไขก่อนอนุมัติ' : 'The dependency graph contains a cycle.');
      return;
    }
    this.listError.set('');
    this.reviewedRevision.set(this.revision());
  }
  protected statusLabel(status: SetupRow['status']): string {
    const labels = this.isThai()
      ? { PROPOSED: 'รอค้นหา', SEARCHING: 'กำลังค้นหา', NEEDS_SELECTION: 'รอเลือก Candidate', LOADING_VERSIONS: 'กำลังโหลดเวอร์ชัน', VERSION_REQUIRED: 'เลือกเวอร์ชัน', VERIFYING: 'กำลังตรวจสอบ', RESOLVED: 'ได้ข้อมูลจาก Backend', BLOCKED: 'ถูกระงับ', EXCLUDED: 'แยกออก' }
      : { PROPOSED: 'Proposed', SEARCHING: 'Searching', NEEDS_SELECTION: 'Selection required', LOADING_VERSIONS: 'Loading versions', VERSION_REQUIRED: 'Version required', VERIFYING: 'Resolving', RESOLVED: 'Backend metadata loaded', BLOCKED: 'Blocked', EXCLUDED: 'Excluded' };
    return labels[status];
  }
  private newRow(proposal: SetupProposal): SetupRow {
    return { key: ++this.nextKey, proposal, status: 'PROPOSED', secondaryCandidates: [], versions: [], selectedVersion: '', architecture: 'x64', scope: 'user', dependsOn: [] };
  }
  protected discover(key: number): void {
    const row = this.rows().find((item) => item.key === key);
    if (!row || this.busy() || this.locked() || row.status === 'SEARCHING') return;
    this.invalidateReview();
    this.patch(key, { status: 'SEARCHING', error: undefined, search: undefined, selectedCandidate: undefined, result: undefined });
    this.busy.set(true);
    this.api.searchSoftwareAcrossSources(row.proposal.name, false).subscribe({
      next: (value) => {
        this.busy.set(false);
        if (!this.validSearch(value)) { this.patch(key, { status: 'BLOCKED', error: this.isThai() ? 'ผลค้นหาจาก Backend ไม่ถูกต้อง' : 'Invalid backend search response.' }); return; }
        const winget = value.candidates.filter((candidate) => candidate.source === 'microsoft-winget-source2');
        const secondary = value.candidates.filter((candidate): candidate is SecondaryDiscoveryCandidate => candidate.source === 'scoop' || candidate.source === 'npm');
        this.patch(key, { status: winget.length ? 'NEEDS_SELECTION' : 'BLOCKED', search: value, secondaryCandidates: secondary, error: winget.length ? undefined : (this.isThai() ? 'ไม่พบ WinGet Candidate ที่ติดตั้งได้ แหล่งอื่นแสดงเป็นข้อมูลเท่านั้น' : 'No WinGet candidate. Other sources are informational only.') });
      },
      error: () => { this.busy.set(false); this.patch(key, { status: 'BLOCKED', error: this.isThai() ? 'ค้นหาไม่สำเร็จ กรุณาลองใหม่' : 'Discovery failed. Try again.' }); },
    });
  }
  private validSearch(value: unknown): value is SoftwareMultiSourceSearchResponse {
    if (!value || typeof value !== 'object') return false;
    const result = value as SoftwareMultiSourceSearchResponse;
    return result.primary_source === 'microsoft-winget-source2'
      && ['WINGET_CANDIDATES', 'SECONDARY_CANDIDATES', 'NO_CANDIDATES'].includes(result.status)
      && typeof result.fallback_attempted === 'boolean' && result.install_authorized === false
      && Array.isArray(result.candidates) && result.candidates.length <= 10
      && Array.isArray(result.source_results) && result.source_results.length <= 3
      && result.candidates.every((candidate) => candidate && (candidate.source === 'microsoft-winget-source2'
        ? typeof candidate.package_id === 'string' && candidate.package_id.length > 0 && candidate.package_id.length <= 256
          && typeof candidate.name === 'string' && candidate.name.length > 0 && candidate.name.length <= 256
          && (typeof candidate.moniker === 'string' || candidate.moniker === null)
          && typeof candidate.latest_version === 'string' && candidate.latest_version.length <= 128
        : (candidate.source === 'scoop' || candidate.source === 'npm')
          && typeof candidate.source_id === 'string' && candidate.source_id.length > 0 && candidate.source_id.length <= 256
          && typeof candidate.name === 'string' && candidate.name.length > 0 && candidate.name.length <= 256
          && typeof candidate.version === 'string' && candidate.version.length <= 128
          && candidate.status === 'CONDITIONAL'));
  }
  protected selectCandidate(key: number, candidate: Extract<SoftwareDiscoveryCandidate, { source: 'microsoft-winget-source2' }>): void {
    const row = this.rows().find((item) => item.key === key);
    const trustedCandidate = row?.search?.candidates.find((item) => item.source === 'microsoft-winget-source2' && item.package_id === candidate.package_id);
    if (!row || this.busy() || this.locked() || !trustedCandidate || trustedCandidate.source !== 'microsoft-winget-source2') return;
    this.invalidateReview();
    this.patch(key, { status: 'LOADING_VERSIONS', selectedCandidate: trustedCandidate, versions: [], selectedVersion: '', result: undefined, error: undefined });
    this.busy.set(true);
    this.api.discoverSoftware(trustedCandidate.package_id, null, row.architecture, row.scope).subscribe({
      next: (value) => {
        this.busy.set(false);
        if (!this.validDiscovery(value, candidate.package_id) || value.status !== 'VERSION_REQUIRED' || !value.available_versions.length) {
          this.patch(key, { status: 'BLOCKED', error: this.isThai() ? 'Backend ไม่สามารถยืนยันรายการเวอร์ชันได้' : 'Backend could not resolve available versions.' }); return;
        }
        this.patch(key, { status: 'VERSION_REQUIRED', versions: value.available_versions });
      },
      error: () => { this.busy.set(false); this.patch(key, { status: 'BLOCKED', error: this.isThai() ? 'โหลดเวอร์ชันไม่สำเร็จ' : 'Could not load versions.' }); },
    });
  }
  private validDiscovery(value: unknown, packageId: string): value is SoftwareDiscoveryResponse {
    if (!value || typeof value !== 'object') return false;
    const result = value as SoftwareDiscoveryResponse;
    return result.source === 'winget-community-repository' && result.package_id === packageId
      && Array.isArray(result.available_versions) && result.available_versions.every((version) => typeof version === 'string' && version.length <= 128)
      && Array.isArray(result.manifest_versions) && result.manifest_versions.every((version) => typeof version === 'string' && version.length <= 128)
      && Array.isArray(result.available_scopes) && result.available_scopes.every((scope) => scope === 'user' || scope === 'machine')
      && ['VERSION_REQUIRED', 'SCOPE_REQUIRED', 'CONDITIONAL', 'SOURCE_MISMATCH', 'SOURCE_CHECK_UNAVAILABLE'].includes(result.status)
      && (result.candidate === null || (typeof result.candidate === 'object' && result.candidate.package_id === packageId
        && typeof result.candidate.version === 'string' && typeof result.candidate.publisher === 'string'
        && typeof result.candidate.architecture === 'string' && typeof result.candidate.scope === 'string'
        && Array.isArray(result.candidate.limitations)));
  }
  protected setVersion(key: number, version: string): void { if (this.locked() || this.busy()) return; this.invalidateReview(); this.patch(key, { selectedVersion: version, result: undefined, status: 'VERSION_REQUIRED' }); }
  protected setArchitecture(key: number, value: string): void { if (!this.locked() && !this.busy() && ['x86', 'x64', 'arm64'].includes(value)) { this.invalidateReview(); this.patch(key, { architecture: value as SetupRow['architecture'], result: undefined, status: 'VERSION_REQUIRED' }); } }
  protected setScope(key: number, value: string): void { if (!this.locked() && !this.busy() && (value === 'user' || value === 'machine')) { this.invalidateReview(); this.patch(key, { scope: value, result: undefined, status: 'VERSION_REQUIRED' }); } }
  protected verifyVersion(key: number): void {
    const row = this.rows().find((item) => item.key === key);
    if (!row?.selectedCandidate || !row.selectedVersion || this.busy() || this.locked()) return;
    this.invalidateReview();
    this.patch(key, { status: 'VERIFYING', result: undefined, error: undefined });
    this.busy.set(true);
    this.api.discoverSoftware(row.selectedCandidate.package_id, row.selectedVersion, row.architecture, row.scope).subscribe({
      next: (value) => {
        this.busy.set(false);
        if (!this.validDiscovery(value, row.selectedCandidate!.package_id) || value.status !== 'CONDITIONAL'
          || !value.candidate || value.candidate.version !== row.selectedVersion
          || value.candidate.architecture !== row.architecture || value.candidate.scope !== row.scope) {
          this.patch(key, { status: 'BLOCKED', error: this.isThai() ? 'ข้อมูลที่ Backend ส่งกลับไม่ตรงกับรายการที่เลือก' : 'Backend metadata does not match the selected item.' }); return;
        }
        this.patch(key, { status: 'RESOLVED', result: value });
        this.invalidateReview();
      },
      error: () => { this.busy.set(false); this.patch(key, { status: 'BLOCKED', error: this.isThai() ? 'ตรวจสอบเวอร์ชันไม่สำเร็จ' : 'Version resolution failed.' }); },
    });
  }
  protected remove(key: number): void {
    if (this.locked() || this.busy()) return;
    this.patch(key, { status: 'EXCLUDED', search: undefined, selectedCandidate: undefined, result: undefined, error: undefined, dependsOn: [] });
    this.rows.update((rows) => rows.map((row) => ({ ...row, dependsOn: row.dependsOn.filter((id) => id !== key) })));
    this.invalidateReview();
  }
  protected restore(key: number): void { if (this.locked() || this.busy()) return; this.patch(key, { status: 'PROPOSED', dependsOn: [] }); this.invalidateReview(); }
  protected add(): void {
    if (this.locked() || this.busy()) return;
    const name = this.newName().trim();
    if (!name || name.length > 256 || this.rows().length >= 20) return;
    this.rows.update((rows) => [...rows, this.newRow({ name, version: 'latest', purpose: '', suggested_source: 'User supplied', suggested_method: 'Backend discovery required' })]);
    this.newName.set('');
    this.invalidateReview();
  }
  protected refreshStorage(): void {
    if (this.storageLoading() || this.busy()) return;
    this.loadStorageSnapshot();
  }
  private loadStorageSnapshot(onSuccess?: () => void, onError?: () => void): void {
    this.storageLoading.set(true);
    this.storageError.set('');
    this.api.getStorageSnapshot().subscribe({
      next: (snapshot) => {
        this.storageSnapshot.set(snapshot);
        this.storageLoading.set(false);
        onSuccess?.();
      },
      error: () => {
        this.storageSnapshot.set(null);
        this.storageLoading.set(false);
        this.storageError.set(this.isThai() ? 'อ่านพื้นที่ไดรฟ์ไม่สำเร็จ กรุณารีเฟรชก่อนอนุมัติ' : 'Could not read drive capacity. Refresh before approval.');
        onError?.();
      },
    });
  }
  protected hasStagingVolume(snapshot: StorageSnapshot): boolean {
    return snapshot.drives.some((drive) => drive.is_staging_volume);
  }
  protected formatStorageBytes(value: number): string {
    if (!Number.isFinite(value) || value < 0) return '—';
    const gib = value / (1024 ** 3);
    return `${gib.toFixed(1)} GB`;
  }
  protected createBundleApproval(): void {
    if (this.busy() || this.locked() || this.reviewedRevision() !== this.revision()) return;
    const rows = this.activeRows();
    if (rows.length < 2 || rows.some((row) => row.status !== 'RESOLVED' || !row.result?.candidate)) {
      this.listError.set(this.isThai() ? 'รายการเปลี่ยนไป กรุณาตรวจทานใหม่' : 'The list changed. Review it again.');
      this.reviewedRevision.set(-1);
      return;
    }
    this.busy.set(true);
    this.listError.set('');
    this.approvalError.set('');
    this.approvalNotice.set('');
    this.loadStorageSnapshot(
      () => {
        const snapshot = this.storageSnapshot();
        if (!snapshot?.available || !snapshot.drives.some((drive) => drive.is_staging_volume)) {
          this.busy.set(false);
          this.approvalError.set(this.isThai()
            ? 'ไม่สามารถยืนยันพื้นที่ของไดรฟ์เก็บไฟล์ติดตั้งได้ จึงยังไม่สร้าง Bundle'
            : 'The installer staging drive could not be verified. No bundle was created.');
          return;
        }
        this.createChildProposals(rows, 0, []);
      },
      () => {
        this.busy.set(false);
        this.approvalError.set(this.isThai()
          ? 'ยังไม่สร้าง Bundle เพราะอ่านพื้นที่ไดรฟ์ไม่ได้ กรุณารีเฟรชแล้วลองอีกครั้ง'
          : 'Bundle approval was not created because drive capacity could not be checked. Refresh and try again.');
      },
    );
  }
  private createChildProposals(rows: SetupRow[], index: number, created: CreatedBundleChild[]): void {
    if (index >= rows.length) {
      // Keep only children whose complete dependency chain has a valid proposal.
      // A proposal failure is isolated to that item and its descendants.
      const eligibleKeys = new Set(created.map(({ row }) => row.key));
      let changed = true;
      while (changed) {
        changed = false;
        for (const item of created) {
          if (eligibleKeys.has(item.row.key)
            && item.row.dependsOn.some((dependency) => !eligibleKeys.has(dependency))) {
            eligibleKeys.delete(item.row.key);
            changed = true;
          }
        }
      }
      const eligible = created.filter(({ row }) => eligibleKeys.has(row.key));
      const blocked = created.filter(({ row }) => !eligibleKeys.has(row.key));
      for (const item of blocked) {
        this.patch(item.row.key, {
          status: 'BLOCKED',
          error: this.isThai()
            ? 'ไม่ได้สร้าง Proposal ของรายการที่ต้องพึ่งพา จึงแยกรายการนี้ออกจาก Bundle'
            : 'A required dependency has no valid proposal; this item was excluded from the bundle.',
        });
      }
      this.revokeCreated(blocked);

      if (!eligible.length) {
        this.busy.set(false);
        this.reviewedRevision.set(-1);
        this.approvalNotice.set('');
        this.approvalError.set(this.isThai()
          ? 'ไม่มีรายการที่พร้อมอนุมัติ จึงไม่มีการเริ่มติดตั้ง กรุณาแก้ไขรายการที่ไม่ผ่านแล้วตรวจทานใหม่'
          : 'No items are eligible for approval. Nothing was installed; fix the blocked items and review again.');
        return;
      }

      const ids = new Map(eligible.map(({ row, proposal }) => [row.key, proposal.plan_id]));
      const items = eligible.map(({ row, proposal }) => ({
        plan_id: proposal.plan_id,
        depends_on: row.dependsOn.map((key) => ids.get(key)).filter((id): id is string => !!id),
      }));
      this.api.createSoftwareBundleApproval(items).subscribe({
        next: (challenge) => {
          const order = challenge.topological_order;
          const orderValid = Array.isArray(order) && order.length === eligible.length
            && new Set(order).size === eligible.length
            && order.every((itemId) => /^[0-9a-f]{32}$/.test(itemId));
          if (challenge.item_count !== eligible.length || challenge.state !== 'AWAITING_APPROVAL'
            || !/^[0-9a-f]{32}$/.test(challenge.bundle_id) || !/^[0-9a-f]{32}$/.test(challenge.challenge_id)
            || !/^[0-9a-f]{64}$/.test(challenge.bundle_digest) || !orderValid) {
            this.revokeCreated(eligible);
            this.busy.set(false);
            this.approvalError.set(this.isThai() ? 'Backend ส่งข้อมูลอนุมัติชุดไม่ถูกต้อง' : 'Backend returned an invalid bundle challenge.');
            return;
          }
          this.approvalChallenge.set(challenge);
          this.bundleChildPlanIds = eligible.map(({ proposal }) => proposal.plan_id);
          const skipped = rows.length - eligible.length;
          this.approvalNotice.set(skipped > 0
            ? (this.isThai()
              ? `มี ${eligible.length} รายการที่พร้อมอนุมัติ และแยก ${skipped} รายการที่ไม่ผ่านหรือพึ่งพารายการที่ไม่ผ่านออกแล้ว`
              : `${eligible.length} item(s) are ready for approval; ${skipped} failed or dependent item(s) were excluded.`)
            : '');
          this.approvalError.set('');
          this.totpCode.set('');
          this.busy.set(false);
        },
        error: () => {
          this.revokeCreated(eligible);
          this.busy.set(false);
          this.approvalError.set(this.isThai() ? 'สร้างคำขออนุมัติชุดไม่สำเร็จ ไม่มีการติดตั้งเริ่มขึ้น' : 'Bundle approval could not be created. No installation was started.');
        },
      });
      return;
    }

    const row = rows[index];
    const candidate = row.result?.candidate;
    if (!candidate) {
      this.patch(row.key, {
        status: 'BLOCKED',
        error: this.isThai() ? 'ข้อมูล Candidate ไม่ครบ จึงแยกรายการนี้ออกจาก Bundle' : 'Resolved package evidence is incomplete; this item was excluded.',
      });
      this.createChildProposals(rows, index + 1, created);
      return;
    }
    this.api.createSoftwareInstallProposal(
      candidate.package_id, candidate.version, candidate.architecture, candidate.scope,
    ).subscribe({
      next: (proposal) => {
        if (proposal.package_id !== candidate.package_id || proposal.package_name !== candidate.package_name
          || proposal.publisher !== candidate.publisher || proposal.version !== candidate.version
          || proposal.architecture !== candidate.architecture || proposal.scope !== candidate.scope
          || !/^[0-9a-f]{32}$/.test(proposal.plan_id) || !/^[0-9a-f]{32}$/.test(proposal.evidence_id)) {
          if (/^[0-9a-f]{32}$/.test(proposal.plan_id)) {
            this.api.revokeSoftwareInstallProposal(proposal.plan_id).subscribe({ error: () => undefined });
          }
          this.patch(row.key, {
            status: 'BLOCKED',
            error: this.isThai() ? 'Proposal ไม่ตรงกับ Candidate ที่เลือก จึงแยกรายการนี้ออกจาก Bundle' : 'The proposal does not match the selected candidate; this item was excluded.',
          });
          this.createChildProposals(rows, index + 1, created);
          return;
        }
        this.createChildProposals(rows, index + 1, [...created, { row, proposal }]);
      },
      error: () => {
        this.patch(row.key, {
          status: 'BLOCKED',
          error: this.isThai() ? 'สร้าง Proposal ไม่สำเร็จ จึงแยกรายการนี้ออกจาก Bundle' : 'Proposal creation failed; this item was excluded from the bundle.',
        });
        this.createChildProposals(rows, index + 1, created);
      },
    });
  }
  private revokeCreated(created: CreatedBundleChild[]): void {
    for (const item of created) {
      this.api.revokeSoftwareInstallProposal(item.proposal.plan_id).subscribe({ error: () => undefined });
    }
  }
  protected confirmBundleApproval(): void {
    const challenge = this.approvalChallenge();
    const code = this.totpCode();
    if (!challenge || this.busy() || !/^[0-9]{6,8}$/.test(code)) return;
    this.busy.set(true);
    this.approvalError.set('');
    this.totpCode.set('');
    this.api.confirmSoftwareBundleApproval(challenge.bundle_id, challenge.challenge_id, code).subscribe({
      next: (result) => {
        if (result.bundle_id !== challenge.bundle_id || result.bundle_digest !== challenge.bundle_digest
          || result.state !== 'APPROVED' || result.item_count !== challenge.item_count) {
          this.busy.set(false);
          this.approvalError.set(this.isThai() ? 'ผลยืนยันไม่ตรงกับ Bundle ที่อนุมัติ' : 'Approval result does not match this bundle.');
          return;
        }
        this.activeBundleId.set(result.bundle_id);
        this.approvalChallenge.set(null);
        this.totpCode.set('');
        this.busy.set(false);
      },
      error: () => {
        this.busy.set(false);
        this.api.getSoftwareBundleStatus(challenge.bundle_id).subscribe({
          next: (status) => {
            const matchesChallenge = status.bundle_id === challenge.bundle_id
              && status.bundle_digest === challenge.bundle_digest
              && Array.isArray(status.items) && status.items.length === challenge.item_count;
            if (matchesChallenge && status.state === 'EXPIRED') {
              for (const planId of this.bundleChildPlanIds) {
                this.api.revokeSoftwareInstallProposal(planId).subscribe({ error: () => undefined });
              }
              this.bundleChildPlanIds = [];
              this.approvalChallenge.set(null);
              this.totpCode.set('');
              this.revision.update((value) => value + 1);
              this.reviewedRevision.set(-1);
              this.approvalError.set(this.isThai()
                ? 'คำขออนุมัติหมดอายุแล้ว รายการถูกปลดล็อก กรุณาตรวจทานใหม่ก่อนสร้าง Bundle อีกครั้ง'
                : 'The approval challenge expired. The list is unlocked; review it again before creating a replacement bundle.');
              return;
            }
            this.approvalError.set(this.isThai()
              ? 'ยืนยัน TOTP ไม่สำเร็จ ตรวจสอบรหัสและสถานะชุดก่อนดำเนินการต่อ'
              : 'TOTP confirmation failed. Check the code and bundle status before continuing.');
          },
          error: () => this.approvalError.set(this.isThai()
            ? 'ยืนยัน TOTP ไม่สำเร็จ และตรวจสอบสถานะชุดไม่ได้ รายการยังถูกล็อกเพื่อป้องกันการทำซ้ำ'
            : 'TOTP confirmation failed and bundle status could not be verified. The list remains locked to prevent duplicate execution.'),
        });
      },
    });
  }
  private patch(key: number, changes: Partial<SetupRow>): void { this.rows.update((rows) => rows.map((row) => row.key === key ? { ...row, ...changes } : row)); }
  private invalidateReview(): void {
    if (this.locked()) return;
    this.revision.update((value) => value + 1);
    this.reviewedRevision.set(-1);
    this.listError.set('');
  }
}
