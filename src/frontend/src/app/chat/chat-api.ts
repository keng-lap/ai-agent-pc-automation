import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export type UiLanguage = 'th' | 'en';
export interface GeminiStatus { configured: boolean; model: string; models: string[]; }
export interface DiagnosticsMode { enabled: boolean; storage_available: boolean; }
export interface DriveCapacity {
  drive: string;
  total_bytes: number;
  free_bytes: number;
  is_staging_volume: boolean;
}
export interface StorageSnapshot {
  available: boolean;
  reason: string | null;
  checked_at: string;
  drives: DriveCapacity[];
}
export interface DiagnosticsPublishStatus {
  status: 'idle' | 'running' | 'succeeded' | 'failed';
  run_id: string | null;
  reason: string | null;
  url: string | null;
  error_code: string | null;
}
export type BrowserDiagnosticCode = 'BROWSER_UNCAUGHT_ERROR' | 'BROWSER_UNHANDLED_REJECTION';
export interface GeminiTestResult { connected: boolean; model: string; }
export interface ConversationMessage { role: 'user' | 'assistant'; text: string; }
export interface ConversationHistory { messages: ConversationMessage[]; }

export interface GeminiConversationResponse {
  schema_version: '1.0';
  message: string;
  intent: 'conversation.chat' | 'system.help' | 'software.install' | 'software.install_multiple' | 'software.remove' | 'environment.prepare' | 'environment.inspect';
  status: 'completed' | 'ready' | 'needs_clarification' | 'unsupported';
  data: {
    packages: Array<{
      name: string;
      version: string;
      purpose: string;
      suggested_source: string;
      suggested_method: string;
    }>;
    environment: {
      name: string;
      purpose: string;
      development_type: string;
      framework_version: string;
    } | null;
    checks: string[];
    notes: string[];
  };
  needs_clarification: boolean;
  clarification: string | null;
}

export interface GeminiChatResponse {
  request_id: string;
  gemini_response: GeminiConversationResponse;
  gemini_raw_json: string;
  provider: 'gemini';
  model: string;
  provider_connected: true;
}

export interface SoftwareCatalogCandidate {
  package_id: string;
  name: string;
  moniker: string | null;
  latest_version: string;
}

export interface SoftwareCatalogSearchResponse {
  status: 'CATALOG_MATCHES';
  source: 'microsoft-winget-source2';
  source_version: string;
  source_sha256: string;
  checked_at: string;
  candidates: SoftwareCatalogCandidate[];
}

export type SoftwareDiscoverySource = 'microsoft-winget-source2' | 'scoop' | 'npm';

export interface WinGetDiscoveryCandidate extends SoftwareCatalogCandidate {
  source: 'microsoft-winget-source2';
}

export interface SecondaryDiscoveryCandidate {
  source: 'scoop' | 'npm';
  source_id: string;
  name: string;
  version: string;
  description: string | null;
  source_url: string;
  homepage: string | null;
  repository: string | null;
  integrity: string | null;
  publisher: string | null;
  checked_at: string;
  status: 'CONDITIONAL';
  limitations: string[];
}

export type SoftwareDiscoveryCandidate = WinGetDiscoveryCandidate | SecondaryDiscoveryCandidate;

export interface SoftwareDiscoverySourceResult {
  source: SoftwareDiscoverySource;
  status: 'MATCHES' | 'NO_MATCHES' | 'SKIPPED' | 'UNAVAILABLE';
  reason?: 'explicit_node_intent_required';
}

export interface SoftwareMultiSourceSearchResponse {
  status: 'WINGET_CANDIDATES' | 'SECONDARY_CANDIDATES' | 'NO_CANDIDATES';
  primary_source: 'microsoft-winget-source2';
  fallback_attempted: boolean;
  install_authorized: false;
  candidates: SoftwareDiscoveryCandidate[];
  source_results: SoftwareDiscoverySourceResult[];
}

export interface SoftwareInstallerCandidate {
  package_id: string;
  package_name: string;
  publisher: string;
  version: string;
  architecture: 'x86' | 'x64' | 'arm64';
  scope: 'user' | 'machine';
  installer_type: string;
  installer_url: string;
  installer_domain: string;
  installer_sha256: string;
  manifest_sha256: string;
  repository_commit: string;
  manifest_source_url: string;
  checked_at: string;
  publisher_verification: 'NOT_CHECKED' | 'VERIFIED' | 'MISMATCH' | 'UNAVAILABLE';
  official_version: string | null;
  official_release_url: string | null;
  official_asset_sha256: string | null;
  status: 'CONDITIONAL';
  limitations: string[];
}

export interface SoftwareDiscoveryResponse {
  status: 'VERSION_REQUIRED' | 'SCOPE_REQUIRED' | 'CONDITIONAL' | 'SOURCE_MISMATCH' | 'SOURCE_CHECK_UNAVAILABLE';
  package_id: string;
  available_versions: string[];
  manifest_versions: string[];
  official_versions: string[] | null;
  candidate: SoftwareInstallerCandidate | null;
  available_scopes: Array<'user' | 'machine'>;
  source: 'winget-community-repository';
}

export interface SoftwareInstallReadiness {
  platform_supported: boolean;
  authenticode_verification_available: boolean;
  installer_trust_mode: 'WINGET_MANIFEST_SHA256_AND_AUTHENTICODE_SIGNATURE_INTEGRITY';
  real_install_enabled: boolean;
  real_install_release_package_id: string | null;
  real_install_release_version: string | null;
  real_install_release_expires_at: string | null;
  package_allowlist_enabled: boolean;
  supported_package_ids: string[];
  notice: 'RELEASE_AUTHORIZATION_CREATED_AFTER_EXACT_ACTION_TOTP';
}

export interface SoftwareInstallProposalResponse {
  plan_id: string;
  evidence_id: string;
  package_id: string;
  package_name: string;
  publisher: string;
  version: string;
  architecture: 'x86' | 'x64' | 'arm64';
  scope: 'user' | 'machine';
  expires_at: string;
  notice: 'VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP';
}

export interface SoftwareApprovalChallenge {
  plan_id: string;
  challenge_id: string;
  expires_at: number;
  package_id: string;
  package_name: string;
  publisher: string;
  version: string;
  architecture: 'x86' | 'x64' | 'arm64';
  scope: 'user' | 'machine';
  installer_type: 'exe' | 'msi' | 'msix' | 'appx';
  installer_silent_switch: string | null;
  installer_url: string;
  official_release_url: string | null;
  manifest_source_url: string;
  repository_commit: string;
  installer_sha256: string;
  manifest_sha256: string;
  evidence_expires_at: string;
  approval_digest: string;
  notice: 'APPROVAL_REQUIRED_FOR_REAL_INSTALL';
}

export interface SoftwareInstallJobEvent {
  sequence: number;
  state: 'QUEUED' | 'CLAIMED' | 'RUNNING' | 'VERIFYING' | 'SUCCEEDED' | 'FAILED' | 'REBOOT_REQUIRED' | 'UNKNOWN';
  occurred_at: string;
  outcome: 'success' | 'denied';
  result_code: string | null;
}

export interface SoftwareInstallJobSummary {
  reservation_id: string;
  plan_id: string;
  package_id: string;
  package_name: string;
  version: string;
  state: 'QUEUED' | 'CLAIMED' | 'RUNNING' | 'VERIFYING' | 'SUCCEEDED' | 'FAILED' | 'REBOOT_REQUIRED' | 'UNKNOWN';
  attempts: number;
  version_number: number;
  result_code: string | null;
  lease_expires_at: string | null;
  created_at: string;
  updated_at: string;
  events: SoftwareInstallJobEvent[];
}

export interface SoftwareInstallJobListResponse {
  jobs: SoftwareInstallJobSummary[];
  checked_at: string;
}

export interface SoftwareInstallJobStatus {
  reservation_id: string;
  state: 'QUEUED' | 'CLAIMED' | 'RUNNING' | 'VERIFYING' | 'SUCCEEDED' | 'FAILED' | 'REBOOT_REQUIRED' | 'UNKNOWN';
  attempts: number;
  version: number;
  result_code: string | null;
  lease_expires_at: string | null;
}

export type BundleChildExecutionState =
  | 'NOT_STARTED' | 'QUEUED' | 'CLAIMED' | 'RUNNING' | 'VERIFYING'
  | 'SUCCEEDED' | 'FAILED' | 'UNKNOWN' | 'REBOOT_REQUIRED' | 'BLOCKED_DEPENDENCY';

export type BundleExecutionState =
  | 'APPROVED' | 'RUNNING' | 'PAUSED_REBOOT' | 'SUCCEEDED'
  | 'COMPLETED_WITH_FAILURES' | 'COMPLETED_WITH_UNKNOWN' | 'FAILED' | 'BLOCKED';

export interface BundleStatusItem {
  item_id: string;
  package_source: 'winget';
  package_id: string;
  package_name: string;
  version: string;
  architecture: 'x86' | 'x64' | 'arm64';
  scope: 'user' | 'machine';
  depends_on: string[];
  state: BundleChildExecutionState;
  result_code: string | null;
}

export interface BundleExecutionSettings {
  enabled: boolean;
  available: boolean;
}

export interface BundleApprovalChallenge {
  bundle_id: string;
  challenge_id: string;
  bundle_digest: string;
  expires_at: string;
  state: 'AWAITING_APPROVAL';
  item_count: number;
  topological_order: string[];
}

export interface BundleApprovalResult {
  bundle_id: string;
  bundle_digest: string;
  state: 'APPROVED';
  approved_at: string;
  item_count: number;
  notice: 'APPROVAL_ACCEPTED';
}

export interface BundleStatusResponse {
  bundle_id: string;
  bundle_digest: string;
  state: 'AWAITING_APPROVAL' | 'APPROVED' | 'EXPIRED' | 'REVOKED';
  execution_state: BundleExecutionState | null;
  current_item_id: string | null;
  created_at: string;
  expires_at: string;
  approved_at: string | null;
  items: BundleStatusItem[];
  topological_order: string[];
  notice: 'STATUS_ONLY_NO_DISPATCH';
}

export interface BundleExecutionEvent {
  sequence: number;
  item_id: string | null;
  event_code: 'BUNDLE_APPROVED' | 'BUNDLE_STATE_CHANGED' | 'CHILD_STATE_CHANGED';
  previous_state: string | null;
  state: string;
  result_code: string | null;
  occurred_at: string;
}

export interface BundleExecutionEventsResponse {
  bundle_id: string;
  events: BundleExecutionEvent[];
  next_after_sequence: number;
  has_more: boolean;
}

export interface SoftwareApprovalResult {
  plan_id: string;
  approved: true;
  approval_digest: string;
  package_id: string;
  version: string;
  reservation_id: string;
  execution_state: 'QUEUED';
  notice: 'APPROVED_QUEUED_NOT_YET_EXECUTED';
}


export interface SoftwareUninstallCandidate {
  candidate_id: string;
  display_name: string;
  package_id: string;
  installed_version: string | null;
  publisher: string | null;
  source: string | null;
  scope: 'user' | 'machine' | null;
  uninstall_capable: boolean;
  evidence_status: 'CONDITIONAL';
  limitations: string[];
}
export interface SoftwareUninstallInventory {
  candidates: SoftwareUninstallCandidate[];
  read_only: true;
  completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY';
  limitations: string[];
  notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED';
}
export interface SoftwareUninstallProposal {
  plan_id: string;
  plan_digest: string;
  action: 'software.uninstall';
  candidate_id: string;
  package_id: string;
  installed_version: string | null;
  source: string | null;
  scope: 'user' | 'machine' | null;
  expires_at: string;
  notice: 'PROPOSAL_ONLY_REQUIRES_SEPARATE_APPROVAL';
}
export interface SoftwareUninstallChallenge {
  plan_id: string;
  challenge_id: string;
  expires_at: number;
  package_id: string;
  installed_version: string | null;
  source: string | null;
  scope: 'user' | 'machine' | null;
  approval_digest: string;
  notice: 'EXACT_ACTION_TOTP_REQUIRED';
}
export interface SoftwareUninstallApprovalResult {
  plan_id: string;
  approved: true;
  approval_digest: string;
  package_id: string;
  version: string | null;
  reservation_id: string;
  execution_state: 'QUEUED';
  notice: 'APPROVED_QUEUED_NOT_YET_EXECUTED';
}
export interface SoftwareUninstallJob {
  reservation_id: string;
  plan_id: string;
  package_id: string;
  version: string | null;
  state: 'QUEUED' | 'CLAIMED' | 'RUNNING' | 'VERIFYING' | 'SUCCEEDED' | 'FAILED' | 'UNKNOWN';
  attempts: number;
  result_code: string | null;
  created_at: string;
  updated_at: string;
}
export interface SoftwareUninstallJobListResponse {
  jobs: SoftwareUninstallJob[];
}

export interface PlanReviewProgram {
  order: number;
  program: string;
  version: string;
  purpose: string;
  reason: string;
  source: string;
  source_verification: 'NOT_CHECKED';
  dependencies: string[];
  dependencies_verification: 'NOT_CHECKED';
  disk_space_estimate: string | null;
  impact: string;
  status: 'PLANNED' | 'NEEDS_CLARIFICATION' | 'BLOCKED' | 'UNSUPPORTED';
}

export interface PlanApprovalResponse { plan_id: string; approved: true; tool_result: { status: 'dry_run'; summary: string }; notice: 'DRY_RUN_ONLY_NO_CHANGES_MADE'; }
export interface StepUpChallenge { challenge_id: string; plan_id: string; expires_at: number; }

export interface PlanReviewResponse {
  request: string;
  interpretation: { category: string; goal: string; target: string | null };
  task_plan: {
    steps: Array<{ order: number; kind: string; title: string; detail: string }>;
    prerequisites: Array<{ id: string; order: number; title: string; reason: string; status: string }>;
  };
  dry_run_plan: {
    plan_id: string;
    tool_id: 'software.install' | 'software.remove';
    mode: 'dry_run';
    live_checks_performed: false;
    expires_at: string;
    programs: PlanReviewProgram[];
  } | null;
  tool_result: { status: 'dry_run'; summary: string } | null;
  approved: boolean;
  questions: string[];
  notice: 'DRY_RUN_ONLY_NO_CHANGES_MADE' | 'PLAN_REVIEW_ONLY_NO_EXECUTION';
  refined_from_plan_id?: string | null;
  clarification?: string | null;
}

export type JobState =
  | 'QUEUED'
  | 'STARTING'
  | 'RUNNING'
  | 'VERIFYING'
  | 'REBOOT_REQUIRED'
  | 'CANCEL_REQUESTED'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED'
  | 'UNKNOWN';

export interface JobEvent {
  sequence: number;
  occurred_at: string;
  state: JobState;
  level: 'INFO' | 'WARN' | 'ERROR';
  message: string;
}

export interface JobSummary {
  job_id: string;
  tool_id: string;
  state: JobState;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  progress_message: string | null;
  result_code: string | null;
  reboot_required: boolean;
  recent_events: JobEvent[];
}

export interface JobListResponse {
  jobs: JobSummary[];
  checked_at: string;
}

@Injectable({ providedIn: 'root' })
export class ChatApi {
  private readonly http = inject(HttpClient);

  sendMessage(message: string, language: UiLanguage, conversationId: string): Observable<GeminiChatResponse> {
    return this.http.post<GeminiChatResponse>('/api/chat', {
      conversation_id: conversationId,
      message,
      language,
    });
  }

  searchSoftwareCatalog(query: string, limit = 10): Observable<SoftwareCatalogSearchResponse> {
    return this.http.post<SoftwareCatalogSearchResponse>('/api/software/discovery/search', {
      query,
      limit,
    });
  }

  searchSoftwareAcrossSources(
    query: string,
    explicitNodeIntent: boolean,
    limit = 10,
  ): Observable<SoftwareMultiSourceSearchResponse> {
    return this.http.post<SoftwareMultiSourceSearchResponse>('/api/software/discovery/search-all', {
      query,
      limit,
      explicit_node_intent: explicitNodeIntent,
    });
  }

  discoverSoftware(
    packageId: string,
    version: string | null,
    architecture: 'x86' | 'x64' | 'arm64' = 'x64',
    scope: 'user' | 'machine' = 'user',
  ): Observable<SoftwareDiscoveryResponse> {
    return this.http.post<SoftwareDiscoveryResponse>('/api/software/discovery', {
      package_id: packageId,
      version,
      architecture,
      scope,
    });
  }

  getStorageSnapshot(): Observable<StorageSnapshot> {
    return this.http.get<StorageSnapshot>('/api/system/storage');
  }

  getSoftwareInstallReadiness(): Observable<SoftwareInstallReadiness> {
    return this.http.get<SoftwareInstallReadiness>('/api/software/install/readiness');
  }

  createSoftwareInstallProposal(
    packageId: string,
    version: string,
    architecture: 'x86' | 'x64' | 'arm64',
    scope: 'user' | 'machine',
  ): Observable<SoftwareInstallProposalResponse> {
    return this.http.post<SoftwareInstallProposalResponse>('/api/software/install/proposals', {
      package_id: packageId,
      version,
      architecture,
      scope,
    });
  }

  revokeSoftwareInstallProposal(planId: string): Observable<{ revoked: boolean; revoked_approvals: number }> {
    return this.http.post<{ revoked: boolean; revoked_approvals: number }>(
      `/api/software/install/proposals/${encodeURIComponent(planId)}/revoke`,
      {},
    );
  }

  createSoftwareApprovalChallenge(
    planId: string,
    evidenceId: string,
  ): Observable<SoftwareApprovalChallenge> {
    return this.http.post<SoftwareApprovalChallenge>(
      `/api/plans/${encodeURIComponent(planId)}/software-approval`,
      { evidence_id: evidenceId },
    );
  }

  confirmSoftwareApproval(
    planId: string,
    challengeId: string,
    totpCode: string,
  ): Observable<SoftwareApprovalResult> {
    return this.http.post<SoftwareApprovalResult>(
      `/api/plans/${encodeURIComponent(planId)}/software-approval/confirm`,
      { challenge_id: challengeId, totp_code: totpCode },
    );
  }

  getSoftwareInstallJobs(limit = 50): Observable<SoftwareInstallJobListResponse> {
    return this.http.get<SoftwareInstallJobListResponse>(
      '/api/software/install/jobs',
      { params: { limit } },
    );
  }

  getSoftwareInstallJobForPlan(planId: string): Observable<SoftwareInstallJobStatus> {
    return this.http.get<SoftwareInstallJobStatus>(
      `/api/plans/${encodeURIComponent(planId)}/software-approval/reservation`,
    );
  }

  getSoftwareInstallJobStatus(reservationId: string): Observable<SoftwareInstallJobStatus> {
    return this.http.get<SoftwareInstallJobStatus>(
      `/api/software/install/jobs/${encodeURIComponent(reservationId)}`,
    );
  }

  getBundleExecutionSettings(): Observable<BundleExecutionSettings> {
    return this.http.get<BundleExecutionSettings>('/api/software/install/bundles/settings');
  }

  setBundleExecutionSettings(enabled: boolean): Observable<BundleExecutionSettings> {
    return this.http.put<BundleExecutionSettings>(
      '/api/software/install/bundles/settings',
      { enabled },
    );
  }

  createSoftwareBundleApproval(
    items: Array<{ plan_id: string; depends_on: string[] }>,
  ): Observable<BundleApprovalChallenge> {
    return this.http.post<BundleApprovalChallenge>(
      '/api/software/install/bundles/approval',
      { items },
    );
  }

  confirmSoftwareBundleApproval(
    bundleId: string,
    challengeId: string,
    totpCode: string,
  ): Observable<BundleApprovalResult> {
    return this.http.post<BundleApprovalResult>(
      `/api/software/install/bundles/${encodeURIComponent(bundleId)}/confirm`,
      { challenge_id: challengeId, totp_code: totpCode },
    );
  }

  getSoftwareBundleStatus(bundleId: string): Observable<BundleStatusResponse> {
    return this.http.get<BundleStatusResponse>(
      `/api/software/install/bundles/${encodeURIComponent(bundleId)}`,
    );
  }

  getSoftwareBundleEvents(
    bundleId: string,
    afterSequence = 0,
    limit = 50,
  ): Observable<BundleExecutionEventsResponse> {
    return this.http.get<BundleExecutionEventsResponse>(
      `/api/software/install/bundles/${encodeURIComponent(bundleId)}/events`,
      { params: { after_sequence: afterSequence, limit } },
    );
  }


  getSoftwareUninstallInventory(): Observable<SoftwareUninstallInventory> {
    return this.http.get<SoftwareUninstallInventory>('/api/software/uninstall/inventory');
  }

  createSoftwareUninstallProposal(candidateId: string): Observable<SoftwareUninstallProposal> {
    return this.http.post<SoftwareUninstallProposal>('/api/software/uninstall/proposals', {
      candidate_id: candidateId,
    });
  }

  createSoftwareUninstallChallenge(planId: string): Observable<SoftwareUninstallChallenge> {
    return this.http.post<SoftwareUninstallChallenge>(
      `/api/software/uninstall/proposals/${encodeURIComponent(planId)}/approval`, {},
    );
  }

  confirmSoftwareUninstall(
    planId: string, challengeId: string, totpCode: string,
  ): Observable<SoftwareUninstallApprovalResult> {
    return this.http.post<SoftwareUninstallApprovalResult>(
      `/api/software/uninstall/proposals/${encodeURIComponent(planId)}/approval/confirm`,
      { challenge_id: challengeId, totp_code: totpCode },
    );
  }

  getSoftwareUninstallJobs(limit = 50): Observable<SoftwareUninstallJobListResponse> {
    return this.http.get<SoftwareUninstallJobListResponse>(
      '/api/software/uninstall/jobs',
      { params: { limit } },
    );
  }

  getSoftwareUninstallJob(planId: string): Observable<SoftwareUninstallJob> {
    return this.http.get<SoftwareUninstallJob>(
      `/api/software/uninstall/proposals/${encodeURIComponent(planId)}/job`,
    );
  }

  createPlan(request: string, language: UiLanguage): Observable<PlanReviewResponse> {
    return this.http.post<PlanReviewResponse>('/api/plans', { request, language });
  }

  getPlan(planId: string): Observable<PlanReviewResponse['dry_run_plan']> {
    return this.http.get<PlanReviewResponse['dry_run_plan']>(`/api/plans/${encodeURIComponent(planId)}`);
  }

  createPlanStepUpChallenge(planId: string): Observable<StepUpChallenge> {
    return this.http.post<StepUpChallenge>(
      `/api/plans/${encodeURIComponent(planId)}/step-up`,
      {},
    );
  }

  approvePlan(planId: string, challengeId: string, totpCode: string): Observable<PlanApprovalResponse> {
    return this.http.post<PlanApprovalResponse>(
      `/api/plans/${encodeURIComponent(planId)}/approve`,
      { challenge_id: challengeId, totp_code: totpCode },
    );
  }

  refinePlan(
    planId: string,
    request: string,
    clarification: string,
    language: UiLanguage,
  ): Observable<PlanReviewResponse> {
    return this.http.post<PlanReviewResponse>(
      `/api/plans/${encodeURIComponent(planId)}/refine`,
      { request, clarification, language },
    );
  }

  getJobs(limit = 25): Observable<JobListResponse> {
    return this.http.get<JobListResponse>('/api/jobs', { params: { limit } });
  }

  getConversation(conversationId: string): Observable<ConversationHistory> {
    return this.http.get<ConversationHistory>(`/api/chat/${encodeURIComponent(conversationId)}`);
  }

  clearConversation(conversationId: string): Observable<void> {
    return this.http.delete<void>(`/api/chat/${encodeURIComponent(conversationId)}`, { body: {} });
  }

  getGeminiStatus(): Observable<GeminiStatus> {
    return this.http.get<GeminiStatus>('/api/settings/gemini');
  }

  saveGeminiKey(apiKey: string, model: string): Observable<GeminiStatus> {
    const payload: { api_key?: string; model: string } = { model };
    if (apiKey.trim()) payload.api_key = apiKey.trim();
    return this.http.put<GeminiStatus>('/api/settings/gemini', payload);
  }

  testGeminiConnection(model: string, apiKey: string): Observable<GeminiTestResult> {
    const payload: { model: string; api_key?: string } = { model };
    if (apiKey.trim()) payload.api_key = apiKey.trim();
    return this.http.post<GeminiTestResult>('/api/settings/gemini/test', payload);
  }

  recordBrowserDiagnostic(
    eventCode: BrowserDiagnosticCode,
    errorType?: string,
    stack?: string,
  ): Observable<{ recorded: boolean }> {
    return this.http.post<{ recorded: boolean }>('/api/diagnostics/browser-events', {
      event_code: eventCode,
      component: 'browser',
      error_type: errorType,
      stack,
    });
  }

  getDiagnosticsMode(): Observable<DiagnosticsMode> {
    return this.http.get<DiagnosticsMode>('/api/diagnostics');
  }

  setDiagnosticsMode(enabled: boolean): Observable<DiagnosticsMode> {
    return this.http.put<DiagnosticsMode>('/api/diagnostics', { enabled });
  }

  publishDiagnostics(): Observable<DiagnosticsPublishStatus> {
    return this.http.post<DiagnosticsPublishStatus>('/api/diagnostics/publish', {});
  }

  retryDiagnosticsPublish(): Observable<DiagnosticsPublishStatus> {
    return this.http.post<DiagnosticsPublishStatus>('/api/diagnostics/publish/retry', {});
  }

  getDiagnosticsPublishStatus(): Observable<DiagnosticsPublishStatus> {
    return this.http.get<DiagnosticsPublishStatus>('/api/diagnostics/publish/status');
  }

  getAuthSession(): Observable<AuthSession> {
    return this.http.get<AuthSession>('/api/auth/session');
  }

  startGoogleLogin(): Observable<GoogleLoginStart> {
    return this.http.get<GoogleLoginStart>('/api/auth/google/start');
  }

  beginAuthenticatorEnrollment(): Observable<AuthenticatorEnrollment> {
    return this.http.post<AuthenticatorEnrollment>('/api/authenticator/enrollment', {});
  }

  confirmAuthenticatorEnrollment(enrollmentId: string, code: string): Observable<{ enrolled: boolean }> {
    return this.http.post<{ enrolled: boolean }>('/api/authenticator/enrollment/confirm', {
      enrollment_id: enrollmentId,
      code,
    });
  }

  logout(): Observable<{ logged_out: boolean }> {
    return this.http.post<{ logged_out: boolean }>('/api/auth/logout', {});
  }
}

export interface AuthSession {
  enabled: boolean;
  authenticated: boolean;
  authenticator_enrolled: boolean;
  authenticator_storage_available?: boolean;
}

export interface GoogleLoginStart {
  authorization_url: string;
}

export interface AuthenticatorEnrollment {
  enrollment_id: string;
  qr_data_uri: string;
  expires_at: number;
}
