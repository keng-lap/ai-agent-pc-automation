import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InvoiceFolderSettingsComponent } from './invoice-folder-settings';

describe('InvoiceFolderSettingsComponent', () => {
  let fixture: ComponentFixture<InvoiceFolderSettingsComponent>;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [InvoiceFolderSettingsComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    fixture = TestBed.createComponent(InvoiceFolderSettingsComponent);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.match('/api/tax/invoices/reviews').forEach((request) => request.flush([]));
    http.match('/api/tax/invoices/company-identity').forEach((request) => request.flush(null));
    http.match('/api/tax/invoices/folder-settings').forEach((request) => request.flush({
      configured: false,
      folder_name: null,
      recursive: false,
    }));
    http.match('/api/tax/invoices/cleanup/scopes').forEach((request) => request.flush({
      imports: [], periods: [], companies: [], unassigned: [],
    }));
    http.verify();
  });

  it('loads only the saved folder name and recursive preference', async () => {
    const pending = (fixture.componentInstance as any).loadSettings() as Promise<void>;
    const request = http.expectOne('/api/tax/invoices/folder-settings');
    expect(request.request.method).toBe('GET');
    request.flush({ configured: true, folder_name: 'Invoices', recursive: false });
    await pending;

    expect((fixture.componentInstance as any).configured()).toBe(true);
    expect((fixture.componentInstance as any).folderName()).toBe('Invoices');
    expect((fixture.componentInstance as any).recursive()).toBe(false);
  });

  it('uses the native picker endpoint and saves only its one-use selection id', async () => {
    const choosing = (fixture.componentInstance as any).chooseFolder() as Promise<void>;
    const picker = http.expectOne('/api/tax/invoices/folder-picker');
    expect(picker.request.method).toBe('POST');
    picker.flush({ selection_id: 'opaque-one-time-selection-id-1234567890', folder_name: 'Invoices' });
    await choosing;

    expect((fixture.componentInstance as any).folderName()).toBe('Invoices');
    expect((fixture.componentInstance as any).pendingSelectionId()).toBe('opaque-one-time-selection-id-1234567890');

    const saving = (fixture.componentInstance as any).saveSettings() as Promise<void>;
    const save = http.expectOne('/api/tax/invoices/folder-settings');
    expect(save.request.method).toBe('PUT');
    expect(save.request.body).toEqual({
      selection_id: 'opaque-one-time-selection-id-1234567890',
      recursive: false,
    });
    expect(save.request.body).not.toHaveProperty('folder');
    expect(save.request.body).not.toHaveProperty('path');
    save.flush({ configured: true, folder_name: 'Invoices', recursive: false });
    await saving;

    expect((fixture.componentInstance as any).pendingSelectionId()).toBeNull();
    expect((fixture.componentInstance as any).configured()).toBe(true);
  });

  it('updates the recursive preference without sending a folder path', async () => {
    (fixture.componentInstance as any).applySettings({
      configured: true,
      folder_name: 'Invoices',
      recursive: false,
    });
    (fixture.componentInstance as any).setRecursive(true);

    const saving = (fixture.componentInstance as any).saveSettings() as Promise<void>;
    const save = http.expectOne('/api/tax/invoices/folder-settings');
    expect(save.request.body).toEqual({ selection_id: null, recursive: true });
    save.flush({ configured: true, folder_name: 'Invoices', recursive: true });
    await saving;

    expect((fixture.componentInstance as any).recursive()).toBe(true);
  });

  it('previews a selected import scope and permanently deletes only after confirmation', async () => {
    const component = fixture.componentInstance as any;
    component.cleanupScopeType.set('import');
    component.cleanupScopeId.set('a'.repeat(32));
    const previewing = component.previewCleanup() as Promise<void>;
    const preview = http.expectOne('/api/tax/invoices/cleanup/preview');
    expect(preview.request.method).toBe('POST');
    expect(preview.request.body).toEqual({ scope_type: 'import', scope_id: 'a'.repeat(32) });
    preview.flush({
      scope_type: 'import', scope_id: 'a'.repeat(32), documents: 3,
      review: { snapshots: 3, review_events: 2 }, permanent: true, original_files_retained: true,
    });
    await previewing;
    expect(component.cleanupPreview().documents).toBe(3);

    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const deleting = component.deleteSelectedScope() as Promise<void>;
    const remove = http.expectOne('/api/tax/invoices/imported-data');
    expect(remove.request.method).toBe('DELETE');
    expect(remove.request.body).toEqual({
      scope_type: 'import', scope_id: 'a'.repeat(32),
      expected_documents: 3, expected_snapshots: 3, expected_review_events: 2,
    });
    remove.flush({ cleared: true });
    await Promise.resolve();
    const scopes = http.expectOne('/api/tax/invoices/cleanup/scopes');
    scopes.flush({ imports: [], periods: [], companies: [] });
    const reviews = http.expectOne('/api/tax/invoices/reviews');
    reviews.flush([]);
    const identity = http.expectOne('/api/tax/invoices/company-identity');
    identity.flush(null);
    await deleting;
    expect(confirm).toHaveBeenCalledOnce();
    expect(confirm.mock.calls[0][0]).toContain('3');
    expect(component.cleanupPreview()).toBeNull();
  });

  it('does not delete when permanent-deletion confirmation is cancelled', async () => {
    const component = fixture.componentInstance as any;
    component.cleanupPreview.set({
      scope_type: 'period', scope_id: '2026-12', documents: 4,
      review: { snapshots: 4, review_events: 5 }, permanent: true, original_files_retained: true,
    });
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    await component.deleteSelectedScope();
    http.expectNone('/api/tax/invoices/imported-data');
    expect(component.cleanupPreview()).not.toBeNull();
  });

  it('shows backend scan results and does not enumerate browser files', async () => {
    (fixture.componentInstance as any).applySettings({
      configured: true,
      folder_name: 'Invoices',
      recursive: false,
    });
    const scanning = (fixture.componentInstance as any).scanFolder() as Promise<void>;
    const start = http.expectOne('/api/tax/invoices/folder-scan-jobs');
    expect(start.request.method).toBe('POST');
    expect(start.request.body).toEqual({});
    start.flush({ job_id: 'synthetic-scan-job-000000000000000000000001' });
    await Promise.resolve();
    const request = http.expectOne('/api/tax/invoices/folder-scan-jobs/synthetic-scan-job-000000000000000000000001');
    expect(request.request.method).toBe('GET');
    request.flush({
      job_id: 'synthetic-scan-job-000000000000000000000001',
      status: 'completed',
      phase: 'completed',
      processed: 1,
      total: 1,
      percent: 100,
      files_seen: 1,
      limit_reached: false,
      counts: { needs_review: 1, failed: 0, duplicate: 0, skipped: 0 },
      error_code: null,
      entries: [{
        filename: 'invoice.pdf',
        state: 'needs_review',
        content_sha256: 'a'.repeat(64),
        document_kind: 'full_tax_invoice',
        extraction_path: 'pdf_text',
        issues: ['missing_issue_date'],
        fields: [{
          field_name: 'document_number',
          raw_value: 'INV-SYN-001',
          normalized_value: 'INV-SYN-001',
          confidence: 0.96,
          page_number: 1,
          source_text: 'เลขที่ใบกำกับภาษี: INV-SYN-001',
          region: [[10, 20], [100, 20], [100, 40], [10, 40]],
        }],
        error_code: null,
        source_file_id: 'synthetic-source-001',
        reader_version: 'reader-test/1',
        schema_version: 'schema-test/1',
        normalizer_version: 'normalizer-test/1',
        processed_at: '2026-12-26T12:00:00+00:00',
      }],
    });
    await scanning;
    fixture.detectChanges();
    const settings = http.expectOne('/api/tax/invoices/folder-settings');
    expect(settings.request.method).toBe('GET');
    settings.flush({ configured: true, folder_name: 'Invoices', recursive: false });
    await fixture.whenStable();
    fixture.detectChanges();

    expect((fixture.componentInstance as any).results()[0].filename).toBe('invoice.pdf');
    expect((fixture.componentInstance as any).results()[0].state).toBe('needs_review');
    expect((fixture.componentInstance as any).batchCounts()).toEqual({ needs_review: 1, failed: 0, duplicate: 0, skipped: 0 });
    expect(fixture.nativeElement.textContent).toContain('INV-SYN-001');
    expect(fixture.nativeElement.textContent).toContain('เลขที่ใบกำกับภาษี: INV-SYN-001');
    expect(fixture.nativeElement.textContent).toContain('96%');
  });
  it('exports every OCR field with source traceability and keeps extracted values unapproved', () => {
    const component = fixture.componentInstance as any;
    component.results.set([{
      filename: 'invoice-01.pdf',
      state: 'auto_checked',
      review_status: 'AUTO_CHECKED',
      content_sha256: 'b'.repeat(64),
      document_kind: 'full_tax_invoice',
      extraction_path: 'pdf_text',
      issues: [],
      error_code: null,
      fields: [{
        field_name: 'total_amount',
        raw_value: '1,070.00',
        normalized_value: '1070.00',
        confidence: 0.99,
        page_number: 1,
      }, {
        field_name: 'reference',
        raw_value: '=HYPERLINK(\"https://example.invalid\")',
        normalized_value: '=HYPERLINK(\"https://example.invalid\")',
        confidence: 0.9,
        page_number: 1,
      }],
    }]);
    let exported: { filename: string; rows: string[][] } | null = null;
    component.downloadCsv = (filename: string, rows: string[][]) => {
      exported = { filename, rows };
    };

    component.downloadRawData();

    expect(exported).not.toBeNull();
    expect(exported!.filename).toBe('tax-invoice-extracted-raw.csv');
    expect(exported!.rows[1]).toEqual([
      'invoice-01.pdf', 'b'.repeat(64), 'auto_checked', 'full_tax_invoice',
      'pdf_text', 'AUTO_CHECKED', '', 'total_amount',
      '1,070.00', '1070.00', '0.99', '1', 'UNCLASSIFIED',
    ]);
  });

  it('exports low-confidence fields and non-ready files as exceptions', () => {
    const component = fixture.componentInstance as any;
    component.results.set([{
      filename: 'uncertain.pdf',
      state: 'needs_review',
      content_sha256: 'c'.repeat(64),
      document_kind: 'full_tax_invoice',
      extraction_path: 'tesseract',
      issues: ['low_confidence'],
      error_code: null,
      fields: [{
        field_name: 'tax_id',
        raw_value: '01055',
        normalized_value: null,
        confidence: 0.42,
        page_number: 1,
      }],
    }]);
    let exported: { filename: string; rows: string[][] } | null = null;
    component.downloadCsv = (filename: string, rows: string[][]) => {
      exported = { filename, rows };
    };

    component.downloadExceptions();

    expect(exported).not.toBeNull();
    expect(exported!.filename).toBe('tax-invoice-exceptions-draft.csv');
    expect(exported!.rows[1]).toEqual([
      'uncertain.pdf', 'c'.repeat(64), 'needs_review', 'full_tax_invoice',
      'low_confidence', '', 'tax_id', '01055', '', '0.42', '1',
    ]);
  });

  it('requests the draft Excel workbook using the current scan results', async () => {
    const component = fixture.componentInstance as any;
    component.results.set([{
      filename: 'invoice.pdf',
      state: 'ready',
      attempt_id: 'e'.repeat(32),
      content_sha256: 'd'.repeat(64),
      document_kind: 'full_tax_invoice',
      extraction_path: 'pdf_text',
      issues: [],
      fields: [],
      error_code: null,
    }]);
    let downloaded: { filename: string; blob: Blob } | null = null;
    component.downloadFile = (filename: string, blob: Blob) => {
      downloaded = { filename, blob };
    };

    const pending = component.downloadReport() as Promise<void>;
    const request = http.expectOne('/api/tax/invoices/report.xlsx');
    expect(request.request.method).toBe('POST');
    expect(request.request.body.entries).toEqual([{
      attempt_id: 'e'.repeat(32),
      content_sha256: 'd'.repeat(64),
    }]);
    request.flush(new Blob(['workbook']));
    await pending;

    expect(downloaded).not.toBeNull();
    expect(downloaded!.filename).toBe('tax-invoice-report-draft.xlsx');
  });

  it('escapes spreadsheet formulas in CSV serialization', () => {
    const component = fixture.componentInstance as any;
    const csv = component.serializeCsv([
      ['source_file', 'raw_value'],
      ['invoice.pdf', '=HYPERLINK("https://example.invalid")'],
      ['invoice-2.pdf', '-1,200.00'],
    ]);

    expect(csv).toContain("\"'=HYPERLINK(");
    expect(csv).toContain("'-1,200.00");
  });


  it('loads the persisted review queue for the signed-in owner', async () => {
    const pending = (fixture.componentInstance as any).loadReviews() as Promise<void>;
    const request = http.expectOne('/api/tax/invoices/reviews');
    expect(request.request.method).toBe('GET');
    request.flush([{
      source_file_id: 'a'.repeat(32),
      attempt_id: 'b'.repeat(32),
      filename: 'saved-invoice.pdf',
      content_sha256: 'c'.repeat(64),
      created_at: '2026-12-30T10:00:00+00:00',
      payload: {
        document_kind: 'full_tax_invoice',
        extraction_path: 'pdf_text',
        issues: [],
        fields: [],
        reader_version: 'reader/1',
        schema_version: 'schema/1',
        normalizer_version: 'normalizer/1',
        processed_at: null,
      },
      status: 'PENDING_REVIEW',
      events: [],
    }]);
    await pending;

    expect((fixture.componentInstance as any).reviews()[0].filename).toBe('saved-invoice.pdf');
  });


  it('prioritizes exception and sample items while keeping auto-checked records available', () => {
    const component = fixture.componentInstance as any;
    component.reviews.set([
      { attempt_id: '1'.repeat(32), status: 'AUTO_CHECKED' },
      { attempt_id: '2'.repeat(32), status: 'SAMPLE_PENDING' },
      { attempt_id: '3'.repeat(32), status: 'NEEDS_REVIEW' },
      { attempt_id: '4'.repeat(32), status: 'HUMAN_VERIFIED' },
    ]);

    expect(component.visibleReviews().map((item: { status: string }) => item.status)).toEqual([
      'SAMPLE_PENDING',
      'NEEDS_REVIEW',
    ]);

    component.toggleReviewHistory();
    expect(component.visibleReviews()).toHaveLength(4);
  });

  it('sends field corrections as append-only review actions with an explicit reason', async () => {
    const component = fixture.componentInstance as any;
    const review = {
      attempt_id: 'b'.repeat(32),
      events: [],
    };
    component.setCorrectionDraft(review.attempt_id, 'document_number', 'INV-FIXED-1');

    const pending = component.submitCorrection(review, 'document_number') as Promise<void>;
    const request = http.expectOne('/api/tax/invoices/reviews/action');
    expect(request.request.method).toBe('POST');
    expect(request.request.body).toEqual({
      attempt_id: 'b'.repeat(32),
      action: 'correct',
      reason_code: 'ocr_transcription_error',
      field_name: 'document_number',
      corrected_value: 'INV-FIXED-1',
    });
    request.flush({
      source_file_id: 'a'.repeat(32),
      attempt_id: 'b'.repeat(32),
      filename: 'saved-invoice.pdf',
      content_sha256: 'c'.repeat(64),
      created_at: '2026-12-30T10:00:00+00:00',
      payload: { document_kind: 'full_tax_invoice', extraction_path: 'pdf_text', issues: [], fields: [] },
      status: 'PENDING_REVIEW',
      events: [{
        event_id: 'd'.repeat(32),
        action: 'correct',
        field_name: 'document_number',
        corrected_value: 'INV-FIXED-1',
        reason_code: 'ocr_transcription_error',
        reviewer_id: 'owner',
        created_at: '2026-12-30T10:01:00+00:00',
      }],
    });
    await pending;

    expect(component.reviews()[0].events[0].corrected_value).toBe('INV-FIXED-1');
  });

});



describe('invoice company identification', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [InvoiceFolderSettingsComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
  });

  afterEach(() => {
    TestBed.inject(HttpTestingController).verify();
  });

  it('groups OCR buyer and seller names by taxpayer ID and branch for one-time confirmation', async () => {
    const fixture = TestBed.createComponent(InvoiceFolderSettingsComponent);
    const http = TestBed.inject(HttpTestingController);
    const component = fixture.componentInstance as any;
    component.results.set([{
      filename: 'purchase.pdf', attempt_id: 'a'.repeat(32), fields: [
        { field_name: 'issuer_name', raw_value: 'Vendor Co.', normalized_value: 'Vendor Co.' },
        { field_name: 'issuer_tax_id', raw_value: '0105551234575', normalized_value: '0105551234575' },
        { field_name: 'issuer_branch', raw_value: 'สำนักงานใหญ่', normalized_value: 'สำนักงานใหญ่' },
        { field_name: 'recipient_name', raw_value: 'บริษัท ตัวอย่าง จำกัด', normalized_value: 'บริษัท ตัวอย่าง จำกัด' },
        { field_name: 'recipient_tax_id', raw_value: '0105551234567', normalized_value: '0105551234567' },
        { field_name: 'recipient_branch', raw_value: 'สำนักงานใหญ่', normalized_value: 'สำนักงานใหญ่' },
      ],
    }, {
      filename: 'sales.pdf', fields: [
        { field_name: 'issuer_name', raw_value: 'บริษัท ตัวอย่าง จำกัด', normalized_value: 'บริษัท ตัวอย่าง จำกัด' },
        { field_name: 'issuer_tax_id', raw_value: '0105551234567', normalized_value: '0105551234567' },
        { field_name: 'issuer_branch', raw_value: 'สาขา 2', normalized_value: 'สาขา 2' },
        { field_name: 'recipient_name', raw_value: 'Customer Co.', normalized_value: 'Customer Co.' },
        { field_name: 'recipient_tax_id', raw_value: '0105551234583', normalized_value: '0105551234583' },
      ],
    }]);
    const candidates = component.companyCandidates();
    expect(component.canConfirmCompanyIdentity()).toBe(false);
    expect(candidates.some((item: any) => item.tax_id === '0105551234567' && item.branch_code === '00000')).toBe(true);
    expect(candidates.some((item: any) => item.tax_id === '0105551234567' && item.branch_code === '00002')).toBe(true);
    const previewCandidate = candidates.find((item: any) => item.tax_id === '0105551234567' && item.branch_code === '00000');
    expect(previewCandidate.preview_attempt_id).toBe('a'.repeat(32));
    const originalOpen = window.open;
    let openedUrl = '';
    window.open = ((url?: string | URL) => {
      openedUrl = String(url ?? '');
      return null;
    }) as typeof window.open;
    try {
      component.openSourcePreview(previewCandidate.preview_attempt_id);
      expect(openedUrl).toBe(`/api/tax/invoices/reviews/${'a'.repeat(32)}/preview`);
    } finally {
      window.open = originalOpen;
    }
    const selected = candidates.find((item: any) => item.tax_id === '0105551234567' && item.branch_code === '00000');
    component.selectCompanyCandidate(selected.key);
    component.setCompanyNameDraft(selected.key, 'บริษัทที่แก้ไขจากเอกสารจริง จำกัด');
    const confirming = component.confirmCompanyIdentity();
    const request = http.expectOne('/api/tax/invoices/company-identity');
    expect(request.request.method).toBe('PUT');
    expect(request.request.body.tax_id).toBe('0105551234567');
    expect(request.request.body.company_name).toBe('บริษัทที่แก้ไขจากเอกสารจริง จำกัด');
    expect(request.request.body.branch_code).toBe('00000');
    request.flush(request.request.body);
    await Promise.resolve();
    const dateSettings = http.expectOne('/api/tax/invoices/date-format');
    expect(dateSettings.request.method).toBe('GET');
    dateSettings.flush({ date_order: 'auto', calendar: 'auto' });
    await confirming;
    expect(component.companyIdentity().tax_id).toBe('0105551234567');
    expect(component.classifyEntry(component.results()[0])).toBe('purchase');
    expect(component.classifyEntry(component.results()[1])).toBe('sales');
    expect(component.classificationLabel(component.results()[0])).toContain('ภาษีซื้อ');
    fixture.destroy();
  });

  it('uses raw OCR company values when normalized values are blank', () => {
    const fixture = TestBed.createComponent(InvoiceFolderSettingsComponent);
    const component = fixture.componentInstance as any;
    component.results.set([{
      filename: 'raw-company-values.pdf',
      attempt_id: '9'.repeat(32),
      fields: [
        { field_name: 'issuer_name', raw_value: 'บริษัท ตัวอย่าง จำกัด', normalized_value: '' },
        { field_name: 'issuer_tax_id', raw_value: '0105551234567', normalized_value: '' },
      ],
    }]);

    const candidate = component.companyCandidates()[0];
    expect(candidate.company_name).toBe('บริษัท ตัวอย่าง จำกัด');
    expect(candidate.tax_id).toBe('0105551234567');
    expect(component.companyExtractionSummary()).toEqual({
      nameDocuments: 1,
      taxIdDocuments: 1,
      total: 1,
    });
    fixture.destroy();
  });

  it('shows identity extraction coverage and offers a preview when no company fields were read', () => {
    const fixture = TestBed.createComponent(InvoiceFolderSettingsComponent);
    const component = fixture.componentInstance as any;
    component.results.set([{
      filename: 'unreadable-company.pdf',
      attempt_id: 'f'.repeat(32),
      fields: [{ field_name: 'document_number', raw_value: 'INV-1', normalized_value: 'INV-1' }],
    }]);

    expect(component.companyCandidates()).toHaveLength(0);
    expect(component.companyExtractionSummary()).toEqual({
      nameDocuments: 0,
      taxIdDocuments: 0,
      total: 1,
    });
    expect(component.companyPreviewEntries().map((entry: any) => entry.filename)).toEqual([
      'unreadable-company.pdf',
    ]);
    fixture.destroy();
  });
});
