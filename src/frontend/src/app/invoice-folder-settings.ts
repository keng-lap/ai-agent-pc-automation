import { HttpClient } from '@angular/common/http';
import { Component, Input, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { UiLanguage } from './chat/chat-api';

type FolderEntryHandle = {
  kind: 'file' | 'directory';
  name: string;
  getFile?: () => Promise<File>;
  values?: () => AsyncIterable<FolderEntryHandle>;
};
type DirectoryPickerWindow = Window & {
  showDirectoryPicker?: (options?: { mode?: 'read' }) => Promise<FolderEntryHandle>;
};
type InvoiceReadResponse = {
  filename: string;
  state: 'ready' | 'needs_review' | 'unsupported' | 'failed';
  content_sha256: string | null;
  document_kind: string | null;
  extraction_path: string | null;
  issues: string[];
  fields: Array<{ field_name: string; raw_value: string; normalized_value: string | null; confidence: number; page_number: number }>;
  error_code: string | null;
};
type ScanEntry = {
  filename: string;
  state: string;
  detail: string;
};

const MAX_FILE_BYTES = 15 * 1024 * 1024;
const MAX_SCAN_BYTES = 256 * 1024 * 1024;
const MAX_SCAN_FILES = 2_000;
const MEDIA_TYPES: Record<string, string> = {
  pdf: 'application/pdf',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  tif: 'image/tiff',
  tiff: 'image/tiff',
  webp: 'image/webp',
};
const TEMP_SUFFIXES = ['.tmp', '.part', '.crdownload', '.download'];

@Component({
  selector: 'app-invoice-folder-settings',
  standalone: true,
  templateUrl: './invoice-folder-settings.html',
  styleUrl: './invoice-folder-settings.css',
})
export class InvoiceFolderSettingsComponent {
  private readonly http = inject(HttpClient);
  @Input() language: UiLanguage = 'th';

  protected readonly directory = signal<FolderEntryHandle | null>(null);
  protected readonly recursive = signal(false);
  protected readonly scanning = signal(false);
  protected readonly message = signal('');
  protected readonly messageKind = signal<'info' | 'error' | 'success'>('info');
  protected readonly results = signal<ScanEntry[]>([]);
  protected readonly skippedCount = signal(0);
  protected readonly limitReached = signal(false);

  protected isThai(): boolean {
    return this.language === 'th';
  }

  protected async chooseFolder(): Promise<void> {
    const picker = (window as DirectoryPickerWindow).showDirectoryPicker;
    if (!picker) {
      this.messageKind.set('error');
      this.message.set(this.isThai()
        ? 'เบราว์เซอร์นี้ไม่รองรับการเลือกโฟลเดอร์ กรุณาใช้ Chrome หรือ Edge รุ่นปัจจุบัน'
        : 'Folder selection is not supported in this browser. Use a current version of Chrome or Edge.');
      return;
    }
    try {
      const selected = await picker.call(window, { mode: 'read' });
      this.directory.set(selected);
      this.results.set([]);
      this.skippedCount.set(0);
      this.limitReached.set(false);
      this.messageKind.set('success');
      this.message.set(this.isThai()
        ? 'เลือกโฟลเดอร์แล้ว · ระบบจะอ่านไฟล์โดยไม่แก้ไขต้นฉบับ'
        : 'Folder selected. Source files will be read without modification.');
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return;
      this.messageKind.set('error');
      this.message.set(this.isThai()
        ? 'ไม่สามารถเปิดโฟลเดอร์ที่เลือกได้ กรุณาอนุญาตการเข้าถึงแล้วลองอีกครั้ง'
        : 'Could not access the selected folder. Grant access and try again.');
    }
  }

  protected async scanFolder(): Promise<void> {
    const root = this.directory();
    if (!root || this.scanning()) return;
    this.scanning.set(true);
    this.results.set([]);
    this.skippedCount.set(0);
    this.limitReached.set(false);
    this.messageKind.set('info');
    this.message.set(this.isThai() ? 'กำลังอ่านไฟล์ในโฟลเดอร์...' : 'Reading files in the selected folder...');

    const rows: ScanEntry[] = [];
    const seenHashes = new Set<string>();
    let bytesRead = 0;
    let filesSeen = 0;
    let skipped = 0;
    let reachedLimit = false;

    try {
      for await (const entry of this.entries(root, this.recursive())) {
        if (filesSeen >= MAX_SCAN_FILES) {
          reachedLimit = true;
          break;
        }
        if (entry.kind !== 'file' || !entry.getFile) continue;
        const extension = entry.name.includes('.') ? entry.name.split('.').pop()!.toLowerCase() : '';
        if (entry.name.startsWith('.') || TEMP_SUFFIXES.some((suffix) => entry.name.toLowerCase().endsWith(suffix))
          || !MEDIA_TYPES[extension]) {
          skipped += 1;
          continue;
        }
        filesSeen += 1;
        try {
          const file = await entry.getFile();
          if (file.size <= 0) {
            rows.push({ filename: entry.name, state: 'failed', detail: 'empty_file' });
            continue;
          }
          if (file.size > MAX_FILE_BYTES) {
            rows.push({ filename: entry.name, state: 'failed', detail: 'file_too_large' });
            continue;
          }
          if (bytesRead + file.size > MAX_SCAN_BYTES) {
            rows.push({ filename: entry.name, state: 'failed', detail: 'scan_total_size_limit' });
            reachedLimit = true;
            break;
          }
          const content = await file.arrayBuffer();
          if (content.byteLength !== file.size) {
            rows.push({ filename: entry.name, state: 'failed', detail: 'file_changed_during_read' });
            continue;
          }
          bytesRead += content.byteLength;
          const digest = await this.sha256(content);
          if (seenHashes.has(digest)) {
            rows.push({ filename: entry.name, state: 'duplicate', detail: 'exact_content_hash_duplicate' });
            continue;
          }
          seenHashes.add(digest);
          const encoded = this.toBase64(content);
          const response = await firstValueFrom(this.http.post<InvoiceReadResponse>(
            '/api/tax/invoices/read',
            { filename: entry.name, media_type: MEDIA_TYPES[extension], content_base64: encoded },
          ));
          rows.push({
            filename: entry.name,
            state: response.state,
            detail: response.error_code ?? response.issues.join(', ') ?? '',
          });
        } catch {
          rows.push({ filename: entry.name, state: 'failed', detail: 'file_read_or_backend_error' });
        }
        this.results.set([...rows]);
      }
    } catch {
      this.messageKind.set('error');
      this.message.set(this.isThai()
        ? 'อ่านรายการไฟล์ไม่สำเร็จ สิทธิ์เข้าถึงโฟลเดอร์อาจหมดอายุ'
        : 'Could not enumerate the folder. Folder permission may have expired.');
    } finally {
      this.skippedCount.set(skipped);
      this.limitReached.set(reachedLimit);
      this.results.set([...rows]);
      this.scanning.set(false);
      if (this.messageKind() !== 'error') {
        this.messageKind.set(rows.some((row) => row.state === 'failed') ? 'error' : 'success');
        this.message.set(this.isThai()
          ? `สแกนเสร็จแล้ว ${rows.length} ไฟล์ · ข้าม ${skipped} ไฟล์`
          : `Scan finished: ${rows.length} files · ${skipped} skipped`);
      }
    }
  }

  private async *entries(
    directory: FolderEntryHandle,
    recursive: boolean,
  ): AsyncGenerator<FolderEntryHandle> {
    if (!directory.values) return;
    for await (const entry of directory.values()) {
      if (entry.kind === 'file') {
        yield entry;
      } else if (recursive && entry.kind === 'directory') {
        yield* this.entries(entry, true);
      }
    }
  }

  private async sha256(content: ArrayBuffer): Promise<string> {
    const digest = await crypto.subtle.digest('SHA-256', content);
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
  }

  private toBase64(content: ArrayBuffer): string {
    const bytes = new Uint8Array(content);
    let binary = '';
    for (let offset = 0; offset < bytes.length; offset += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
    }
    return btoa(binary);
  }
}
