import { Component, Input, inject, signal } from '@angular/core';
import { BundleMonitorComponent } from './bundle-monitor/bundle-monitor';
import {
  ChatApi,
  SecondaryDiscoveryCandidate,
  SoftwareDiscoveryCandidate,
  SoftwareDiscoveryResponse,
  SoftwareMultiSourceSearchResponse,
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
        <span class="review-only">REVIEW ONLY</span>
      </header>

      @if (bundleId) {
        <app-bundle-monitor [bundleId]="bundleId" [language]="language" />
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

            @if (row.status === 'EXCLUDED') {
              <p class="muted">{{ isThai() ? 'รายการนี้ถูกแยกออกจากชุดเตรียมเครื่อง' : 'This item is excluded from the setup list.' }}</p>
              <button type="button" class="secondary" (click)="restore(row.key)">{{ isThai() ? 'นำกลับเข้ารายการ' : 'Restore item' }}</button>
            } @else {
            @if (row.status === 'PROPOSED' || row.status === 'BLOCKED') {
              <button type="button" class="secondary" [disabled]="busy()" (click)="discover(row.key)">{{ isThai() ? 'ค้นหาแหล่งโปรแกรม' : 'Discover package' }}</button>
            }
            @if (row.error) { <p class="error" role="alert">{{ row.error }}</p> }

            @if (row.search; as search) {
              @if (search.candidates.length > 0) {
                <div class="candidate-list">
                  <strong>{{ isThai() ? 'เลือก Candidate จาก Backend' : 'Select a backend candidate' }}</strong>
                  @for (candidate of search.candidates; track $index) {
                    @if (candidate.source === 'microsoft-winget-source2') {
                      <button type="button" class="candidate" [disabled]="busy()" (click)="selectCandidate(row.key, candidate)">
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
                  <select [value]="row.selectedVersion" (change)="setVersion(row.key, $any($event.target).value)">
                    <option value="">{{ isThai() ? 'เลือกเวอร์ชัน' : 'Select a version' }}</option>
                    @for (version of row.versions; track version) { <option [value]="version">{{ version }}</option> }
                  </select>
                </label>
                <label>{{ isThai() ? 'สถาปัตยกรรม' : 'Architecture' }}
                  <select [value]="row.architecture" (change)="setArchitecture(row.key, $any($event.target).value)">
                    <option value="x64">x64</option><option value="x86">x86</option><option value="arm64">ARM64</option>
                  </select>
                </label>
                <label>{{ isThai() ? 'ขอบเขต' : 'Scope' }}
                  <select [value]="row.scope" (change)="setScope(row.key, $any($event.target).value)">
                    <option value="user">{{ isThai() ? 'ผู้ใช้ปัจจุบัน' : 'Current user' }}</option>
                    <option value="machine">{{ isThai() ? 'ทั้งเครื่อง' : 'Machine-wide' }}</option>
                  </select>
                </label>
                <button type="button" [disabled]="busy() || !row.selectedVersion" (click)="verifyVersion(row.key)">{{ isThai() ? 'ตรวจสอบเวอร์ชันนี้' : 'Resolve this version' }}</button>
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
            <button type="button" class="remove" (click)="remove(row.key)">{{ isThai() ? 'แยกรายการนี้ออก' : 'Exclude from setup' }}</button>
            }
          </article>
        }
      </div>

      <div class="add-row">
        <label for="setup-add">{{ isThai() ? 'เพิ่มรายการเอง' : 'Add a package suggestion' }}</label>
        <div><input id="setup-add" maxlength="256" [value]="newName()" (input)="newName.set($any($event.target).value)" [placeholder]="isThai() ? 'ชื่อโปรแกรม' : 'Package name'" />
          <button type="button" class="secondary" [disabled]="rows().length >= 20 || !newName().trim()" (click)="add()">{{ isThai() ? 'เพิ่ม' : 'Add' }}</button></div>
      </div>
      <footer class="review-footer">
        <span class="muted">{{ isThai() ? 'การแก้ไขรายการจะยกเลิกสถานะการตรวจทานเดิม' : 'Any list edit invalidates the previous review.' }}</span>
        <button type="button" (click)="reviewedRevision.set(revision())" [disabled]="rows().length === 0 || busy()">{{ isThai() ? 'ตรวจทานรายการนี้' : 'Review this list' }}</button>
      </footer>
      @if (reviewedRevision() === revision()) {
        <p class="review-note" role="status">{{ isThai() ? 'ตรวจทานรายการแล้ว — ไม่มีการอนุมัติหรือเริ่มติดตั้ง' : 'List reviewed — no approval or installation has been initiated.' }}</p>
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
    .review-footer{align-items:center;margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}.review-footer .muted{max-width:65%}.review-note{font-size:11px;color:#28634b}
    @media(max-width:560px){.selectors{grid-template-columns:1fr}.selectors button{grid-column:auto}.setup-head{flex-direction:column}.review-footer{align-items:flex-start;flex-direction:column}.review-footer .muted{max-width:none}}
    @media(prefers-color-scheme:dark){.review-only{border-color:#496a58;color:#bfe0cb;background:#2a4437}}
  `],
})
export class SetupListComponent {
  private readonly api = inject(ChatApi);
  @Input() language: UiLanguage = 'th';
  @Input() bundleId: string | null = null;
  @Input() environment: { name: string; purpose: string; development_type: string; framework_version: string } | null = null;
  private nextKey = 0;
  @Input({ required: true }) set proposals(value: SetupProposal[]) {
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
  protected statusLabel(status: SetupRow['status']): string {
    const labels = this.isThai()
      ? { PROPOSED: 'รอค้นหา', SEARCHING: 'กำลังค้นหา', NEEDS_SELECTION: 'รอเลือก Candidate', LOADING_VERSIONS: 'กำลังโหลดเวอร์ชัน', VERSION_REQUIRED: 'เลือกเวอร์ชัน', VERIFYING: 'กำลังตรวจสอบ', RESOLVED: 'ได้ข้อมูลจาก Backend', BLOCKED: 'ถูกระงับ', EXCLUDED: 'แยกออก' }
      : { PROPOSED: 'Proposed', SEARCHING: 'Searching', NEEDS_SELECTION: 'Selection required', LOADING_VERSIONS: 'Loading versions', VERSION_REQUIRED: 'Version required', VERIFYING: 'Resolving', RESOLVED: 'Backend metadata loaded', BLOCKED: 'Blocked', EXCLUDED: 'Excluded' };
    return labels[status];
  }
  private newRow(proposal: SetupProposal): SetupRow {
    return { key: ++this.nextKey, proposal, status: 'PROPOSED', secondaryCandidates: [], versions: [], selectedVersion: '', architecture: 'x64', scope: 'user' };
  }
  protected discover(key: number): void {
    const row = this.rows().find((item) => item.key === key);
    if (!row || this.busy() || row.status === 'SEARCHING') return;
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
    if (!row || this.busy() || !trustedCandidate || trustedCandidate.source !== 'microsoft-winget-source2') return;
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
  protected setVersion(key: number, version: string): void { this.invalidateReview(); this.patch(key, { selectedVersion: version, result: undefined, status: 'VERSION_REQUIRED' }); }
  protected setArchitecture(key: number, value: string): void { if (['x86', 'x64', 'arm64'].includes(value)) { this.invalidateReview(); this.patch(key, { architecture: value as SetupRow['architecture'], result: undefined, status: 'VERSION_REQUIRED' }); } }
  protected setScope(key: number, value: string): void { if (value === 'user' || value === 'machine') { this.invalidateReview(); this.patch(key, { scope: value, result: undefined, status: 'VERSION_REQUIRED' }); } }
  protected verifyVersion(key: number): void {
    const row = this.rows().find((item) => item.key === key);
    if (!row?.selectedCandidate || !row.selectedVersion || this.busy()) return;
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
  protected remove(key: number): void { this.patch(key, { status: 'EXCLUDED', search: undefined, selectedCandidate: undefined, result: undefined, error: undefined }); this.invalidateReview(); }
  protected restore(key: number): void { this.patch(key, { status: 'PROPOSED' }); this.invalidateReview(); }
  protected add(): void {
    const name = this.newName().trim();
    if (!name || name.length > 256 || this.rows().length >= 20) return;
    this.rows.update((rows) => [...rows, this.newRow({ name, version: 'latest', purpose: '', suggested_source: 'User supplied', suggested_method: 'Backend discovery required' })]);
    this.newName.set('');
    this.invalidateReview();
  }
  private patch(key: number, changes: Partial<SetupRow>): void { this.rows.update((rows) => rows.map((row) => row.key === key ? { ...row, ...changes } : row)); }
  private invalidateReview(): void { this.revision.update((value) => value + 1); this.reviewedRevision.set(-1); }
}
