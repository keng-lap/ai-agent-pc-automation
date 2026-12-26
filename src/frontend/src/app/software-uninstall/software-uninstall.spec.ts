import { ComponentFixture, TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatApi, SoftwareUninstallJob } from '../chat/chat-api';
import { SoftwareUninstallComponent } from './software-uninstall';

describe('SoftwareUninstallComponent verification status', () => {
  let fixture: ComponentFixture<SoftwareUninstallComponent>;
  let api: { getSoftwareUninstallInventory: ReturnType<typeof vi.fn> };

  beforeEach(async () => {
    TestBed.resetTestingModule();
    api = {
      getSoftwareUninstallInventory: vi.fn().mockReturnValue(of({
        candidates: [],
        read_only: true,
        completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY',
        limitations: [],
        notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED',
      })),
    };
    await TestBed.configureTestingModule({
      imports: [SoftwareUninstallComponent],
      providers: [{ provide: ChatApi, useValue: api }],
    }).compileComponents();
    fixture = TestBed.createComponent(SoftwareUninstallComponent);
    fixture.componentInstance.language = 'th';
    fixture.detectChanges();
  });

  afterEach(() => TestBed.resetTestingModule());

  it('explains that VERIFYING waits for another read-only inventory check without uninstalling again', () => {
    const job: SoftwareUninstallJob = {
      reservation_id: 'a'.repeat(32),
      plan_id: 'b'.repeat(32),
      package_id: 'Example.Editor',
      version: '2.4.1',
      state: 'VERIFYING',
      attempts: 1,
      result_code: null,
      created_at: '2026-12-03T00:00:00Z',
      updated_at: '2026-12-03T00:00:02Z',
    };
    const component = fixture.componentInstance as unknown as {
      job: { set: (value: SoftwareUninstallJob) => void };
    };
    component.job.set(job);
    fixture.detectChanges();

    const view = fixture.nativeElement as HTMLElement;
    expect(view.textContent).toContain('กำลังรอการตรวจสอบอีกครั้ง');
    expect(view.textContent).toContain('ตรวจสอบแบบอ่านอย่างเดียว');
    expect(view.textContent).toContain('ไม่ส่งคำสั่งถอนซ้ำ');
  });
});
