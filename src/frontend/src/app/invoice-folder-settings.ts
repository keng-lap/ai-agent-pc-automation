import { HttpClient } from '@angular/common/http';
import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { UiLanguage } from './chat/chat-api';

type FolderSettings = {
  configured: boolean;
  folder_name: string | null;
  recursive: boolean;
};
type FolderSelection = {
  selection_id: string;
  folder_name: string;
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
};
type ScanResponse = {
  entries: ScanEntry[];
  files_seen: number;
  limit_reached: boolean;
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
  protected readonly pendingSelectionId = signal<string | null>(null);
  protected readonly saving = signal(false);
  protected readonly scanning = signal(false);
  protected readonly message = signal('');
  protected readonly messageKind = signal<'info' | 'error' | 'success'>('info');
  protected readonly results = signal<ScanEntry[]>([]);
  protected readonly limitReached = signal(false);

  ngOnInit(): void {
    void this.loadSettings();
  }

  protected isThai(): boolean {
    return this.language === 'th';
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

  protected async scanFolder(): Promise<void> {
    if (!this.configured() || this.scanning() || this.pendingSelectionId()) return;
    this.scanning.set(true);
    this.results.set([]);
    this.limitReached.set(false);
    this.setMessage('info', this.isThai() ? 'กำลังสแกนโฟลเดอร์ในเครื่อง...' : 'Scanning the local folder...');
    try {
      const response = await firstValueFrom(
        this.http.post<ScanResponse>('/api/tax/invoices/folder-scan', {}),
      );
      this.results.set(response.entries);
      this.limitReached.set(response.limit_reached);
      const failed = response.entries.filter((entry) => entry.state === 'failed').length;
      this.setMessage(failed > 0 ? 'error' : 'success', this.isThai()
        ? `สแกนเสร็จแล้ว ${response.entries.length} รายการ · พบ ${failed} รายการที่ต้องตรวจสอบ`
        : `Scan complete: ${response.entries.length} entries · ${failed} require attention.`);
    } catch {
      this.setMessage('error', this.isThai()
        ? 'สแกนไม่สำเร็จ โฟลเดอร์อาจถูกย้าย ลบ หรือเปลี่ยนเป็น Symlink/Junction'
        : 'Scan failed. The folder may have moved, been removed, or become a symlink/junction.');
    } finally {
      this.scanning.set(false);
    }
  }

  protected async downloadReport(): Promise<void> {
    const entries = this.results();
    if (entries.length === 0) return;
    try {
      const file = await firstValueFrom(this.http.post(
        '/api/tax/invoices/report.xlsx',
        { entries },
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
      const reviewStatus = entry.state === 'ready' ? 'PENDING_HUMAN_REVIEW' : 'EXCEPTION';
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
      entry.state !== 'ready' || entry.issues.length > 0,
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
