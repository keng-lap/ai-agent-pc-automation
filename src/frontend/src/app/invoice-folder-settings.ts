import { HttpClient } from '@angular/common/http';
import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { UiLanguage } from './chat/chat-api';

type FolderSettings = {
  configured: boolean;
  folder_name: string | null;
  recursive: boolean;
};
type InvoiceDateFormatSettings = { date_order: 'auto' | 'dmy' | 'mdy' | 'ymd'; calendar: 'auto' | 'be' | 'ce' };
type FolderSelection = {
  selection_id: string;
  folder_name: string;
};
type CompanyIdentity = {
  company_name: string;
  tax_id: string;
  branch_code: string;
  branch_name: string;
};
type CompanyCandidate = CompanyIdentity & {
  key: string;
  document_count: number;
  buyer_count: number;
  seller_count: number;
  preview_attempt_id: string | null;
};
type ScanEntry = {
  filename: string;
  state: string;
  content_sha256: string | null;
  document_kind: string | null;
  extraction_path: string | null;
  issues: string[];
  fields: Array<{
    field_name: string;
    raw_value: string;
    normalized_value: string | null;
    confidence: number;
    page_number: number;
    source_text: string;
    region: number[][] | null;
  }>;
  error_code: string | null;
  source_file_id: string | null;
  reader_version: string | null;
  schema_version: string | null;
  normalizer_version: string | null;
  processed_at: string | null;
  attempt_id: string | null;
  review_status: string | null;
};
type ReviewEvent = {
  event_id: string;
  action: string;
  field_name: string | null;
  corrected_value: string | null;
  reason_code: string;
  reviewer_id: string;
  created_at: string;
};
type ReviewSnapshot = {
  source_file_id: string;
  attempt_id: string;
  filename: string;
  content_sha256: string;
  created_at: string;
  payload: {
    document_kind: string | null;
    extraction_path: string | null;
    issues: string[];
    fields: ScanEntry['fields'];
    reader_version: string | null;
    schema_version: string | null;
    normalizer_version: string | null;
    processed_at: string | null;
    triage_status?: string;
    triage_reason_codes?: string[];
    sampling_algorithm_version?: string;
    sample_rate_percent?: number;
  };
  status: string;
  events: ReviewEvent[];
};
type CleanupScope = { import_id?: string; period_id?: string; company_id?: string; created_at?: string; documents: number };
type CleanupScopes = { imports: CleanupScope[]; periods: CleanupScope[]; companies: CleanupScope[]; unassigned: CleanupScope[] };
type CleanupPreview = { scope_type: string; scope_id: string; documents: number; review: { snapshots: number; review_events: number }; permanent: boolean; original_files_retained: boolean };
type ScanJobStart = { job_id: string };
type ScanJobStatus = {
  job_id: string; status: 'running' | 'completed' | 'failed'; phase: string;
  processed: number; total: number | null; percent: number | null;
  entries: ScanEntry[]; files_seen: number; limit_reached: boolean;
  counts: Record<string, number>; error_code: string | null;
};
@Component({
  selector: 'app-invoice-folder-settings',
  standalone: true,
  templateUrl: './invoice-folder-settings.html',
  styleUrl: './invoice-folder-settings.css',
})
export class InvoiceFolderSettingsComponent implements OnInit {
  private readonly http = inject(HttpClient);
  @Input() language: UiLanguage = 'th';

  protected readonly folderName = signal<string | null>(null);
  protected readonly configured = signal(false);
  protected readonly recursive = signal(false);
  protected readonly dateOrder = signal<InvoiceDateFormatSettings['date_order']>('auto');
  protected readonly dateCalendar = signal<InvoiceDateFormatSettings['calendar']>('auto');
  protected readonly dateSettingsSaving = signal(false);
  protected readonly pendingSelectionId = signal<string | null>(null);
  protected readonly saving = signal(false);
  protected readonly scanning = signal(false);
  protected readonly message = signal('');
  protected readonly messageKind = signal<'info' | 'error' | 'success'>('info');
  protected readonly results = signal<ScanEntry[]>([]);
  protected readonly companyIdentity = signal<CompanyIdentity | null>(null);
  protected readonly selectedCompanyKey = signal('');
  protected readonly companyNameDrafts = signal<Record<string, string>>({});
  protected readonly savingCompanyIdentity = signal(false);
  protected readonly reviews = signal<ReviewSnapshot[]>([]);
  protected readonly batchCounts = signal<Record<string, number>>({});
  protected readonly correctionDrafts = signal<Record<string, string>>({});
  protected readonly limitReached = signal(false);
  protected readonly showAllReviews = signal(false);
  protected readonly scanProgress = signal<ScanJobStatus | null>(null);
  protected readonly activeTab = signal<'source' | 'identity' | 'summary' | 'review' | 'reports'>('source');
  protected readonly resultPage = signal(0);
  protected readonly reviewPage = signal(0);
  protected readonly pageSize = 20;
  protected readonly searchTerm = signal('');
  protected readonly cleanupScopes = signal<CleanupScopes>({ imports: [], periods: [], companies: [], unassigned: [] });
  protected readonly cleanupScopeType = signal<'import' | 'period' | 'company' | 'unassigned'>('import');
  protected readonly cleanupScopeId = signal('');
  protected readonly cleanupPreview = signal<CleanupPreview | null>(null);
  protected readonly cleanupBusy = signal(false);

  ngOnInit(): void {
    void this.loadSettings();
    void this.loadReviews();
    void this.loadCompanyIdentity();
    void this.loadCleanupScopes();
    if (typeof window !== 'undefined') {
      const jobId = window.localStorage.getItem('tax-invoice-active-scan-job');
      if (jobId) void this.resumeScanJob(jobId);
    }
  }

  protected isThai(): boolean {
    return this.language === 'th';
  }

  protected visibleReviews(): ReviewSnapshot[] {
    if (this.showAllReviews()) return this.reviews();
    return this.reviews().filter((review) =>
      ['NEEDS_REVIEW', 'PENDING_REVIEW', 'SAMPLE_PENDING', 'DEFERRED'].includes(review.status),
    );
  }

  protected toggleReviewHistory(): void {
    this.showAllReviews.update((value) => !value);
    this.reviewPage.set(0);
  }

  protected setTab(tab: 'source' | 'identity' | 'summary' | 'review' | 'reports'): void { this.activeTab.set(tab); }

  protected companyCandidates(): CompanyCandidate[] {
    const candidates = new Map<string, CompanyCandidate & { files: Set<string> }>();
    const normalizeTaxId = (value: string | null | undefined): string | null => {
      if (!value) return null;
      const thaiDigits = '๐๑๒๓๔๕๖๗๘๙';
      const ascii = value.replace(/[๐-๙]/g, digit => String(thaiDigits.indexOf(digit)));
      const digits = ascii.replace(/\D/g, '');
      return digits.length === 13 ? digits : null;
    };
    const branch = (value: string | null | undefined): { code: string; name: string } => {
      const text = (value ?? '').trim();
      if (/สำนักงานใหญ่|head\s*office/i.test(text)) return { code: '00000', name: 'สำนักงานใหญ่' };
      const thaiDigits = '๐๑๒๓๔๕๖๗๘๙';
      const ascii = text.replace(/[๐-๙]/g, digit => String(thaiDigits.indexOf(digit)));
      const match = ascii.match(/(?:สาขา|branch)\s*0*(\d{1,5})/i);
      if (match) {
        const code = match[1].padStart(5, '0');
        return { code, name: 'สาขา ' + code };
      }
      return { code: '', name: 'ไม่ระบุสาขา' };
    };
    for (const entry of this.results()) {
      const values = new Map(entry.fields.map(field => [
        field.field_name,
        (field.normalized_value ?? '').trim() || (field.raw_value ?? '').trim(),
      ]));
      for (const side of [
        { name: values.get('issuer_name'), tax: values.get('issuer_tax_id'), branch: values.get('issuer_branch'), role: 'seller' as const },
        { name: values.get('recipient_name'), tax: values.get('recipient_tax_id'), branch: values.get('recipient_branch'), role: 'buyer' as const },
      ]) {
        const companyName = (side.name ?? '').replace(/\s+/g, ' ').trim();
        const taxId = normalizeTaxId(side.tax);
        if (!companyName && !taxId) continue;
        const branchValue = branch(side.branch);
        const key = (taxId ?? companyName.toLocaleLowerCase()) + ':' + branchValue.code;
        let candidate = candidates.get(key);
        if (!candidate) {
          candidate = {
            key, company_name: companyName || 'ไม่พบชื่อบริษัท',
            tax_id: taxId ?? '', branch_code: branchValue.code,
            branch_name: branchValue.name, document_count: 0,
            buyer_count: 0, seller_count: 0, preview_attempt_id: entry.attempt_id, files: new Set<string>(),
          };
          candidates.set(key, candidate);
        }
        if (companyName && candidate.company_name === 'ไม่พบชื่อบริษัท') candidate.company_name = companyName;
        candidate.files.add(entry.filename);
        if (!candidate.preview_attempt_id && entry.attempt_id) candidate.preview_attempt_id = entry.attempt_id;
        if (side.role === 'buyer') candidate.buyer_count += 1;
        else candidate.seller_count += 1;
      }
    }
    return [...candidates.values()]
      .map(({ files, ...candidate }) => ({ ...candidate, document_count: files.size }))
      .sort((a, b) => b.document_count - a.document_count || a.company_name.localeCompare(b.company_name));
  }

  protected companyExtractionSummary(): { nameDocuments: number; taxIdDocuments: number; total: number } {
    const entries = this.results();
    return {
      total: entries.length,
      nameDocuments: entries.filter(entry => entry.fields.some(field =>
        ['issuer_name', 'recipient_name'].includes(field.field_name)
        && Boolean((field.normalized_value ?? '').trim() || (field.raw_value ?? '').trim()),
      )).length,
      taxIdDocuments: entries.filter(entry => entry.fields.some(field =>
        ['issuer_tax_id', 'recipient_tax_id'].includes(field.field_name)
        && Boolean((field.normalized_value ?? '').trim() || (field.raw_value ?? '').trim()),
      )).length,
    };
  }

  protected companyPreviewEntries(): ScanEntry[] {
    return this.results().filter(entry => Boolean(entry.attempt_id)).slice(0, 5);
  }

  protected openSourcePreview(attemptId: string | null): void {
    if (!attemptId || typeof window === 'undefined') return;
    window.open(
      `/api/tax/invoices/reviews/${encodeURIComponent(attemptId)}/preview`,
      '_blank',
      'noopener,noreferrer',
    );
  }

  protected isValidThaiTaxId(value: string): boolean {
    if (!/^\d{13}$/.test(value)) return false;
    const checksum = value.slice(0, 12).split('').reduce(
      (sum, digit, index) => sum + Number(digit) * (13 - index),
      0,
    );
    return (11 - (checksum % 11)) % 10 === Number(value[12]);
  }

  protected canConfirmCompanyIdentity(): boolean {
    return !this.savingCompanyIdentity()
      && this.companyCandidates().some(item => item.key === this.selectedCompanyKey() && this.isValidThaiTaxId(item.tax_id) && this.companyNameForCandidate(item).trim().length > 0);
  }

  protected selectCompanyCandidate(key: string): void { this.selectedCompanyKey.set(key); }

  protected companyNameForCandidate(candidate: CompanyCandidate): string {
    return this.companyNameDrafts()[candidate.key] ?? (
      candidate.company_name === 'ไม่พบชื่อบริษัท' ? '' : candidate.company_name
    );
  }

  protected setCompanyNameDraft(key: string, value: string): void {
    this.companyNameDrafts.update(current => ({ ...current, [key]: value }));
  }

  protected async loadCompanyIdentity(): Promise<void> {
    try {
      const identity = await firstValueFrom(this.http.get<CompanyIdentity | null>('/api/tax/invoices/company-identity'));
      this.companyIdentity.set(identity);
      if (identity) await this.loadDateFormatSettings();
    } catch {
      this.setMessage('error', this.isThai()
        ? 'โหลดข้อมูลกิจการที่ยืนยันไว้ไม่สำเร็จ'
        : 'Could not load the saved company identity.');
    }
  }

  protected async confirmCompanyIdentity(): Promise<void> {
    const candidate = this.companyCandidates().find(item => item.key === this.selectedCompanyKey());
    if (!candidate || !candidate.tax_id) {
      this.setMessage('error', this.isThai()
        ? 'ยังยืนยันไม่ได้ เพราะเอกสารไม่มีเลขประจำตัวผู้เสียภาษี 13 หลักที่อ่านได้'
        : 'Cannot confirm: a readable 13-digit taxpayer ID is required.');
      return;
    }
    this.savingCompanyIdentity.set(true);
    try {
      const saved = await firstValueFrom(this.http.put<CompanyIdentity>(
        '/api/tax/invoices/company-identity',
        {
          company_name: this.companyNameForCandidate(candidate).trim(),
          tax_id: candidate.tax_id,
          branch_code: candidate.branch_code,
          branch_name: candidate.branch_name,
        },
      ));
      this.companyIdentity.set(saved);
      await this.loadDateFormatSettings();
      this.activeTab.set('summary');
      this.setMessage('success', this.isThai()
        ? 'ยืนยันบริษัทและสาขาแล้ว ระบบจะใช้เลขผู้เสียภาษีนี้จำแนกเอกสาร'
        : 'Company and branch confirmed. The taxpayer ID will be used to classify invoices.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'บันทึกบริษัทและสาขาไม่สำเร็จ กรุณาลองอีกครั้ง'
        : 'Could not save the company identity. Try again.');
    } finally {
      this.savingCompanyIdentity.set(false);
    }
  }

  protected classifyEntry(entry: ScanEntry): 'purchase' | 'sales' | 'unrelated' | 'needs_review' {
    const identity = this.companyIdentity();
    if (!identity) return 'needs_review';
    const taxId = (value: string | null | undefined): string => {
      const thaiDigits = '๐๑๒๓๔๕๖๗๘๙';
      return (value ?? '').replace(/[๐-๙]/g, digit => String(thaiDigits.indexOf(digit))).replace(/\D/g, '');
    };
    const fields = new Map(entry.fields.map(field => [
      field.field_name,
      (field.normalized_value ?? '').trim() || (field.raw_value ?? '').trim(),
    ]));
    const seller = taxId(fields.get('issuer_tax_id'));
    const buyer = taxId(fields.get('recipient_tax_id'));
    if (!seller && !buyer) return 'needs_review';
    const sellerMatch = seller === identity.tax_id;
    const buyerMatch = buyer === identity.tax_id;
    if (sellerMatch && buyerMatch) return 'needs_review';
    if (buyerMatch) return 'purchase';
    if (sellerMatch) return 'sales';
    if (!seller || !buyer) return 'needs_review';
    return 'unrelated';
  }

  protected validationGuidance(issue: string): string | null {
    const guidance: Record<string, { th: string; en: string }> = {
      invalid_issuer_tax_id: {
        th: 'ตัวอย่างที่ถูกต้อง: 0105551234567 (เลขประจำตัวผู้เสียภาษี 13 หลัก) · ตรวจจากเอกสารต้นฉบับและเลขตรวจสอบ ห้ามเดาตัวเลข',
        en: 'Valid example: 0105551234567 (13-digit Thai taxpayer ID). Verify against the source and check digit; never guess digits.',
      },
      invalid_issuer_branch: {
        th: 'ตัวอย่างที่ถูกต้อง: 00000 = สำนักงานใหญ่ หรือ 00001 = สาขา 00001 (รหัสสาขา 5 หลัก) · ตรวจจากเอกสารต้นฉบับ',
        en: 'Valid examples: 00000 = head office; 00001 = branch 00001 (five-digit branch code). Verify against the source.',
      },
      invalid_issue_date: {
        th: 'ตัวอย่างที่ถูกต้อง: 2026-12-24 (ค.ศ. YYYY-MM-DD) · วันที่บนเอกสารอาจเป็น 24/12/2569 (พ.ศ.) ต้องเป็นวันที่ตามปฏิทินจริง',
        en: 'Valid example: 2026-12-24 (Gregorian YYYY-MM-DD). The source may show 24/12/2569 (B.E.); it must be a real calendar date.',
      },
    };
    const item = guidance[issue];
    return item ? (this.isThai() ? item.th : item.en) : null;
  }

  protected classificationLabel(entry: ScanEntry): string {
    const labels = this.isThai()
      ? { purchase: 'ภาษีซื้อ · เป็นของบริษัท', sales: 'ภาษีขาย · เป็นของบริษัท', unrelated: 'ไม่เกี่ยวข้อง · ตัดออกจากชุดบริษัท', needs_review: 'รอตรวจ · ข้อมูลไม่ครบ/ขัดแย้ง' }
      : { purchase: 'Purchase · Company document', sales: 'Sales · Company document', unrelated: 'Unrelated · Exclude from company set', needs_review: 'Needs review · Missing/conflicting data' };
    return labels[this.classifyEntry(entry)];
  }

  protected classificationCounts(): Record<string, number> {
    const counts: Record<string, number> = { purchase: 0, sales: 0, unrelated: 0, needs_review: 0 };
    for (const entry of this.results()) counts[this.classifyEntry(entry)] += 1;
    return counts;
  }
  protected previousResultPage(): void { this.resultPage.update(page => Math.max(0, page - 1)); }
  protected nextResultPage(): void { this.resultPage.update(page => Math.min(this.resultPageCount() - 1, page + 1)); }
  protected previousReviewPage(): void { this.reviewPage.update(page => Math.max(0, page - 1)); }
  protected nextReviewPage(): void { this.reviewPage.update(page => Math.min(this.reviewPageCount() - 1, page + 1)); }
  protected setSearchTerm(value: string): void { this.searchTerm.set(value); this.resultPage.set(0); }
  protected pageResults(): ScanEntry[] {
    const query = this.searchTerm().trim().toLocaleLowerCase();
    const filtered = query ? this.results().filter(item =>
      item.filename.toLocaleLowerCase().includes(query) || item.state.toLocaleLowerCase().includes(query) ||
      item.issues.some(issue => issue.toLocaleLowerCase().includes(query)),
    ) : this.results();
    return filtered.slice(this.resultPage() * this.pageSize, (this.resultPage() + 1) * this.pageSize);
  }
  protected resultPageCount(): number {
    const query = this.searchTerm().trim().toLocaleLowerCase();
    const total = query ? this.results().filter(item => item.filename.toLocaleLowerCase().includes(query) || item.state.toLocaleLowerCase().includes(query) || item.issues.some(issue => issue.toLocaleLowerCase().includes(query))).length : this.results().length;
    return Math.max(1, Math.ceil(total / this.pageSize));
  }
  protected pageReviews(): ReviewSnapshot[] {
    const items = this.visibleReviews();
    return items.slice(this.reviewPage() * this.pageSize, (this.reviewPage() + 1) * this.pageSize);
  }
  protected reviewPageCount(): number { return Math.max(1, Math.ceil(this.visibleReviews().length / this.pageSize)); }
  protected nextStep(): { tab: 'review' | 'reports'; title: string; detail: string } {
    const counts = this.batchCounts();
    const pending = this.visibleReviews();
    const hasExceptions = pending.some(review => ['NEEDS_REVIEW', 'PENDING_REVIEW', 'DEFERRED'].includes(review.status));
    const hasSamples = pending.some(review => review.status === 'SAMPLE_PENDING');
    const hasLoadedSnapshots = this.reviews().length > 0;
    if (hasExceptions || (!hasLoadedSnapshots && (counts['needs_review'] ?? 0) > 0)) {
      return { tab: 'review', title: this.isThai() ? 'ขั้นต่อไป: ตรวจข้อยกเว้น' : 'Next: review exceptions', detail: this.isThai() ? 'เริ่มจากเอกสารที่อ่านไม่ผ่านหรือมีข้อมูลขัดแย้ง จากนั้นตรวจรายการสุ่ม 5%' : 'Resolve exceptions first, then complete the deterministic 5% spot-check.' };
    }
    if (hasSamples || (!hasLoadedSnapshots && (counts['sample_pending'] ?? 0) > 0)) {
      return { tab: 'review', title: this.isThai() ? 'ขั้นต่อไป: ตรวจตัวอย่าง 5%' : 'Next: complete the 5% sample', detail: this.isThai() ? 'รายการที่ผ่านการตรวจอัตโนมัติยังต้องสุ่มตรวจ และยังไม่ใช่การอนุมัติภาษี' : 'Auto-checked documents still require spot-checking; this is not tax approval.' };
    }
    return { tab: 'reports', title: this.isThai() ? 'ขั้นต่อไป: เตรียมรายงานฉบับร่าง' : 'Next: prepare draft reports', detail: this.isThai() ? 'ตรวจคิวให้ครบก่อนส่งออก รายงานยังไม่ใช่ยอดภาษีที่ยืนยันแล้ว' : 'Review the queue before export. Reports remain unapproved drafts.' };
  }

  protected async loadSettings(): Promise<void> {
    try {
      const settings = await firstValueFrom(
        this.http.get<FolderSettings>('/api/tax/invoices/folder-settings'),
      );
      this.applySettings(settings);
    } catch {
      this.setMessage('error', this.isThai()
        ? 'โหลดการตั้งค่าโฟลเดอร์ไม่สำเร็จ กรุณาตรวจสอบการเข้าสู่ระบบ'
        : 'Could not load folder settings. Check your sign-in.');
    }
  }


  protected async loadDateFormatSettings(): Promise<void> {
    try {
      const settings = await firstValueFrom(this.http.get<InvoiceDateFormatSettings>('/api/tax/invoices/date-format'));
      this.dateOrder.set(settings.date_order);
      this.dateCalendar.set(settings.calendar);
    } catch {
      this.dateOrder.set('auto');
      this.dateCalendar.set('auto');
    }
  }

  protected setDateOrder(value: InvoiceDateFormatSettings['date_order']): void {
    this.dateOrder.set(value);
  }

  protected setDateCalendar(value: InvoiceDateFormatSettings['calendar']): void {
    this.dateCalendar.set(value);
  }

  protected async saveDateFormatSettings(): Promise<void> {
    if (!this.companyIdentity() || this.dateSettingsSaving() || this.scanning()) return;
    this.dateSettingsSaving.set(true);
    try {
      const saved = await firstValueFrom(this.http.put<InvoiceDateFormatSettings>(
        '/api/tax/invoices/date-format',
        { date_order: this.dateOrder(), calendar: this.dateCalendar() },
      ));
      this.dateOrder.set(saved.date_order);
      this.dateCalendar.set(saved.calendar);
      this.setMessage('success', this.isThai()
        ? 'บันทึกรูปแบบวันที่สำหรับกิจการและสาขานี้แล้ว การสแกนครั้งถัดไปจะใช้ค่านี้'
        : 'Date preferences saved for this company and branch. The next scan will use them.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'บันทึกรูปแบบวันที่ไม่สำเร็จ กรุณาลองอีกครั้ง'
        : 'Could not save date preferences. Please retry.');
    } finally {
      this.dateSettingsSaving.set(false);
    }
  }

  protected async chooseFolder(): Promise<void> {
    if (this.saving() || this.scanning()) return;
    this.setMessage('info', this.isThai()
      ? 'กำลังเปิดหน้าต่างเลือกโฟลเดอร์ของระบบ...'
      : 'Opening the operating system folder picker...');
    try {
      const selection = await firstValueFrom(
        this.http.post<FolderSelection>('/api/tax/invoices/folder-picker', {}),
      );
      this.pendingSelectionId.set(selection.selection_id);
      this.folderName.set(selection.folder_name);
      this.setMessage('success', this.isThai()
        ? 'เลือกโฟลเดอร์แล้ว กดบันทึกเพื่อใช้เป็นแหล่งข้อมูลประจำ'
        : 'Folder selected. Save it to make this your configured source.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'เปิด Native Folder Picker ไม่สำเร็จ หรือยกเลิกการเลือกโฟลเดอร์'
        : 'The native folder picker was unavailable or the selection was cancelled.');
    }
  }

  protected async saveSettings(): Promise<void> {
    if (this.saving()) return;
    this.saving.set(true);
    try {
      const saved = await firstValueFrom(
        this.http.put<FolderSettings>('/api/tax/invoices/folder-settings', {
          selection_id: this.pendingSelectionId(),
          recursive: this.recursive(),
        }),
      );
      this.pendingSelectionId.set(null);
      this.applySettings(saved);
      this.setMessage('success', this.isThai()
        ? 'บันทึกการตั้งค่าโฟลเดอร์ไว้ในเครื่องแล้ว'
        : 'Folder settings saved locally on this device.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'บันทึกการตั้งค่าไม่สำเร็จ กรุณาเลือกโฟลเดอร์ใหม่แล้วลองอีกครั้ง'
        : 'Could not save settings. Select the folder again and retry.');
    } finally {
      this.saving.set(false);
    }
  }

  protected async loadCleanupScopes(): Promise<void> {
    try {
      const scopes = await firstValueFrom(this.http.get<CleanupScopes>('/api/tax/invoices/cleanup/scopes'));
      this.cleanupScopes.set(scopes);
      const options = this.currentCleanupOptions();
      if (!options.some(option => option.id === this.cleanupScopeId())) {
        this.cleanupScopeId.set(options[0]?.id ?? '');
      }
    } catch {
      this.cleanupScopes.set({ imports: [], periods: [], companies: [], unassigned: [] });
    }
  }

  protected currentCleanupOptions(): Array<{ id: string; label: string; documents: number }> {
    const type = this.cleanupScopeType();
    if (type === 'unassigned') return this.cleanupScopes().unassigned.map(item => ({
      id: 'legacy', label: this.isThai() ? 'ข้อมูลเดิมที่ยังไม่จัดกลุ่ม' : 'Legacy unassigned data', documents: item.documents,
    }));
    if (type === 'import') return this.cleanupScopes().imports.map(item => ({
      id: item.import_id!, label: new Date(item.created_at ?? '').toLocaleString(), documents: item.documents,
    }));
    if (type === 'period') return this.cleanupScopes().periods.map(item => ({
      id: item.period_id!, label: item.period_id!, documents: item.documents,
    }));
    const identity = this.companyIdentity();
    return this.cleanupScopes().companies.map(item => ({
      id: item.company_id!,
      label: identity ? `${identity.company_name} · ${identity.branch_name}` : (this.isThai() ? 'บริษัทที่ยืนยันแล้ว' : 'Confirmed company'),
      documents: item.documents,
    }));
  }

  protected setCleanupScopeType(type: 'import' | 'period' | 'company' | 'unassigned'): void {
    this.cleanupScopeType.set(type);
    this.cleanupPreview.set(null);
    const options = type === 'import' ? this.cleanupScopes().imports
      : type === 'period' ? this.cleanupScopes().periods
        : type === 'company' ? this.cleanupScopes().companies : this.cleanupScopes().unassigned;
    const first = options[0];
    this.cleanupScopeId.set(type === 'import' ? (first?.import_id ?? '')
      : type === 'period' ? (first?.period_id ?? '')
        : type === 'company' ? (first?.company_id ?? '') : (first ? 'legacy' : ''));
  }

  protected setCleanupScopeId(id: string): void {
    this.cleanupScopeId.set(id);
    this.cleanupPreview.set(null);
  }

  protected async previewCleanup(): Promise<void> {
    if (!this.cleanupScopeId() || this.cleanupBusy()) return;
    this.cleanupBusy.set(true);
    try {
      const preview = await firstValueFrom(this.http.post<CleanupPreview>(
        '/api/tax/invoices/cleanup/preview',
        { scope_type: this.cleanupScopeType(), scope_id: this.cleanupScopeId() },
      ));
      this.cleanupPreview.set(preview);
    } catch {
      this.setMessage('error', this.isThai()
        ? 'คำนวณขอบเขตการลบไม่สำเร็จ กรุณาลองใหม่'
        : 'Could not calculate the deletion impact. Please retry.');
    } finally {
      this.cleanupBusy.set(false);
    }
  }

  protected async deleteSelectedScope(): Promise<void> {
    const preview = this.cleanupPreview();
    if (!preview || this.cleanupBusy() || this.scanning() || this.saving()) return;
    const confirmed = typeof window !== 'undefined' && window.confirm(
      this.isThai()
        ? `ยืนยันลบถาวรหรือไม่? จะลบเอกสาร ${preview.documents} รายการ, OCR/Review snapshots ${preview.review.snapshots} รายการ และประวัติการตรวจ/แก้ไข ${preview.review.review_events} รายการ ข้อมูลนี้กู้คืนไม่ได้ ไฟล์ต้นฉบับและการตั้งค่าโฟลเดอร์จะยังอยู่`
        : `Permanently delete ${preview.documents} documents, ${preview.review.snapshots} OCR/review snapshots, and ${preview.review.review_events} review/correction events? This cannot be undone. Original files and folder settings will be retained.`,
    );
    if (!confirmed) return;
    this.cleanupBusy.set(true);
    try {
      await firstValueFrom(this.http.delete('/api/tax/invoices/imported-data', {
        body: {
          scope_type: preview.scope_type, scope_id: preview.scope_id,
          expected_documents: preview.documents,
          expected_snapshots: preview.review.snapshots,
          expected_review_events: preview.review.review_events,
        },
      }));
      this.results.set([]);
      this.reviews.set([]);
      this.batchCounts.set({});
      this.correctionDrafts.set({});
      this.searchTerm.set('');
      this.resultPage.set(0);
      this.cleanupPreview.set(null);
      await Promise.all([this.loadCleanupScopes(), this.loadReviews(), this.loadCompanyIdentity()]);
      this.setMessage('success', this.isThai()
        ? 'ลบข้อมูลที่เลือกถาวรแล้ว ไฟล์ต้นฉบับยังอยู่ สามารถสแกนโฟลเดอร์เพื่ออ่านใหม่ได้'
        : 'Selected data was permanently deleted. Original files remain; scan the folder to re-import.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'ลบข้อมูลไม่สำเร็จ ระบบหยุด Import ไว้ก่อน กรุณาลองลบขอบเขตเดิมอีกครั้ง'
        : 'Deletion did not complete. Import was stopped; retry the same scope.');
    } finally {
      this.cleanupBusy.set(false);
    }
  }

  protected async scanFolder(forceReread = false): Promise<void> {
    if (!this.configured() || this.scanning() || this.pendingSelectionId()) return;
    this.scanning.set(true);
    this.results.set([]);
    this.batchCounts.set({});
    this.limitReached.set(false);
    this.scanProgress.set(null);
    this.resultPage.set(0);
    this.setMessage('info', this.isThai()
      ? (forceReread ? 'กำลังเตรียม Import และอ่าน OCR ใหม่ทั้งหมด...' : 'กำลังเตรียมสแกนโฟลเดอร์...')
      : (forceReread ? 'Preparing a full re-import and OCR reread...' : 'Preparing the folder scan...'));
    try {
      const started = await firstValueFrom(this.http.post<ScanJobStart>(
        '/api/tax/invoices/folder-scan-jobs',
        forceReread ? { force_reread: true } : {},
      ));
      try { if (typeof window !== 'undefined') window.localStorage.setItem('tax-invoice-active-scan-job', started.job_id); } catch { /* localStorage is optional; active polling still works. */ }
      await this.pollScanJob(started.job_id);
    } catch {
      this.scanning.set(false);
      this.setMessage('error', this.isThai() ? 'เริ่มงานสแกนไม่สำเร็จ กรุณาตรวจสอบโฟลเดอร์และลองอีกครั้ง' : 'Could not start the scan. Check the configured folder and retry.');
    }
  }

  private async resumeScanJob(jobId: string): Promise<void> {
    if (this.scanning()) return;
    this.scanning.set(true);
    await this.pollScanJob(jobId);
  }

  private async pollScanJob(jobId: string): Promise<void> {
    try {
      while (true) {
        const status = await firstValueFrom(this.http.get<ScanJobStatus>(
          `/api/tax/invoices/folder-scan-jobs/${encodeURIComponent(jobId)}`,
        ));
        this.scanProgress.set(status);
        if (status.status === 'completed') {
          this.results.set(status.entries);
          this.batchCounts.set(status.counts ?? {});
          this.limitReached.set(status.limit_reached);
          void this.loadReviews();
          try { if (typeof window !== 'undefined') window.localStorage.removeItem('tax-invoice-active-scan-job'); } catch { /* best-effort resume hint cleanup */ }
          const candidates = this.companyCandidates();
          if (!this.companyIdentity() && candidates.length > 0) {
            this.selectedCompanyKey.set('');
            this.activeTab.set('identity');
          } else {
            this.activeTab.set('summary');
          }
          const failed = status.entries.filter(entry => entry.state === 'failed').length;
          this.setMessage(failed > 0 ? 'error' : 'success', this.isThai()
            ? `สแกนเสร็จแล้ว ${status.entries.length} รายการ · พบ ${failed} รายการที่ต้องตรวจสอบ`
            : `Scan complete: ${status.entries.length} entries · ${failed} require attention.`);
          return;
        }
        if (status.status === 'failed') {
          try { if (typeof window !== 'undefined') window.localStorage.removeItem('tax-invoice-active-scan-job'); } catch { /* best-effort resume hint cleanup */ }
          this.setMessage('error', this.isThai() ? 'งานสแกนหยุดอย่างปลอดภัย ไม่สามารถอ่านโฟลเดอร์หรือบันทึกประวัติได้' : 'The scan stopped safely. The folder or local review store was unavailable.');
          return;
        }
        await new Promise(resolve => window.setTimeout(resolve, 700));
      }
    } catch {
      this.setMessage('error', this.isThai() ? 'ติดตามสถานะสแกนไม่สำเร็จ งานอาจหยุดแล้ว กรุณาลองใหม่' : 'Could not retrieve scan progress. The job may have stopped; retry the scan.');
      try { if (typeof window !== 'undefined') window.localStorage.removeItem('tax-invoice-active-scan-job'); } catch { /* best-effort resume hint cleanup */ }
    } finally {
      this.scanning.set(false);
    }
  }

  protected async loadReviews(): Promise<void> {
    try {
      const reviews = await firstValueFrom(
        this.http.get<ReviewSnapshot[]>('/api/tax/invoices/reviews'),
      );
      this.reviews.set(reviews);
      this.reviewPage.set(0);
    } catch {
      this.setMessage('error', this.isThai()
        ? 'โหลดประวัติการตรวจไม่สำเร็จ ระบบจะไม่ถือว่ารายการใดผ่านการตรวจ'
        : 'Could not load review history. No item will be treated as approved.');
    }
  }

  protected setCorrectionDraft(attemptId: string, fieldName: string, value: string): void {
    const key = `${attemptId}:${fieldName}`;
    this.correctionDrafts.update((current) => ({ ...current, [key]: value }));
  }

  protected correctionDraft(attemptId: string, fieldName: string, fallback: string | null): string {
    return this.correctionDrafts()[`${attemptId}:${fieldName}`] ?? fallback ?? '';
  }

  protected previewDocument(review: ReviewSnapshot): void {
    if (typeof window === 'undefined') return;
    const anchor = document.createElement('a');
    anchor.href = `/api/tax/invoices/reviews/${encodeURIComponent(review.attempt_id)}/preview`;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    anchor.click();
  }

  protected async submitCorrection(review: ReviewSnapshot, fieldName: string): Promise<void> {
    const key = `${review.attempt_id}:${fieldName}`;
    const value = this.correctionDrafts()[key];
    if (value === undefined) return;
    await this.submitReviewAction({
      attempt_id: review.attempt_id,
      action: 'correct',
      reason_code: 'ocr_transcription_error',
      field_name: fieldName,
      corrected_value: value,
    });
    this.correctionDrafts.update((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
  }

  protected async reviewAction(review: ReviewSnapshot, action: 'accept' | 'reject' | 'defer'): Promise<void> {
    const reason_code = action === 'accept'
      ? 'verified_against_source'
      : action === 'reject' ? 'unsupported_document' : 'need_more_evidence';
    await this.submitReviewAction({ attempt_id: review.attempt_id, action, reason_code });
  }

  private async submitReviewAction(payload: {
    attempt_id: string;
    action: string;
    reason_code: string;
    field_name?: string;
    corrected_value?: string;
  }): Promise<void> {
    try {
      const updated = await firstValueFrom(
        this.http.post<ReviewSnapshot>('/api/tax/invoices/reviews/action', payload),
      );
      this.reviews.update((items) => [
        updated,
        ...items.filter((item) => item.attempt_id !== updated.attempt_id),
      ]);
      this.reviewPage.set(0);
      this.setMessage('success', this.isThai()
        ? 'บันทึกการตรวจพร้อมประวัติผู้ตรวจแล้ว'
        : 'Review action and reviewer audit event saved.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'บันทึกผลตรวจไม่สำเร็จ ไม่มีการเปลี่ยนสถานะรายการ'
        : 'Review action could not be saved. The item status was not changed.');
    }
  }

  protected latestCorrection(review: ReviewSnapshot, fieldName: string): string | null {
    const event = [...review.events].reverse().find((item) =>
      item.action === 'correct' && item.field_name === fieldName,
    );
    return event?.corrected_value ?? null;
  }

  protected async downloadReport(): Promise<void> {
    const entries = this.results();
    if (entries.length === 0) return;
    const reportEntries = entries.filter(entry => entry.attempt_id && entry.content_sha256).map(entry => ({
      attempt_id: entry.attempt_id!,
      content_sha256: entry.content_sha256!,
    }));
    if (reportEntries.length === 0) {
      this.setMessage('error', this.isThai()
        ? 'ไม่มีข้อมูลผลสแกนที่บันทึกไว้สำหรับส่งออก กรุณาสแกนโฟลเดอร์อีกครั้ง'
        : 'No saved scan results are available to export. Scan the folder again.');
      return;
    }
    try {
      const file = await firstValueFrom(this.http.post(
        '/api/tax/invoices/report.xlsx',
        { entries: reportEntries },
        { responseType: 'blob' },
      ));
      this.downloadFile('tax-invoice-report-draft.xlsx', file);
      this.setMessage('success', this.isThai()
        ? 'สร้างรายงาน Excel ฉบับร่างแล้ว · ข้อมูลยังรอการตรวจสอบ'
        : 'Draft Excel report created. Extracted values still require review.');
    } catch {
      this.setMessage('error', this.isThai()
        ? 'สร้างรายงาน Excel ไม่สำเร็จ กรุณาสแกนใหม่แล้วลองอีกครั้ง'
        : 'Could not create the Excel report. Scan again and retry.');
    }
  }

  protected downloadRawData(): void {
    const entries = this.results();
    if (entries.length === 0) return;
    const rows: string[][] = [[
      'source_file', 'source_sha256', 'document_state', 'document_kind',
      'extraction_path', 'review_status', 'issue_codes', 'field_name',
      'raw_value', 'normalized_value', 'confidence', 'page_number',
      'tax_direction',
    ]];
    for (const entry of entries) {
      const reviewStatus = entry.review_status ?? 'UNVERIFIED';
      if (entry.fields.length === 0) {
        rows.push([
          entry.filename, entry.content_sha256 ?? '', entry.state,
          entry.document_kind ?? '', entry.extraction_path ?? '',
          reviewStatus, entry.issues.join(';'), '', '', '', '', '',
          'UNCLASSIFIED',
        ]);
        continue;
      }
      for (const field of entry.fields) {
        rows.push([
          entry.filename, entry.content_sha256 ?? '', entry.state,
          entry.document_kind ?? '', entry.extraction_path ?? '',
          reviewStatus, entry.issues.join(';'), field.field_name,
          field.raw_value, field.normalized_value ?? '',
          String(field.confidence), String(field.page_number),
          'UNCLASSIFIED',
        ]);
      }
    }
    this.downloadCsv('tax-invoice-extracted-raw.csv', rows);
    this.setMessage('success', this.isThai()
      ? 'สร้างรายงานข้อมูล OCR แล้ว · ทุกยอดยังเป็นฉบับร่างและรอการยืนยัน'
      : 'OCR report exported. All values remain draft and require confirmation.');
  }

  protected downloadExceptions(): void {
    const entries = this.results().filter((entry) =>
      ['needs_review', 'sample_pending', 'deferred', 'rejected', 'failed', 'duplicate', 'unknown'].includes(entry.state)
        || entry.issues.length > 0,
    );
    if (entries.length === 0) {
      this.setMessage('info', this.isThai()
        ? 'ไม่พบรายการข้อยกเว้นจากผลสแกนชุดนี้'
        : 'No scan exceptions were found.');
      return;
    }
    const rows: string[][] = [[
      'source_file', 'source_sha256', 'state', 'document_kind',
      'issue_codes', 'error_code', 'field_name', 'raw_value',
      'normalized_value', 'confidence', 'page_number',
    ]];
    for (const entry of entries) {
      const flagged = entry.fields.length
        ? (entry.state !== 'ready' || entry.issues.length > 0 ? entry.fields : [])
        : [null];
      for (const field of flagged) {
        rows.push([
          entry.filename, entry.content_sha256 ?? '', entry.state,
          entry.document_kind ?? '', entry.issues.join(';'),
          entry.error_code ?? '', field?.field_name ?? '',
          field?.raw_value ?? '', field?.normalized_value ?? '',
          field ? String(field.confidence) : '',
          field ? String(field.page_number) : '',
        ]);
      }
    }
    this.downloadCsv('tax-invoice-exceptions-draft.csv', rows);
  }

  private serializeCsv(rows: string[][]): string {
    return '\uFEFF' + rows.map((row) =>
      row.map((value) => {
        const safeValue = value.length > 0 && ['=', '+', '-', '@', '\t', '\r'].includes(value[0]) ? "'" + value : value;
        return '"' + safeValue.replace(/"/g, '""') + '"';
      }).join(','),
    ).join('\\r\\n');
  }

  private downloadCsv(filename: string, rows: string[][]): void {
    const blob = new Blob([this.serializeCsv(rows)], { type: 'text/csv;charset=utf-8' });
    this.downloadFile(filename, blob);
  }

  protected downloadFile(filename: string, blob: Blob): void {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  protected setRecursive(value: boolean): void {
    this.recursive.set(value);
  }

  private applySettings(settings: FolderSettings): void {
    this.configured.set(settings.configured);
    this.folderName.set(settings.folder_name);
    this.recursive.set(settings.recursive);
  }

  private setMessage(kind: 'info' | 'error' | 'success', message: string): void {
    this.messageKind.set(kind);
    this.message.set(message);
  }
}
