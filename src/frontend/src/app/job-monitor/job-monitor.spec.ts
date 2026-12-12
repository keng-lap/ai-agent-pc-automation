import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { JobMonitorComponent } from './job-monitor';

describe('JobMonitorComponent', () => {
  let fixture: ComponentFixture<JobMonitorComponent>;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [JobMonitorComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(JobMonitorComponent);
    fixture.detectChanges();
  });

  afterEach(() => {
    fixture.destroy();
    http.verify();
  });

  it('renders backend job state and bounded event data without mock records', async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    const installRequest = http.expectOne('/api/software/install/jobs?limit=50');
    expect(installRequest.request.method).toBe('GET');
    installRequest.flush({
      checked_at: '2026-11-13T09:45:00Z',
      jobs: [{
        reservation_id: 'a'.repeat(32),
        plan_id: 'b'.repeat(32),
        package_id: 'DBeaver.DBeaver.Community',
        package_name: 'DBeaver Community Edition',
        version: '26.2.5',
        state: 'RUNNING',
        attempts: 1,
        version_number: 3,
        result_code: null,
        lease_expires_at: '2026-11-13T09:46:00Z',
        created_at: '2026-11-13T09:40:00Z',
        updated_at: '2026-11-13T09:42:00Z',
        events: [{
          sequence: 1,
          state: 'QUEUED',
          occurred_at: '2026-11-13T09:40:00Z',
          outcome: 'success',
          result_code: null,
        }],
      }],
    });
    const uninstallRequest = http.expectOne('/api/software/uninstall/jobs?limit=50');
    uninstallRequest.flush({ jobs: [] });
    const request = http.expectOne((req) => req.url === '/api/jobs' && req.params.get('limit') === '25');
    expect(request.request.method).toBe('GET');
    request.flush({
      checked_at: '2026-11-13T09:45:00Z',
      jobs: [{
        job_id: 'job-123',
        tool_id: 'software.install',
        state: 'RUNNING',
        created_at: '2026-11-13T09:40:00Z',
        started_at: '2026-11-13T09:40:02Z',
        finished_at: null,
        progress_message: 'กำลังติดตั้งแพ็กเกจที่ได้รับอนุมัติ',
        result_code: null,
        reboot_required: false,
        recent_events: [{
          sequence: 3,
          occurred_at: '2026-11-13T09:42:00Z',
          state: 'RUNNING',
          level: 'INFO',
          message: 'Process started inside containment',
        }],
      }],
    });
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('job-123');
    expect(fixture.nativeElement.textContent).toContain('DBeaver Community Edition 26.2.5');
    expect(fixture.nativeElement.textContent).toContain('กำลังติดตั้ง');
    expect(fixture.nativeElement.textContent).toContain('กำลังทำงาน');
    expect(fixture.nativeElement.textContent).toContain('Process started inside containment');
    expect(fixture.nativeElement.textContent).not.toContain('RUN-2026-0118');
    expect(fixture.nativeElement.textContent).not.toContain('ข้อมูลจำลอง');
  });

  it('renders the lifecycle status badge separately from the result code', async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    const installRequest = http.expectOne('/api/software/install/jobs?limit=50');
    installRequest.flush({
      checked_at: '2026-12-07T10:00:00Z',
      jobs: [{
        reservation_id: 'c'.repeat(32),
        plan_id: 'd'.repeat(32),
        package_id: 'Postman.Postman',
        package_name: 'Postman',
        version: '12.40.0',
        state: 'FAILED',
        attempts: 1,
        version_number: 1,
        result_code: 'INVALID_APPROVED_PAYLOAD',
        lease_expires_at: null,
        created_at: '2026-12-07T09:50:00Z',
        updated_at: '2026-12-07T09:55:00Z',
        events: [],
      }],
    });
    const uninstallRequest = http.expectOne('/api/software/uninstall/jobs?limit=50');
    uninstallRequest.flush({ jobs: [] });
    const request = http.expectOne((req) => req.url === '/api/jobs' && req.params.get('limit') === '25');
    request.flush({ checked_at: '2026-12-07T10:00:00Z', jobs: [] });
    fixture.detectChanges();

    const item = fixture.nativeElement.querySelector('.jm-install-item') as HTMLElement;
    expect(item.querySelector('.status')?.textContent).toContain('ติดตั้งไม่สำเร็จ');
    expect(item.querySelector('.jm-result-code code')?.textContent).toBe('INVALID_APPROVED_PAYLOAD');
    expect(item.querySelector('.status')?.textContent).not.toContain('INVALID_APPROVED_PAYLOAD');
  });


  it('shows approved Power BI uninstall jobs and their terminal status', async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    const installRequest = http.expectOne('/api/software/install/jobs?limit=50');
    installRequest.flush({ checked_at: '2026-12-10T10:00:00Z', jobs: [] });
    const uninstallRequest = http.expectOne('/api/software/uninstall/jobs?limit=50');
    expect(uninstallRequest.request.method).toBe('GET');
    uninstallRequest.flush({
      jobs: [{
        reservation_id: 'e'.repeat(32),
        plan_id: 'f'.repeat(32),
        package_id: 'Microsoft.PowerBI',
        version: '2.153.1204.0',
        state: 'SUCCEEDED',
        attempts: 1,
        result_code: null,
        created_at: '2026-12-10T09:50:00Z',
        updated_at: '2026-12-10T09:55:00Z',
      }],
    });
    const request = http.expectOne((req) => req.url === '/api/jobs' && req.params.get('limit') === '25');
    request.flush({ checked_at: '2026-12-10T10:00:00Z', jobs: [] });
    fixture.detectChanges();

    const item = fixture.nativeElement.querySelector('.jm-uninstall-item') as HTMLElement;
    expect(item).not.toBeNull();
    expect(item.textContent).toContain('Microsoft.PowerBI');
    expect(item.textContent).toContain('2.153.1204.0');
    expect(item.querySelector('.status')?.textContent).toContain('ถอนการติดตั้งสำเร็จ');
    expect(item.textContent).toContain('Plan: ' + 'f'.repeat(32));
  });

  it('shows an unavailable state instead of fabricated jobs when the API fails', async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    const installRequest = http.expectOne('/api/software/install/jobs?limit=50');
    installRequest.flush({ checked_at: '2026-11-13T09:45:00Z', jobs: [] });
    const uninstallRequest = http.expectOne('/api/software/uninstall/jobs?limit=50');
    uninstallRequest.flush({ jobs: [] });
    const request = http.expectOne('/api/jobs?limit=25');
    request.flush({}, { status: 503, statusText: 'Service Unavailable' });
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('ยังเชื่อมต่อ Backend ไม่ได้');
    expect(fixture.nativeElement.textContent).not.toContain('RUN-2026-0118');
    expect(fixture.nativeElement.querySelector('.jm-overview')).toBeNull();
    const installHistory = fixture.nativeElement.querySelector('details.jm-install-history') as HTMLDetailsElement;
    expect(installHistory).not.toBeNull();
    expect(installHistory.open).toBe(false);
    expect(installHistory.querySelector('.jm-install-summary')?.textContent).toContain('งานติดตั้ง WinGet');
  });
});
