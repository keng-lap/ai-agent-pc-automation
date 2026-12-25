import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InvoiceFolderSettingsComponent } from './invoice-folder-settings';

type TestHandle = {
  kind: 'file' | 'directory';
  name: string;
  getFile?: () => Promise<File>;
  values?: () => AsyncIterable<TestHandle>;
};

const response = {
  filename: 'invoice.pdf',
  state: 'needs_review',
  content_sha256: 'a'.repeat(64),
  document_kind: 'full_tax_invoice',
  extraction_path: 'pdf_text',
  issues: ['missing_issue_date'],
  fields: [],
  error_code: null,
};

describe('InvoiceFolderSettingsComponent', () => {
  let fixture: ComponentFixture<InvoiceFolderSettingsComponent>;
  let http: HttpTestingController;
  let originalPicker: unknown;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [InvoiceFolderSettingsComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    fixture = TestBed.createComponent(InvoiceFolderSettingsComponent);
    http = TestBed.inject(HttpTestingController);
    originalPicker = (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker;
  });

  afterEach(() => {
    http.verify();
    if (originalPicker === undefined) {
      delete (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker;
    } else {
      (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker = originalPicker as never;
    }
    vi.restoreAllMocks();
  });

  function fileHandle(name: string, bytes = 'synthetic-pdf'): TestHandle {
    const file = new File([bytes], name, { type: 'application/pdf' });
    return { kind: 'file', name, getFile: async () => file };
  }

  function directoryHandle(entries: TestHandle[]): TestHandle {
    return {
      kind: 'directory',
      name: 'Invoices',
      async *values() {
        for (const entry of entries) yield entry;
      },
    };
  }

  it('reports unsupported browsers without attempting filesystem access', async () => {
    delete (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker;

    await (fixture.componentInstance as any).chooseFolder();

    expect((fixture.componentInstance as any).message()).toContain('ไม่รองรับ');
    expect((fixture.componentInstance as any).directory()).toBeNull();
  });

  it('scans selected files locally, skips unsupported entries, and detects exact duplicates', async () => {
    const root = directoryHandle([
      fileHandle('invoice.pdf'),
      fileHandle('copy.pdf'),
      fileHandle('.hidden.pdf'),
      fileHandle('partial.pdf.crdownload'),
      fileHandle('notes.txt'),
    ]);
    (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker = vi.fn(async () => root);
    vi.spyOn(crypto.subtle, 'digest').mockResolvedValue(new Uint8Array(32).buffer);

    await (fixture.componentInstance as any).chooseFolder();
    const scan = (fixture.componentInstance as any).scanFolder() as Promise<void>;
    await vi.waitFor(() => expect(http.match('/api/tax/invoices/read')).toHaveLength(1));
    const request = http.expectOne('/api/tax/invoices/read');
    expect(request.request.body).not.toHaveProperty('folder_path');
    expect(request.request.body.filename).toBe('invoice.pdf');
    request.flush(response);
    await scan;

    expect((fixture.componentInstance as any).results().map((item) => item.state)).toEqual([
      'needs_review',
      'duplicate',
    ]);
    expect((fixture.componentInstance as any).skippedCount()).toBe(3);
  });

  it('continues processing subsequent files after a backend failure', async () => {
    const root = directoryHandle([fileHandle('first.pdf', 'first'), fileHandle('second.pdf', 'second')]);
    (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker = vi.fn(async () => root);
    vi.spyOn(crypto.subtle, 'digest')
      .mockResolvedValueOnce(new Uint8Array(32).buffer)
      .mockResolvedValueOnce(new Uint8Array(32).fill(1).buffer);

    await (fixture.componentInstance as any).chooseFolder();
    const scan = (fixture.componentInstance as any).scanFolder() as Promise<void>;
    await vi.waitFor(() => expect(http.match('/api/tax/invoices/read')).toHaveLength(1));
    http.expectOne('/api/tax/invoices/read').flush({ detail: 'unavailable' }, { status: 503, statusText: 'Unavailable' });
    await vi.waitFor(() => expect(http.match('/api/tax/invoices/read')).toHaveLength(1));
    http.expectOne('/api/tax/invoices/read').flush({ ...response, filename: 'second.pdf' });
    await scan;

    expect((fixture.componentInstance as any).results().map((item) => item.state)).toEqual([
      'failed',
      'needs_review',
    ]);
  });
});
