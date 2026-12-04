import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { ChatApi } from './chat-api';

describe('ChatApi multi-source discovery', () => {
  let api: ChatApi;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    api = TestBed.inject(ChatApi);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('updates the live bundle switch directly without a TOTP challenge request', () => {
    api.setBundleExecutionSettings(true).subscribe((result) => {
      expect(result).toEqual({ enabled: true, available: true });
    });

    const request = http.expectOne('/api/software/install/bundles/settings');
    expect(request.request.method).toBe('PUT');
    expect(request.request.body).toEqual({ enabled: true });
    request.flush({ enabled: true, available: true });
  });

  it('posts the query and explicit Node.js intent to search-all', () => {
    api.searchSoftwareAcrossSources('  express  ', true).subscribe();

    const request = http.expectOne('/api/software/discovery/search-all');
    expect(request.request.method).toBe('POST');
    expect(request.request.body).toEqual({
      query: '  express  ',
      limit: 10,
      explicit_node_intent: true,
    });
    request.flush({
      status: 'SECONDARY_CANDIDATES',
      primary_source: 'microsoft-winget-source2',
      fallback_attempted: true,
      install_authorized: false,
      candidates: [{
        source: 'npm',
        source_id: 'express',
        name: 'express',
        version: '5.1.0',
        description: null,
        source_url: 'https://registry.npmjs.org/express',
        homepage: null,
        repository: null,
        integrity: null,
        publisher: null,
        checked_at: '2026-12-01T00:00:00Z',
        status: 'CONDITIONAL',
        limitations: ['not_install_authorized'],
      }],
      source_results: [
        { source: 'microsoft-winget-source2', status: 'NO_MATCHES' },
        { source: 'scoop', status: 'NO_MATCHES' },
        { source: 'npm', status: 'MATCHES' },
      ],
    });
  });
});
