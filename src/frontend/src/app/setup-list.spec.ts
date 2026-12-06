import { ComponentFixture, TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatApi, SoftwareDiscoveryResponse, SoftwareMultiSourceSearchResponse } from './chat/chat-api';
import { SetupListComponent } from './setup-list';

const proposal = { name: 'DBeaver', version: 'latest', purpose: 'Database tools', suggested_source: 'Vendor', suggested_method: 'WinGet' };
const wingetSearch: SoftwareMultiSourceSearchResponse = {
  status: 'WINGET_CANDIDATES',
  primary_source: 'microsoft-winget-source2',
  fallback_attempted: false,
  install_authorized: false,
  candidates: [{ source: 'microsoft-winget-source2', package_id: 'DBeaver.DBeaver.Community', name: 'DBeaver Community', moniker: 'dbeaver', latest_version: '26.2.5' }],
  source_results: [{ source: 'microsoft-winget-source2', status: 'MATCHES' }],
};
const versionResponse: SoftwareDiscoveryResponse = {
  status: 'VERSION_REQUIRED',
  package_id: 'DBeaver.DBeaver.Community',
  available_versions: ['26.2.5', '25.3.0'],
  manifest_versions: ['26.2.5', '25.3.0'],
  official_versions: ['26.2.5'],
  candidate: null,
  available_scopes: ['user', 'machine'],
  source: 'winget-community-repository',
};
const resolvedResponse: SoftwareDiscoveryResponse = {
  status: 'CONDITIONAL',
  package_id: 'DBeaver.DBeaver.Community',
  available_versions: ['26.2.5', '25.3.0'],
  manifest_versions: ['26.2.5', '25.3.0'],
  official_versions: ['26.2.5'],
  candidate: {
    package_id: 'DBeaver.DBeaver.Community',
    package_name: 'DBeaver Community',
    publisher: 'DBeaver Corp',
    version: '26.2.5',
    architecture: 'x64',
    scope: 'user',
    installer_type: 'exe',
    installer_url: 'https://example.invalid/installer.exe',
    installer_domain: 'example.invalid',
    installer_sha256: 'a'.repeat(64),
    manifest_sha256: 'b'.repeat(64),
    repository_commit: 'c'.repeat(40),
    manifest_source_url: 'https://example.invalid/manifest',
    checked_at: '2026-12-03T00:00:00Z',
    publisher_verification: 'VERIFIED',
    official_version: '26.2.5',
    official_release_url: 'https://example.invalid/release',
    official_asset_sha256: 'a'.repeat(64),
    status: 'CONDITIONAL',
    limitations: [],
  },
  available_scopes: ['user', 'machine'],
  source: 'winget-community-repository',
};

describe('SetupListComponent', () => {
  let fixture: ComponentFixture<SetupListComponent>;
  let api: {
    searchSoftwareAcrossSources: ReturnType<typeof vi.fn>;
    discoverSoftware: ReturnType<typeof vi.fn>;
    createSoftwareInstallProposal: ReturnType<typeof vi.fn>;
    createSoftwareBundleApproval: ReturnType<typeof vi.fn>;
    confirmSoftwareBundleApproval: ReturnType<typeof vi.fn>;
    revokeSoftwareInstallProposal: ReturnType<typeof vi.fn>;
    getSoftwareBundleStatus: ReturnType<typeof vi.fn>;
    getSoftwareBundleEvents: ReturnType<typeof vi.fn>;
    getStorageSnapshot: ReturnType<typeof vi.fn>;
  };

  beforeEach(async () => {
    api = {
      getStorageSnapshot: vi.fn().mockReturnValue(of({
        available: true, reason: null, checked_at: '2026-12-06T00:00:00Z',
        drives: [
          { drive: 'C:', total_bytes: 256 * 1024 ** 3, free_bytes: 85 * 1024 ** 3, is_staging_volume: true },
          { drive: 'D:', total_bytes: 500 * 1024 ** 3, free_bytes: 4 * 1024 ** 3, is_staging_volume: false },
        ],
      })),
      searchSoftwareAcrossSources: vi.fn().mockReturnValue(of(wingetSearch)),
      discoverSoftware: vi.fn().mockReturnValue(of(versionResponse)),
      createSoftwareInstallProposal: vi.fn()
        .mockReturnValueOnce(of({ plan_id: '1'.repeat(32), evidence_id: 'a'.repeat(32), package_id: 'DBeaver.DBeaver.Community', package_name: 'DBeaver Community', publisher: 'DBeaver Corp', version: '26.2.5', architecture: 'x64', scope: 'user', expires_at: '2026-12-03T01:00:00Z', notice: 'VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP' }))
        .mockReturnValueOnce(of({ plan_id: '2'.repeat(32), evidence_id: 'b'.repeat(32), package_id: 'DBeaver.DBeaver.Community', package_name: 'DBeaver Community', publisher: 'DBeaver Corp', version: '26.2.5', architecture: 'x64', scope: 'user', expires_at: '2026-12-03T01:00:00Z', notice: 'VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP' })),
      createSoftwareBundleApproval: vi.fn().mockReturnValue(of({
        bundle_id: '3'.repeat(32), challenge_id: '4'.repeat(32), bundle_digest: 'd'.repeat(64),
        expires_at: '2026-12-03T01:00:00Z', state: 'AWAITING_APPROVAL', item_count: 2,
        topological_order: ['5'.repeat(32), '6'.repeat(32)],
      })),
      confirmSoftwareBundleApproval: vi.fn().mockReturnValue(of({
        bundle_id: '3'.repeat(32), bundle_digest: 'd'.repeat(64), state: 'APPROVED',
        approved_at: '2026-12-03T00:01:00Z', item_count: 2, notice: 'APPROVAL_ACCEPTED',
      })),
      revokeSoftwareInstallProposal: vi.fn().mockReturnValue(of({ revoked: true, revoked_approvals: 0 })),
      getSoftwareBundleStatus: vi.fn().mockReturnValue(of({
        bundle_id: '3'.repeat(32), bundle_digest: 'd'.repeat(64), state: 'AWAITING_APPROVAL',
        execution_state: null, current_item_id: null, created_at: '2026-12-03T00:00:00Z',
        expires_at: '2026-12-03T01:00:00Z', approved_at: '2026-12-03T00:01:00Z',
        items: [], topological_order: [], notice: 'STATUS_ONLY_NO_DISPATCH',
      })),
      getSoftwareBundleEvents: vi.fn().mockReturnValue(of({
        bundle_id: '3'.repeat(32), events: [], next_after_sequence: 0, has_more: false,
      })),
    };
    await TestBed.configureTestingModule({
      imports: [SetupListComponent],
      providers: [{ provide: ChatApi, useValue: api }],
    }).compileComponents();
    fixture = TestBed.createComponent(SetupListComponent);
    fixture.componentInstance.proposals = [proposal, { ...proposal, name: 'VS Code' }];
    fixture.detectChanges();
  });

  afterEach(() => TestBed.resetTestingModule());

  it('shows live free/total capacity and identifies the staging volume', () => {
    expect(fixture.nativeElement.textContent).toContain('C:');
    expect(fixture.nativeElement.textContent).toContain('85.0 GB');
    expect(fixture.nativeElement.textContent).toContain('256.0 GB');
    expect(fixture.nativeElement.textContent).toContain('ไดรฟ์เก็บไฟล์ติดตั้ง');
    expect(fixture.nativeElement.textContent).toContain('ขนาดดาวน์โหลด');
  });

  it('refreshes storage before creating any install proposals', () => {
    const component = fixture.componentInstance as any;
    component.rows.set([
      { key: 1, proposal, status: 'RESOLVED', secondaryCandidates: [], versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user', result: resolvedResponse, dependsOn: [] },
      { key: 2, proposal: { ...proposal, name: 'VS Code' }, status: 'RESOLVED', secondaryCandidates: [], versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user', result: resolvedResponse, dependsOn: [] },
    ]);
    component.reviewList();
    component.createBundleApproval();
    expect(api.getStorageSnapshot).toHaveBeenCalledTimes(2);
    expect(api.createSoftwareInstallProposal).toHaveBeenCalledTimes(2);
  });

  it('does not create install proposals when the pre-approval storage check fails', () => {
    const component = fixture.componentInstance as any;
    component.rows.set([
      { key: 1, proposal, status: 'RESOLVED', secondaryCandidates: [], versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user', result: resolvedResponse, dependsOn: [] },
      { key: 2, proposal: { ...proposal, name: 'VS Code' }, status: 'RESOLVED', secondaryCandidates: [], versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user', result: resolvedResponse, dependsOn: [] },
    ]);
    component.reviewList();
    api.getStorageSnapshot.mockReturnValueOnce(of({
      available: true, reason: null, checked_at: '2026-12-06T00:00:00Z', drives: [],
    })).mockReturnValueOnce(throwError(() => new Error('storage unavailable')));
    component.createBundleApproval();
    expect(api.createSoftwareInstallProposal).not.toHaveBeenCalled();
    expect(component.approvalError()).toContain('อ่านพื้นที่ไดรฟ์ไม่ได้');
  });

  it('keeps successful independent proposals and excludes failed items and their dependents', () => {
    const component = fixture.componentInstance as any;
    const resolvedRow = (key: number, name: string, dependsOn: number[] = []) => ({
      key, proposal: { ...proposal, name }, status: 'RESOLVED', secondaryCandidates: [],
      versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user',
      result: resolvedResponse, dependsOn,
    });
    api.createSoftwareInstallProposal.mockReset()
      .mockReturnValueOnce(throwError(() => new Error('synthetic proposal failure')))
      .mockReturnValueOnce(of({ plan_id: '2'.repeat(32), evidence_id: 'b'.repeat(32), package_id: 'DBeaver.DBeaver.Community', package_name: 'DBeaver Community', publisher: 'DBeaver Corp', version: '26.2.5', architecture: 'x64', scope: 'user', expires_at: '2026-12-03T01:00:00Z', notice: 'VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP' }))
      .mockReturnValueOnce(of({ plan_id: '3'.repeat(32), evidence_id: 'c'.repeat(32), package_id: 'DBeaver.DBeaver.Community', package_name: 'DBeaver Community', publisher: 'DBeaver Corp', version: '26.2.5', architecture: 'x64', scope: 'user', expires_at: '2026-12-03T01:00:00Z', notice: 'VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP' }));
    api.createSoftwareBundleApproval.mockReturnValueOnce(of({
      bundle_id: '3'.repeat(32), challenge_id: '4'.repeat(32), bundle_digest: 'd'.repeat(64),
      expires_at: '2026-12-03T01:00:00Z', state: 'AWAITING_APPROVAL', item_count: 1,
      topological_order: ['6'.repeat(32)],
    }));
    component.rows.set([
      resolvedRow(1, 'Failed prerequisite'),
      resolvedRow(2, 'Dependent item', [1]),
      resolvedRow(3, 'Independent item'),
    ]);
    component.reviewList();
    component.createBundleApproval();

    expect(api.createSoftwareInstallProposal).toHaveBeenCalledTimes(3);
    expect(api.createSoftwareBundleApproval).toHaveBeenCalledTimes(1);
    expect(api.createSoftwareBundleApproval).toHaveBeenCalledWith([
      { plan_id: '3'.repeat(32), depends_on: [] },
    ]);
    expect(api.revokeSoftwareInstallProposal).toHaveBeenCalledWith('2'.repeat(32));
    expect(api.revokeSoftwareInstallProposal).not.toHaveBeenCalledWith('3'.repeat(32));
    expect(component.approvalChallenge()?.item_count).toBe(1);
    expect(component.rows()[0].status).toBe('BLOCKED');
    expect(component.rows()[1].status).toBe('BLOCKED');
    expect(component.approvalNotice()).toContain('พร้อมอนุมัติ');
    expect(component.locked()).toBe(true);
  });

  it('unlocks the list only after the backend confirms that the challenge expired', () => {
    const component = fixture.componentInstance as any;
    const resolvedRow = (key: number, name: string) => ({
      key, proposal: { ...proposal, name }, status: 'RESOLVED', secondaryCandidates: [],
      versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user',
      result: resolvedResponse, dependsOn: [],
    });
    component.rows.set([resolvedRow(1, 'DBeaver'), resolvedRow(2, 'VS Code')]);
    component.reviewList();
    component.createBundleApproval();
    component.setTotpCode('123456');
    api.confirmSoftwareBundleApproval.mockReturnValueOnce(throwError(() => new Error('expired challenge')));
    api.getSoftwareBundleStatus.mockReturnValueOnce(of({
      bundle_id: '3'.repeat(32), bundle_digest: 'd'.repeat(64), state: 'EXPIRED',
      execution_state: null, current_item_id: null, created_at: '2026-12-03T00:00:00Z',
      expires_at: '2026-12-03T01:00:00Z', approved_at: null, items: [{}, {}],
      topological_order: [], notice: 'STATUS_ONLY_NO_DISPATCH',
    }));

    component.confirmBundleApproval();

    expect(api.getSoftwareBundleStatus).toHaveBeenCalledWith('3'.repeat(32));
    expect(component.approvalChallenge()).toBeNull();
    expect(component.locked()).toBe(false);
    expect(component.reviewedRevision()).toBe(-1);
    expect(api.revokeSoftwareInstallProposal).toHaveBeenCalledWith('1'.repeat(32));
    expect(api.revokeSoftwareInstallProposal).toHaveBeenCalledWith('2'.repeat(32));
  });

  it('keeps the list locked when bundle status cannot be verified after confirmation failure', () => {
    const component = fixture.componentInstance as any;
    const resolvedRow = (key: number, name: string) => ({
      key, proposal: { ...proposal, name }, status: 'RESOLVED', secondaryCandidates: [],
      versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user',
      result: resolvedResponse, dependsOn: [],
    });
    component.rows.set([resolvedRow(1, 'DBeaver'), resolvedRow(2, 'VS Code')]);
    component.reviewList();
    component.createBundleApproval();
    component.setTotpCode('123456');
    api.confirmSoftwareBundleApproval.mockReturnValueOnce(throwError(() => new Error('uncertain confirmation')));
    api.getSoftwareBundleStatus.mockReturnValueOnce(throwError(() => new Error('status unavailable')));

    component.confirmBundleApproval();

    expect(component.approvalChallenge()?.bundle_id).toBe('3'.repeat(32));
    expect(component.locked()).toBe(true);
    expect(component.reviewedRevision()).toBe(component.revision());
    expect(component.approvalError()).toContain('ตรวจสอบสถานะชุดไม่ได้');
  });

  it('creates one immutable bundle challenge and confirms one TOTP for all resolved programs', () => {
    const component = fixture.componentInstance as any;
    const resolvedRow = (key: number, name: string, dependsOn: number[] = []) => ({
      key,
      proposal: { ...proposal, name },
      status: 'RESOLVED',
      secondaryCandidates: [],
      versions: ['26.2.5'],
      selectedVersion: '26.2.5',
      architecture: 'x64',
      scope: 'user',
      result: resolvedResponse,
      dependsOn,
    });
    component.rows.set([resolvedRow(1, 'DBeaver'), resolvedRow(2, 'VS Code', [1])]);
    component.reviewList();
    fixture.detectChanges();

    (fixture.nativeElement.querySelector('.approve-bundle') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(api.createSoftwareInstallProposal).toHaveBeenCalledTimes(2);
    expect(api.createSoftwareBundleApproval).toHaveBeenCalledTimes(1);
    expect(api.createSoftwareBundleApproval).toHaveBeenCalledWith([
      { plan_id: '1'.repeat(32), depends_on: [] },
      { plan_id: '2'.repeat(32), depends_on: ['1'.repeat(32)] },
    ]);
    expect(fixture.nativeElement.querySelector('.approval-panel')).not.toBeNull();
    expect(fixture.nativeElement.querySelector('app-bundle-monitor')).not.toBeNull();

    const totp = fixture.nativeElement.querySelector('.approval-panel input') as HTMLInputElement;
    totp.value = '123456';
    totp.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    (fixture.nativeElement.querySelector('.approval-panel button') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(api.confirmSoftwareBundleApproval).toHaveBeenCalledTimes(1);
    expect(api.confirmSoftwareBundleApproval).toHaveBeenCalledWith('3'.repeat(32), '4'.repeat(32), '123456');
    expect('confirmSoftwareApproval' in api).toBe(false);
    expect(component.activeBundleId()).toBe('3'.repeat(32));
    expect(fixture.nativeElement.querySelector('app-bundle-monitor')).not.toBeNull();
  });

  it('clears the submitted TOTP and keeps the same bundle visible when confirmation is uncertain', () => {
    const component = fixture.componentInstance as any;
    const resolvedRow = (key: number, name: string) => ({
      key, proposal: { ...proposal, name }, status: 'RESOLVED', secondaryCandidates: [],
      versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user',
      result: resolvedResponse, dependsOn: [],
    });
    component.rows.set([resolvedRow(1, 'DBeaver'), resolvedRow(2, 'VS Code')]);
    component.reviewList();
    component.createBundleApproval();
    component.setTotpCode('123456');
    api.confirmSoftwareBundleApproval.mockReturnValueOnce(throwError(() => new Error('synthetic uncertain confirmation')));
    component.confirmBundleApproval();

    expect(component.totpCode()).toBe('');
    expect(component.approvalChallenge()?.bundle_id).toBe('3'.repeat(32));
    expect(component.activeBundleId()).toBeNull();
    expect(api.createSoftwareBundleApproval).toHaveBeenCalledTimes(1);
  });

  it('rejects dependency cycles before creating child proposals', () => {
    const component = fixture.componentInstance as any;
    const resolvedRow = (key: number, name: string, dependsOn: number[]) => ({
      key, proposal: { ...proposal, name }, status: 'RESOLVED', secondaryCandidates: [],
      versions: ['26.2.5'], selectedVersion: '26.2.5', architecture: 'x64', scope: 'user',
      result: resolvedResponse, dependsOn,
    });
    component.rows.set([resolvedRow(1, 'DBeaver', [2]), resolvedRow(2, 'VS Code', [1])]);
    component.reviewList();
    expect(component.reviewedRevision()).toBe(-1);
    expect(component.listError()).toContain('วงจร');
  });

  it('keeps proposals inert until the user starts discovery', () => {
    expect(api.searchSoftwareAcrossSources).not.toHaveBeenCalled();
    expect(fixture.nativeElement.querySelectorAll('.setup-row').length).toBe(2);
    expect(fixture.nativeElement.textContent).toContain('BUNDLE APPROVAL');
  });

  it('requires explicit WinGet candidate and version selection before showing resolved metadata', () => {
    const discover = fixture.nativeElement.querySelector('.setup-row button') as HTMLButtonElement;
    discover.click();
    fixture.detectChanges();
    expect(api.searchSoftwareAcrossSources).toHaveBeenCalledWith('DBeaver', false);

    (fixture.nativeElement.querySelector('.candidate') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(api.discoverSoftware).toHaveBeenCalledWith('DBeaver.DBeaver.Community', null, 'x64', 'user');

    const version = fixture.nativeElement.querySelector('.selectors select') as HTMLSelectElement;
    version.value = '26.2.5';
    version.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    api.discoverSoftware.mockReturnValueOnce(of(resolvedResponse));
    (fixture.nativeElement.querySelector('.selectors button') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(api.discoverSoftware).toHaveBeenLastCalledWith('DBeaver.DBeaver.Community', '26.2.5', 'x64', 'user');
    expect(fixture.nativeElement.textContent).toContain('DBeaver Corp');
    expect(fixture.nativeElement.textContent).toContain('VERIFIED');
  });

  it('keeps Scoop and npm candidates informational and never calls exact discovery for them', () => {
    const secondary: SoftwareMultiSourceSearchResponse = {
      status: 'SECONDARY_CANDIDATES',
      primary_source: 'microsoft-winget-source2',
      fallback_attempted: true,
      install_authorized: false,
      candidates: [{
        source: 'npm', source_id: 'typescript', name: 'TypeScript', version: '5.8.0',
        description: null, source_url: 'https://registry.npmjs.org/typescript',
        homepage: null, repository: null, integrity: null, publisher: null,
        checked_at: '2026-12-03T00:00:00Z', status: 'CONDITIONAL', limitations: ['not_installable'],
      }],
      source_results: [
        { source: 'microsoft-winget-source2', status: 'NO_MATCHES' },
        { source: 'scoop', status: 'NO_MATCHES' },
        { source: 'npm', status: 'MATCHES' },
      ],
    };
    api.searchSoftwareAcrossSources.mockReturnValueOnce(of(secondary));
    (fixture.nativeElement.querySelector('.setup-row button') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('ข้อมูลประกอบเท่านั้น');
    expect(api.discoverSoftware).not.toHaveBeenCalled();
  });
});
