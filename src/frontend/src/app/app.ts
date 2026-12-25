import { DOCUMENT } from '@angular/common';
import { AfterViewChecked, Component, DestroyRef, ElementRef, ViewChild, computed, effect, inject, signal } from '@angular/core';
import { catchError, defer, exhaustMap, filter, finalize, of, take, takeUntil, takeWhile, timeout, TimeoutError, timer, switchMap } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  AuthSession,
  BrowserDiagnosticCode,
  DiagnosticsMode,
  DiagnosticsPublishStatus,
  ChatApi,
  ConversationHistory,
  GeminiChatResponse,
  PlanReviewResponse,
  SoftwareApprovalChallenge,
  SoftwareApprovalResult,
  SecondaryDiscoveryCandidate,
  SoftwareDiscoveryCandidate,
  SoftwareCatalogSearchResponse,
  SoftwareDiscoveryResponse,
  SoftwareInstallJobStatus,
  SoftwareInstallJobSummary,
  SoftwareInstallProposalResponse,
  SoftwareInstallReadiness,
  SoftwareMultiSourceSearchResponse,
  UiLanguage,
} from './chat/chat-api';
import { GeminiSettingsComponent } from './gemini-settings';
import { BundleExecutionSettingsComponent } from './bundle-execution-settings';
import { SetupListComponent } from './setup-list';
import { WorkflowBuilderComponent } from './workflow-builder/workflow-builder';
import { JobMonitorComponent } from './job-monitor/job-monitor';
import { SoftwareUninstallComponent } from './software-uninstall/software-uninstall';
import { InvoiceFolderSettingsComponent } from './invoice-folder-settings';
import { RuntimeDiagnosticsState } from './runtime-diagnostics.state';

type EntryKind = 'user' | 'agent' | 'error';
type ErrorCode = 'MSG-03' | 'MSG-04' | 'MSG-05' | 'MSG-06' | 'MSG-07' | 'MSG-08' | 'MSG-09' | 'MSG-10' | 'MSG-11' | 'MSG-12' | 'MSG-13' | 'MSG-14' | 'MSG-15' | 'MSG-16' | 'MSG-17' | 'MSG-18' | 'MSG-19' | 'MSG-20' | 'MSG-21' | 'MSG-22' | 'MSG-23';

interface SoftwareDiscoveryUiState {
  query: string;
  status: 'searching' | 'matches' | 'not_found' | 'checking_versions' | 'version_required' | 'scope_required' | 'verifying_manifest' | 'conditional' | 'source_mismatch' | 'source_check_unavailable' | 'error';
  catalog?: SoftwareCatalogSearchResponse;
  multiSource?: SoftwareMultiSourceSearchResponse;
  selectedSecondaryCandidate?: SecondaryDiscoveryCandidate;
  packageId?: string;
  result?: SoftwareDiscoveryResponse;
  readiness?: SoftwareInstallReadiness;
  readinessChecking?: boolean;
  readinessError?: string;
  proposal?: SoftwareInstallProposalResponse;
  proposalStatus?: 'preparing' | 'ready' | 'challenge' | 'queued' | 'error';
  proposalError?: string;
  approvalChallenge?: SoftwareApprovalChallenge;
  totpCode?: string;
  reservationId?: string;
  reservationRecoveryPending?: boolean;
  jobStatus?: SoftwareInstallJobStatus;
  jobStatusChecking?: boolean;
  jobStatusError?: string;
  error?: string;
}

interface ChatEntry {
  id: number;
  kind: EntryKind;
  text: string;
  requestId?: string;
  geminiRawJson?: string;
  geminiResponse?: GeminiChatResponse['gemini_response'];
  discovery?: SoftwareDiscoveryUiState;
  errorCode?: ErrorCode;
  diagnosticType?: string;
  diagnosticStage?: string;
  diagnosticTrace?: string;
  review?: PlanReviewResponse;
  planError?: boolean;
  clarificationDraft?: string;
  refineError?: boolean;
  approvalError?: boolean;
  approvalStage?: 'challenge' | 'dry_run' | null;
  stepUpChallengeId?: string;
  totpCode?: string;
  stepUpError?: boolean;
}

const LANGUAGE_STORAGE_KEY = 'ai-agent-pc-automation.language';
const THEME_STORAGE_KEY = 'ai-agent-pc-automation.theme';
const SIDEBAR_COLLAPSED_STORAGE_KEY = 'ai-agent-pc-automation.sidebar-collapsed';
type ThemePreference = 'system' | 'light' | 'dark';
const CONVERSATION_STORAGE_KEY = 'ai-agent-pc-automation.conversation-id';
const CHAT_SESSION_STORAGE_KEY = 'ai-agent-pc-automation.chat-session';
const MAX_MESSAGE_LENGTH = 2000;
const REQUEST_TIMEOUT_MS = 60_000;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isWinGetDiscoveryCandidate(value: unknown): value is Extract<SoftwareDiscoveryCandidate, { source: 'microsoft-winget-source2' }> {
  return isRecord(value)
    && value['source'] === 'microsoft-winget-source2'
    && typeof value['package_id'] === 'string'
    && value['package_id'].length <= 256
    && typeof value['name'] === 'string'
    && value['name'].length <= 256
    && (typeof value['moniker'] === 'string' || value['moniker'] === null)
    && typeof value['latest_version'] === 'string'
    && value['latest_version'].length <= 128;
}

function isSecondaryDiscoveryCandidate(value: unknown): value is SecondaryDiscoveryCandidate {
  if (
    !isRecord(value)
    || (value['source'] !== 'scoop' && value['source'] !== 'npm')
    || typeof value['source_id'] !== 'string'
    || value['source_id'].length < 1
    || value['source_id'].length > 256
    || typeof value['name'] !== 'string'
    || value['name'].length < 1
    || value['name'].length > 256
    || typeof value['version'] !== 'string'
    || value['version'].length < 1
    || value['version'].length > 128
    || !(value['description'] === null || (typeof value['description'] === 'string' && value['description'].length <= 1024))
    || typeof value['source_url'] !== 'string'
    || value['source_url'].length > 512
    || !(value['homepage'] === null || (typeof value['homepage'] === 'string' && value['homepage'].length <= 512))
    || !(value['repository'] === null || (typeof value['repository'] === 'string' && value['repository'].length <= 512))
    || !(value['integrity'] === null || (typeof value['integrity'] === 'string' && value['integrity'].length <= 256))
    || !(value['publisher'] === null || (typeof value['publisher'] === 'string' && value['publisher'].length <= 256))
    || typeof value['checked_at'] !== 'string'
    || value['checked_at'].length > 64
    || value['status'] !== 'CONDITIONAL'
    || !Array.isArray(value['limitations'])
    || value['limitations'].length > 20
    || !value['limitations'].every((item) => typeof item === 'string' && item.length <= 128)
  ) return false;

  try {
    const url = new URL(value['source_url']);
    if (url.protocol !== 'https:' || url.username || url.password) return false;
    return value['source'] === 'scoop'
      ? url.hostname === 'github.com'
        && url.pathname.startsWith('/ScoopInstaller/Main/blob/master/')
      : url.hostname === 'registry.npmjs.org' && url.pathname.length > 1;
  } catch {
    return false;
  }
}

function isSoftwareMultiSourceSearchResponse(value: unknown): value is SoftwareMultiSourceSearchResponse {
  if (
    !isRecord(value)
    || !['WINGET_CANDIDATES', 'SECONDARY_CANDIDATES', 'NO_CANDIDATES'].includes(String(value['status']))
    || value['primary_source'] !== 'microsoft-winget-source2'
    || typeof value['fallback_attempted'] !== 'boolean'
    || value['install_authorized'] !== false
    || !Array.isArray(value['candidates'])
    || value['candidates'].length > 10
    || !Array.isArray(value['source_results'])
    || value['source_results'].length > 3
    || !value['source_results'].every((item) => isRecord(item)
      && ['microsoft-winget-source2', 'scoop', 'npm'].includes(String(item['source']))
      && ['MATCHES', 'NO_MATCHES', 'SKIPPED', 'UNAVAILABLE'].includes(String(item['status']))
      && (item['reason'] === undefined || item['reason'] === 'explicit_node_intent_required')
      && Object.keys(item).every((key) => ['source', 'status', 'reason'].includes(key)))
  ) return false;

  const candidates = value['candidates'];
  const sourceResults = value['source_results'] as SoftwareMultiSourceSearchResponse['source_results'];
  const resultSources = sourceResults.map((result) => result.source);
  if (new Set(resultSources).size !== resultSources.length) return false;
  const primaryResult = sourceResults.find((result) => result.source === 'microsoft-winget-source2');
  if (!primaryResult) return false;

  if (value['status'] === 'WINGET_CANDIDATES') {
    return value['fallback_attempted'] === false
      && sourceResults.length === 1
      && primaryResult.status === 'MATCHES'
      && candidates.length > 0
      && candidates.every(isWinGetDiscoveryCandidate);
  }
  if (value['status'] === 'SECONDARY_CANDIDATES') {
    return value['fallback_attempted'] === true
      && primaryResult.status === 'NO_MATCHES'
      && sourceResults.some((result) => result.source === 'scoop')
      && sourceResults.some((result) => result.source === 'npm')
      && candidates.length > 0
      && candidates.every((candidate) => isSecondaryDiscoveryCandidate(candidate)
        && sourceResults.some((result) => result.source === candidate.source && result.status === 'MATCHES'));
  }
  return value['fallback_attempted'] === true
    && primaryResult.status === 'NO_MATCHES'
    && sourceResults.some((result) => result.source === 'scoop')
    && sourceResults.some((result) => result.source === 'npm')
    && candidates.length === 0;
}

function isExplicitNodePackageIntent(message: string): boolean {
  return /\bnpm\b|\bnode\.js\b|\bnode\s+(?:package|tool|library|module|dependency)\b/i.test(message);
}

function isSoftwareDiscoveryResponse(value: unknown): value is SoftwareDiscoveryResponse {
  if (
    !isRecord(value)
    || !['VERSION_REQUIRED', 'SCOPE_REQUIRED', 'CONDITIONAL', 'SOURCE_MISMATCH', 'SOURCE_CHECK_UNAVAILABLE'].includes(String(value['status']))
    || value['source'] !== 'winget-community-repository'
    || typeof value['package_id'] !== 'string'
    || !Array.isArray(value['available_versions'])
    || !value['available_versions'].every((version) => typeof version === 'string')
    || !Array.isArray(value['manifest_versions'])
    || !value['manifest_versions'].every((version) => typeof version === 'string')
    || !(value['official_versions'] === null
      || (Array.isArray(value['official_versions'])
        && value['official_versions'].every((version) => typeof version === 'string')))
    || !Array.isArray(value['available_scopes'])
    || !value['available_scopes'].every((scope) => scope === 'user' || scope === 'machine')
  ) return false;
  if (value['status'] === 'VERSION_REQUIRED' || value['status'] === 'SCOPE_REQUIRED') {
    return value['candidate'] === null;
  }
  const candidate = value['candidate'];
  return isRecord(candidate)
    && candidate['status'] === 'CONDITIONAL'
    && candidate['package_id'] === value['package_id']
    && typeof candidate['package_name'] === 'string'
    && typeof candidate['publisher'] === 'string'
    && typeof candidate['version'] === 'string'
    && ['x86', 'x64', 'arm64'].includes(String(candidate['architecture']))
    && (candidate['scope'] === 'user' || candidate['scope'] === 'machine')
    && typeof candidate['installer_type'] === 'string'
    && typeof candidate['installer_url'] === 'string'
    && candidate['installer_url'].startsWith('https://')
    && typeof candidate['installer_domain'] === 'string'
    && typeof candidate['installer_sha256'] === 'string'
    && /^[0-9a-f]{64}$/i.test(candidate['installer_sha256'])
    && typeof candidate['manifest_sha256'] === 'string'
    && /^[0-9a-f]{64}$/i.test(candidate['manifest_sha256'])
    && typeof candidate['repository_commit'] === 'string'
    && /^[0-9a-f]{40}$/.test(candidate['repository_commit'])
    && typeof candidate['manifest_source_url'] === 'string'
    && candidate['manifest_source_url'].startsWith('https://github.com/microsoft/winget-pkgs/')
    && typeof candidate['checked_at'] === 'string'
    && ['NOT_CHECKED', 'VERIFIED', 'MISMATCH', 'UNAVAILABLE'].includes(String(candidate['publisher_verification']))
    && (typeof candidate['official_version'] === 'string' || candidate['official_version'] === null)
    && (typeof candidate['official_release_url'] === 'string' || candidate['official_release_url'] === null)
    && (candidate['official_release_url'] === null || candidate['official_release_url'].startsWith('https://'))
    && (typeof candidate['official_asset_sha256'] === 'string' || candidate['official_asset_sha256'] === null)
    && (candidate['official_asset_sha256'] === null || /^[0-9a-f]{64}$/i.test(candidate['official_asset_sha256']))
    && Array.isArray(candidate['limitations'])
    && candidate['limitations'].every((item) => typeof item === 'string');
}

function isSoftwareInstallReadiness(value: unknown): value is SoftwareInstallReadiness {
  return isRecord(value)
    && typeof value['platform_supported'] === 'boolean'
    && typeof value['authenticode_verification_available'] === 'boolean'
    && value['installer_trust_mode'] === 'WINGET_MANIFEST_SHA256_AND_AUTHENTICODE_SIGNATURE_INTEGRITY'
    && typeof value['real_install_enabled'] === 'boolean'
    && (value['real_install_release_package_id'] === null || typeof value['real_install_release_package_id'] === 'string')
    && (value['real_install_release_version'] === null || typeof value['real_install_release_version'] === 'string')
    && (value['real_install_release_expires_at'] === null || typeof value['real_install_release_expires_at'] === 'string')
    && typeof value['package_allowlist_enabled'] === 'boolean'
    && Array.isArray(value['supported_package_ids'])
    && value['supported_package_ids'].every((item) => typeof item === 'string')
    && value['notice'] === 'RELEASE_AUTHORIZATION_CREATED_AFTER_EXACT_ACTION_TOTP';
}

function isSoftwareInstallProposalResponse(value: unknown): value is SoftwareInstallProposalResponse {
  return isRecord(value)
    && typeof value['plan_id'] === 'string'
    && /^[0-9a-f]{32}$/.test(value['plan_id'])
    && typeof value['evidence_id'] === 'string'
    && /^[0-9a-f]{32}$/.test(value['evidence_id'])
    && typeof value['package_id'] === 'string'
    && typeof value['package_name'] === 'string'
    && typeof value['publisher'] === 'string'
    && typeof value['version'] === 'string'
    && ['x86', 'x64', 'arm64'].includes(String(value['architecture']))
    && (value['scope'] === 'user' || value['scope'] === 'machine')
    && typeof value['expires_at'] === 'string'
    && value['notice'] === 'VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP';
}

function isSoftwareApprovalChallenge(value: unknown): value is SoftwareApprovalChallenge {
  return isRecord(value)
    && typeof value['plan_id'] === 'string'
    && /^[0-9a-f]{32}$/.test(value['plan_id'])
    && typeof value['challenge_id'] === 'string'
    && /^[0-9a-f]{32}$/.test(value['challenge_id'])
    && typeof value['package_id'] === 'string'
    && typeof value['version'] === 'string'
    && (value['scope'] === 'user' || value['scope'] === 'machine')
    && (value['installer_silent_switch'] === null || typeof value['installer_silent_switch'] === 'string')
    && typeof value['installer_url'] === 'string'
    && typeof value['installer_sha256'] === 'string'
    && typeof value['manifest_source_url'] === 'string'
    && typeof value['approval_digest'] === 'string'
    && /^[0-9a-f]{64}$/.test(value['approval_digest'])
    && value['notice'] === 'APPROVAL_REQUIRED_FOR_REAL_INSTALL';
}

function isSoftwareInstallJobStatus(value: unknown): value is SoftwareInstallJobStatus {
  return isRecord(value)
    && typeof value['reservation_id'] === 'string'
    && (/^[0-9a-f]{32}$/.test(value['reservation_id']) || UUID_PATTERN.test(value['reservation_id']))
    && ['QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING', 'SUCCEEDED', 'FAILED', 'REBOOT_REQUIRED', 'UNKNOWN'].includes(String(value['state']))
    && Number.isInteger(value['attempts'])
    && Number.isInteger(value['version'])
    && (value['result_code'] === null || typeof value['result_code'] === 'string')
    && (value['lease_expires_at'] === null || typeof value['lease_expires_at'] === 'string');
}

function isSoftwareApprovalResult(value: unknown): value is SoftwareApprovalResult {
  return isRecord(value)
    && value['approved'] === true
    && typeof value['plan_id'] === 'string'
    && typeof value['approval_digest'] === 'string'
    && typeof value['package_id'] === 'string'
    && typeof value['version'] === 'string'
    && typeof value['reservation_id'] === 'string'
    && value['execution_state'] === 'QUEUED'
    && value['notice'] === 'APPROVED_QUEUED_NOT_YET_EXECUTED';
}

function isPlanReviewResponse(value: unknown): value is PlanReviewResponse {
  if (!isRecord(value) || typeof value['request'] !== 'string') return false;
  const interpretation = value['interpretation'];
  const taskPlan = value['task_plan'];
  if (
    !isRecord(interpretation)
    || typeof interpretation['category'] !== 'string'
    || typeof interpretation['goal'] !== 'string'
    || !(typeof interpretation['target'] === 'string' || interpretation['target'] === null)
    || !isRecord(taskPlan)
    || !Array.isArray(taskPlan['steps'])
    || !taskPlan['steps'].every((step) => (
      isRecord(step)
      && typeof step['order'] === 'number'
      && typeof step['title'] === 'string'
      && typeof step['detail'] === 'string'
    ))
    || !Array.isArray(taskPlan['prerequisites'])
    || !taskPlan['prerequisites'].every((prerequisite) => (
      isRecord(prerequisite)
      && typeof prerequisite['id'] === 'string'
      && typeof prerequisite['order'] === 'number'
      && typeof prerequisite['title'] === 'string'
      && typeof prerequisite['reason'] === 'string'
      && typeof prerequisite['status'] === 'string'
    ))
    || !Array.isArray(value['questions'])
    || !value['questions'].every((question) => typeof question === 'string')
    || !['DRY_RUN_ONLY_NO_CHANGES_MADE', 'PLAN_REVIEW_ONLY_NO_EXECUTION'].includes(String(value['notice']))
    || typeof value['approved'] !== 'boolean'
  ) return false;

  const dryRunPlan = value['dry_run_plan'];
  if (dryRunPlan !== null) {
    if (
      !isRecord(dryRunPlan)
      || typeof dryRunPlan['plan_id'] !== 'string'
      || !['software.install', 'software.remove'].includes(String(dryRunPlan['tool_id']))
      || dryRunPlan['mode'] !== 'dry_run'
      || dryRunPlan['live_checks_performed'] !== false
      || typeof dryRunPlan['expires_at'] !== 'string'
      || !Array.isArray(dryRunPlan['programs'])
      || dryRunPlan['programs'].length < 1
    ) return false;

    const validStatuses = ['PLANNED', 'NEEDS_CLARIFICATION', 'BLOCKED', 'UNSUPPORTED'];
    if (!dryRunPlan['programs'].every((program) => (
      isRecord(program)
      && Number.isInteger(program['order'])
      && typeof program['program'] === 'string'
      && program['program'].trim().length > 0
      && typeof program['version'] === 'string'
      && typeof program['purpose'] === 'string'
      && typeof program['reason'] === 'string'
      && typeof program['source'] === 'string'
      && program['source_verification'] === 'NOT_CHECKED'
      && Array.isArray(program['dependencies'])
      && program['dependencies_verification'] === 'NOT_CHECKED'
      && (typeof program['disk_space_estimate'] === 'string' || program['disk_space_estimate'] === null)
      && program['dependencies'].every((dependency) => typeof dependency === 'string')
      && typeof program['impact'] === 'string'
      && typeof program['status'] === 'string'
      && validStatuses.includes(program['status'])
    ))) return false;
  }

  const toolResult = value['tool_result'];
  if (toolResult !== null && (
    !isRecord(toolResult)
    || toolResult['status'] !== 'dry_run'
    || typeof toolResult['summary'] !== 'string'
  )) return false;

  return true;
}

const MESSAGES: Record<UiLanguage, Record<ErrorCode, string>> = {
  th: {
    'MSG-03': 'เชื่อมต่อ Backend ไม่ได้ โปรดตรวจสอบว่า Backend ทำงานอยู่ (scripts\\dev.ps1).',
    'MSG-04': 'ไม่รับข้อความนี้ ข้อความต้องมีความยาว 1 ถึง 2000 อักขระ',
    'MSG-05': 'Backend ปฏิเสธคำขอ (ไม่ผ่านการตรวจสอบความปลอดภัย)',
    'MSG-06': 'Backend พบข้อผิดพลาดภายใน โปรดลองอีกครั้ง',
    'MSG-07': 'Agent ไม่ตอบกลับภายในเวลาที่กำหนด โปรดลองอีกครั้ง',
    'MSG-08': 'Backend ส่งคำตอบในรูปแบบที่ไม่คาดคิด',
    'MSG-09': 'ข้อความมีขนาดใหญ่เกินไป',
    'MSG-10': 'เกิดข้อผิดพลาดที่ไม่คาดคิด (HTTP {status})',
    'MSG-11': 'กรุณาตั้งค่า Gemini API Key ก่อนเริ่มสนทนา',
    'MSG-12': 'Gemini ปฏิเสธ API Key หรือไม่มีสิทธิ์ใช้ API นี้ ตรวจสอบ Key และการตั้งค่าโปรเจกต์',
    'MSG-13': 'โควตา Gemini เต็มหรือเกินขีดจำกัด โปรดตรวจสอบ Quota และ Billing',
    'MSG-14': 'ไม่พบโมเดล Gemini ที่กำหนด โปรดตรวจสอบชื่อโมเดลหรือสิทธิ์ใช้งาน',
    'MSG-15': 'บริการ Gemini ขัดข้องชั่วคราว โปรดลองใหม่ภายหลัง',
    'MSG-16': 'Gemini ปฏิเสธคำขอ โปรดตรวจสอบการตั้งค่า API และลองใหม่',
    'MSG-17': 'Gemini ตอบกลับด้วยข้อผิดพลาดที่ยังระบุสาเหตุไม่ได้ โปรดลองใหม่',
    'MSG-18': 'Gemini ติดต่อไม่ได้ โปรดตรวจสอบอินเทอร์เน็ตหรือ Firewall',
    'MSG-19': 'คำขอไปยัง Gemini หมดเวลา โปรดลองใหม่',
    'MSG-20': 'Gemini ส่งคำตอบที่อ่านไม่ได้กลับมา',
    'MSG-21': 'Gemini ไม่ได้ส่งข้อความตอบกลับ อาจถูกกรองหรือไม่มีข้อความ',
    'MSG-22': 'Gemini SDK พยายามใช้ Google Cloud credentials แต่ไม่พบ token โปรดปิดการตั้งค่า Vertex AI ใน Environment',
    'MSG-23': 'Gemini SDK เกิดข้อผิดพลาดภายใน โปรดส่งชนิดข้อผิดพลาดให้ผู้ดูแล',
  },
  en: {
    'MSG-03': 'Cannot reach the backend. Check that it is running (scripts\\dev.ps1).',
    'MSG-04': 'The message was not accepted. Messages must be 1 to 2000 characters.',
    'MSG-05': 'The backend rejected the request (security check).',
    'MSG-06': 'The backend reported an internal error. Please try again.',
    'MSG-07': 'The Agent did not respond in time. Please try again.',
    'MSG-08': 'The backend sent an unexpected response.',
    'MSG-09': 'The message is too large.',
    'MSG-10': 'Unexpected error (HTTP {status}).',
    'MSG-11': 'Please configure your Gemini API key before chatting.',
    'MSG-12': 'Gemini rejected the API key or access. Check the key and project settings.',
    'MSG-13': 'Gemini quota is exhausted or exceeded. Check your quota and billing.',
    'MSG-14': 'The configured Gemini model is unavailable. Check the model name or access.',
    'MSG-15': 'Gemini is temporarily unavailable. Please try again later.',
    'MSG-16': 'Gemini rejected the request. Check the API configuration and try again.',
    'MSG-17': 'Gemini returned an unclassified error. Please try again.',
    'MSG-18': 'Could not reach Gemini. Check your internet connection or firewall.',
    'MSG-19': 'The request to Gemini timed out. Please try again.',
    'MSG-20': 'Gemini returned a response that could not be read.',
    'MSG-21': 'Gemini returned no text. The response may have been filtered or empty.',
    'MSG-22': 'The Gemini SDK tried to use Google Cloud credentials but found no token. Disable the Vertex AI environment setting.',
    'MSG-23': 'The Gemini SDK encountered an internal error. Share the error type with the maintainer.',
  },
};

function readStoredLanguage(): UiLanguage {
  try {
    if (typeof window === 'undefined') return 'th';
    const saved = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
    return saved === 'en' || saved === 'th' ? saved : 'th';
  } catch {
    return 'th';
  }
}

function readStoredThemePreference(): ThemePreference {
  try {
    if (typeof window === 'undefined') return 'dark';
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    return saved === 'system' || saved === 'light' || saved === 'dark' ? saved : 'dark';
  } catch {
    return 'dark';
  }
}

function readStoredSidebarCollapsed(): boolean {
  try {
    return typeof window !== 'undefined' && window.localStorage.getItem(SIDEBAR_COLLAPSED_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

function readStoredConversationId(): string | null {
  try {
    if (typeof window === 'undefined') return null;
    const saved = window.sessionStorage.getItem(CONVERSATION_STORAGE_KEY);
    if (!saved) return null;
    if (UUID_PATTERN.test(saved)) return saved;
    window.sessionStorage.removeItem(CONVERSATION_STORAGE_KEY);
  } catch {
    return null;
  }
  return null;
}

function writeStoredConversationId(conversationId: string): void {
  try {
    if (typeof window !== 'undefined') {
      window.sessionStorage.setItem(CONVERSATION_STORAGE_KEY, conversationId);
    }
  } catch {
    // Keep the conversation usable when browser storage is blocked or unavailable.
  }
}

@Component({
  selector: 'app-root',
  imports: [GeminiSettingsComponent, BundleExecutionSettingsComponent, SetupListComponent, WorkflowBuilderComponent, JobMonitorComponent, SoftwareUninstallComponent, InvoiceFolderSettingsComponent],
  styleUrls: ['./app.css', './dry-run-flow.css', './software-discovery.css'],
  templateUrl: './app.html',
})
export class App implements AfterViewChecked {
  private readonly document = inject(DOCUMENT);
  private readonly chatApi = inject(ChatApi);
  private readonly diagnosticsState = inject(RuntimeDiagnosticsState);
  private readonly destroyRef = inject(DestroyRef);
  private nextEntryId = 0;

  @ViewChild('messageLog') private messageLog?: ElementRef<HTMLElement>;

  protected readonly title = 'AI Agent PC Automation';
  protected readonly activeView = signal<'chat' | 'workflow' | 'jobs' | 'uninstall' | 'settings' | 'invoices'>('chat');
  protected readonly isSidebarCollapsed = signal(readStoredSidebarCollapsed());
  protected readonly isMobileNavOpen = signal(false);
  protected readonly language = signal<UiLanguage>(readStoredLanguage());
  protected readonly themePreference = signal<ThemePreference>(readStoredThemePreference());
  private readonly systemPrefersDark = signal(false);
  protected readonly isDarkTheme = computed(() => this.themePreference() === 'dark'
    || (this.themePreference() === 'system' && this.systemPrefersDark()));
  protected readonly draft = signal('');
  protected readonly entries = signal<ChatEntry[]>([]);
  protected readonly installJobs = signal<SoftwareInstallJobSummary[]>([]);
  protected readonly installJobStatusUnavailable = signal(false);
  protected readonly recentInstallJobs = computed(() => this.installJobs().slice(0, 3));
  protected readonly recentInstallSummary = computed(() => {
    const jobs = this.recentInstallJobs();
    return {
      failed: jobs.filter((job) => job.state === 'FAILED').length,
      succeeded: jobs.filter((job) => job.state === 'SUCCEEDED').length,
      active: jobs.filter((job) => ['QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING', 'REBOOT_REQUIRED'].includes(job.state)).length,
    };
  });
  protected readonly pending = signal(false);
  protected readonly planning = signal(false);
  protected readonly restoring = signal(false);
  protected readonly clearing = signal(false);
  protected readonly conversationNotice = signal('');
  protected readonly copiedHash = signal<string | null>(null);
  protected readonly copyHashError = signal(false);
  private readonly conversationId = signal('');
  protected readonly diagnosticsEnabled = signal(false);
  protected readonly diagnosticsBusy = signal(false);
  protected readonly diagnosticsStorageAvailable = signal(false);
  protected readonly diagnosticsError = signal('');
  protected readonly diagnosticsPublishStatus = signal<'idle' | 'running' | 'succeeded' | 'failed'>('idle');
  protected readonly diagnosticsPublishMessage = signal('');
  protected readonly diagnosticsPublishUrl = signal('');
  protected readonly diagnosticsPublishBusy = signal(false);
  protected readonly diagnosticsBannerDismissed = signal(false);
  protected readonly authReady = signal(false);
  protected readonly authEnabled = signal(false);
  protected readonly authenticated = signal(false);
  protected readonly authenticatorEnrolled = signal(false);
  protected readonly authenticatorStorageAvailable = signal(true);
  protected readonly authBusy = signal(false);
  protected readonly authError = signal('');
  protected readonly enrollmentId = signal('');
  protected readonly qrDataUri = signal('');
  protected readonly authCode = signal('');

  constructor() {
    // Keep the latest safe chat snapshot durable throughout the session, not only on menu clicks.
    // App is the application root; this effect lives for the app lifetime and only mirrors UI state to storage.
    effect(() => {
      this.entries();
      this.persistChatSession();
    });
    this.document.documentElement.lang = this.language();
    const browserWindow = this.document.defaultView;
    const colorScheme = typeof browserWindow?.matchMedia === 'function'
      ? browserWindow.matchMedia('(prefers-color-scheme: dark)')
      : undefined;
    this.systemPrefersDark.set(colorScheme?.matches ?? false);
    this.applyTheme();
    const onColorSchemeChange = (event: MediaQueryListEvent) => {
      this.systemPrefersDark.set(event.matches);
      if (this.themePreference() === 'system') this.applyTheme();
    };
    colorScheme?.addEventListener('change', onColorSchemeChange);
    this.destroyRef.onDestroy(() => colorScheme?.removeEventListener('change', onColorSchemeChange));
    browserWindow?.addEventListener('error', (event: ErrorEvent) => this.reportBrowserDiagnostic('BROWSER_UNCAUGHT_ERROR', event.error));
    browserWindow?.addEventListener('unhandledrejection', (event: PromiseRejectionEvent) => this.reportBrowserDiagnostic('BROWSER_UNHANDLED_REJECTION', event.reason));
    this.refreshAuthSession();
    let installJobListChecked = false;
    timer(0, 5000)
      .pipe(
        filter(() => this.authReady() && this.authenticated()
          && (!installJobListChecked || this.hasActiveSoftwareInstallJobs())),
        exhaustMap(() => this.chatApi.getSoftwareInstallJobs(50).pipe(catchError(() => of(null)))),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((response) => {
        installJobListChecked = response !== null;
        if (response === null) {
          this.installJobStatusUnavailable.set(true);
          return;
        }
        this.installJobs.set(response.jobs);
        this.installJobStatusUnavailable.set(false);
      });
    const storedConversationId = readStoredConversationId();
    const conversationId = storedConversationId ?? globalThis.crypto.randomUUID();
    this.conversationId.set(conversationId);
    const restoredSession = this.restoreChatSession();
    if (storedConversationId) {
      this.restoreConversation(conversationId, restoredSession);
    } else {
      writeStoredConversationId(conversationId);
    }
  }

  ngAfterViewChecked(): void {
    const log = this.messageLog?.nativeElement;
    if (log) log.scrollTop = log.scrollHeight;
  }


  private reportBrowserDiagnostic(eventCode: BrowserDiagnosticCode, error: unknown): void {
    if (!this.diagnosticsState.enabled) return;
    const errorType = error instanceof Error && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(error.name)
      ? error.name
      : undefined;
    const stack = error instanceof Error && typeof error.stack === 'string'
      ? error.stack.split('\n').slice(1, 9)
        .map((frame) => frame.match(/:(\d+):(\d+)\)?$/))
        .filter((match): match is RegExpMatchArray => match !== null)
        .map((match) => `${match[1]}:${match[2]}`)
        .join('|')
        .slice(0, 1024)
      : undefined;
    defer(() => this.chatApi.recordBrowserDiagnostic(eventCode, errorType, stack))
      .pipe(take(1))
      .subscribe({ error: () => undefined });
  }

  protected refreshDiagnosticsMode(): void {
    defer(() => this.chatApi.getDiagnosticsMode())
      .pipe(timeout({ first: 10_000 }), take(1))
      .subscribe({
        next: (mode: DiagnosticsMode) => {
          this.diagnosticsStorageAvailable.set(mode.storage_available);
          this.diagnosticsEnabled.set(mode.enabled);
          this.diagnosticsState.setEnabled(mode.enabled);
          if (!mode.storage_available) {
            this.diagnosticsError.set(this.language() === 'th'
              ? 'พื้นที่จัดเก็บ Diagnostics ไม่พร้อมใช้งาน'
              : 'Diagnostics storage is unavailable.');
          }
        },
        error: () => this.diagnosticsError.set(
          this.language() === 'th' ? 'อ่านสถานะ Diagnostics ไม่สำเร็จ' : 'Could not read diagnostics status.',
        ),
      });
  }

  protected dismissDiagnosticsBanner(): void {
    if (this.diagnosticsPublishBusy()) return;
    this.diagnosticsBannerDismissed.set(true);
  }

  protected toggleDiagnostics(): void {
    if (this.diagnosticsBusy() || !this.diagnosticsStorageAvailable()) return;
    this.diagnosticsBannerDismissed.set(false);
    const nextValue = !this.diagnosticsEnabled();
    this.diagnosticsBusy.set(true);
    this.diagnosticsError.set('');
    defer(() => this.chatApi.setDiagnosticsMode(nextValue))
      .pipe(
        timeout({ first: 10_000 }),
        take(1),
        finalize(() => this.diagnosticsBusy.set(false)),
      )
      .subscribe({
        next: (mode: DiagnosticsMode) => {
          this.diagnosticsStorageAvailable.set(mode.storage_available);
          this.diagnosticsEnabled.set(mode.enabled);
          this.diagnosticsState.setEnabled(mode.enabled);
          if (!mode.enabled) this.publishDiagnostics();
        },
        error: () => this.diagnosticsError.set(
          this.language() === 'th' ? 'เปลี่ยนโหมด Diagnostics ไม่สำเร็จ' : 'Could not change diagnostics mode.',
        ),
      });
  }

  protected publishDiagnostics(): void {
    if (this.diagnosticsPublishBusy()) return;
    this.diagnosticsBannerDismissed.set(false);
    this.diagnosticsPublishBusy.set(true);
    this.diagnosticsPublishStatus.set('running');
    this.diagnosticsPublishMessage.set(this.language() === 'th'
      ? 'กำลังส่ง Log ไปยัง GitHub...'
      : 'Publishing logs to GitHub...');
    this.diagnosticsPublishUrl.set('');
    defer(() => this.diagnosticsPublishStatus() === 'failed'
      ? this.chatApi.retryDiagnosticsPublish()
      : this.chatApi.publishDiagnostics())
      .pipe(take(1))
      .subscribe({
        next: (status) => {
          this.applyDiagnosticsPublishStatus(status);
          if (status.status === 'running') this.pollDiagnosticsPublish();
          else this.diagnosticsPublishBusy.set(false);
        },
        error: () => {
          this.diagnosticsPublishStatus.set('failed');
          this.diagnosticsPublishMessage.set(this.language() === 'th'
            ? 'เริ่มส่ง Log ไม่สำเร็จ สามารถกด Retry ได้'
            : 'Could not start log publishing. You can retry.');
          this.diagnosticsPublishBusy.set(false);
        },
      });
  }

  private refreshDiagnosticsPublishStatus(): void {
    defer(() => this.chatApi.getDiagnosticsPublishStatus())
      .pipe(timeout({ first: 10_000 }), take(1))
      .subscribe({
        next: (status) => {
          if (status.status === 'running') this.pollDiagnosticsPublish();
          else if (status.status !== 'idle') this.applyDiagnosticsPublishStatus(status);
        },
        error: () => {
          this.diagnosticsPublishStatus.set('failed');
          this.diagnosticsPublishMessage.set(this.language() === 'th'
            ? 'อ่านสถานะการส่ง Log ไม่สำเร็จ กด Retry ได้'
            : 'Could not read publishing status. You can retry.');
        },
      });
  }

  private pollDiagnosticsPublish(): void {
    this.diagnosticsPublishBusy.set(true);
    this.diagnosticsPublishStatus.set('running');
    this.diagnosticsPublishMessage.set(this.language() === 'th'
      ? 'กำลังส่ง Log ไปยัง GitHub...'
      : 'Publishing logs to GitHub...');
    timer(0, 1000).pipe(
      exhaustMap(() => defer(() => this.chatApi.getDiagnosticsPublishStatus()).pipe(
        timeout({ first: 5000 }),
      )),
      takeWhile((status) => status.status === 'running', true),
      takeUntil(timer(180_000)),
      finalize(() => {
        this.diagnosticsPublishBusy.set(false);
        if (this.diagnosticsPublishStatus() === 'running') {
          this.diagnosticsPublishStatus.set('failed');
          this.diagnosticsPublishMessage.set(this.language() === 'th'
            ? 'รอผลการส่ง Log นานเกินไป ตรวจสอบอีกครั้งหรือกด Retry'
            : 'Log publishing took too long. Check again or retry.');
        }
      }),
    ).subscribe({
      next: (status) => this.applyDiagnosticsPublishStatus(status),
      error: () => {
        this.diagnosticsPublishStatus.set('failed');
        this.diagnosticsPublishMessage.set(this.language() === 'th'
          ? 'อ่านสถานะการส่ง Log ไม่สำเร็จ กด Retry ได้'
          : 'Could not read publishing status. You can retry.');
      },
    });
  }

  private applyDiagnosticsPublishStatus(status: DiagnosticsPublishStatus): void {
    this.diagnosticsPublishStatus.set(status.status);
    this.diagnosticsPublishUrl.set(status.url ?? '');
    if (status.status === 'succeeded') {
      this.diagnosticsPublishMessage.set(this.language() === 'th'
        ? `ส่ง Log สำเร็จ (Run ID: ${status.run_id ?? 'unknown'})`
        : `Logs published (Run ID: ${status.run_id ?? 'unknown'})`);
    } else if (status.status === 'failed') {
      const messages: Record<string, [string, string]> = {
        no_events: ['ยังไม่มี Log สำหรับส่ง', 'There are no diagnostic events to publish.'],
        publisher_unavailable: ['ไม่พบตัวส่ง Log ในเครื่องนี้', 'The local log publisher is unavailable.'],
        python_env_missing: ['ไม่พบ Python environment ของโปรเจกต์ กรุณารัน scripts\\setup.ps1', 'The project Python environment is missing. Run scripts\\setup.ps1.'],
        exporter_missing: ['ไม่พบไฟล์ส่งออก Diagnostics ในโปรเจกต์', 'The diagnostics exporter script is missing.'],
        git_authentication_failed: ['Git ยังไม่ได้ยืนยันตัวตน กรุณา Login Git ใหม่แล้ว Retry', 'Git authentication failed. Sign in to Git again, then retry.'],
        git_write_permission_denied: ['Git ไม่มีสิทธิ์เขียน Branch diagnostics/runtime-logs', 'Git does not have write permission for diagnostics/runtime-logs.'],
        diagnostics_branch_missing: ['ไม่พบ Branch diagnostics/runtime-logs กรุณาตรวจสอบ Branch บน GitHub', 'The diagnostics/runtime-logs branch is missing. Check the branch on GitHub.'],
        git_remote_unavailable: ['เชื่อมต่อ GitHub ไม่ได้ กรุณาตรวจสอบเครือข่ายแล้ว Retry', 'Could not reach GitHub. Check the network and retry.'],
        publish_timeout: ['ส่ง Log หมดเวลา กด Retry ได้', 'Log publishing timed out. You can retry.'],
        publish_failed: ['ส่ง Log ไม่สำเร็จ (ไม่ทราบสาเหตุ) กรุณาตรวจสอบ Backend Log', 'Publishing failed for an unknown reason. Check the backend log.'],
      };
      const message = messages[status.error_code ?? ''] ?? messages['publish_failed'];
      this.diagnosticsPublishMessage.set(this.language() === 'th' ? message[0] : message[1]);
    } else if (status.status === 'running') {
      this.diagnosticsPublishMessage.set(this.language() === 'th'
        ? 'กำลังส่ง Log ไปยัง GitHub...'
        : 'Publishing logs to GitHub...');
    }
  }

  protected refreshAuthSession(): void {
    defer(() => this.chatApi.getAuthSession())
      .pipe(timeout({ first: 10_000 }), take(1))
      .subscribe({
        next: (session: AuthSession) => {
          this.authEnabled.set(session.enabled);
          this.authenticated.set(session.authenticated);
          this.authenticatorEnrolled.set(session.authenticator_enrolled);
          this.authenticatorStorageAvailable.set(session.authenticator_storage_available !== false);
          this.authReady.set(true);
          if (session.authenticated) {
            this.refreshDiagnosticsMode();
            this.refreshDiagnosticsPublishStatus();
          }
          this.logAuthenticatorUiState("auth-session-loaded");
        },
        error: () => {
          this.authEnabled.set(true);
          this.authenticated.set(false);
          this.authenticatorEnrolled.set(false);
          this.authenticatorStorageAvailable.set(false);
          this.authError.set(this.language() === 'th'
            ? 'เชื่อมต่อระบบยืนยันตัวตนไม่ได้ กรุณาตรวจสอบ Backend'
            : 'Could not reach the authentication service. Check the backend.');
          this.authReady.set(true);
          this.logAuthenticatorUiState("auth-session-error");
        },
      });
  }

  private logAuthenticatorUiState(reason: string): void {
    const state = {
      reason,
      authReady: this.authReady(),
      authEnabled: this.authEnabled(),
      authenticated: this.authenticated(),
      authenticatorEnrolled: this.authenticatorEnrolled(),
      authenticatorStorageAvailable: this.authenticatorStorageAvailable(),
      visibleBranch: !this.authReady()
        ? "loading"
        : !this.authenticatorStorageAvailable()
          ? "storage-unavailable"
          : !this.authenticatorEnrolled()
            ? "enrollment-prompt"
            : "enrolled-status",
    };
    console.info("[authenticator-ui]", state);
  }

  protected loginWithGoogle(): void {
    if (this.authBusy()) return;
    this.authBusy.set(true);
    this.authError.set('');
    defer(() => this.chatApi.startGoogleLogin())
      .pipe(timeout({ first: 10_000 }), take(1), finalize(() => this.authBusy.set(false)))
      .subscribe({
        next: (result) => {
          if (typeof result.authorization_url !== 'string'
            || !result.authorization_url.startsWith('https://accounts.google.com/')) {
            this.authError.set('Invalid Google sign-in URL.');
            return;
          }
          window.location.assign(result.authorization_url);
        },
        error: () => this.authError.set(this.language() === 'th'
          ? 'เริ่มเข้าสู่ระบบ Google ไม่สำเร็จ'
          : 'Could not start Google sign-in.'),
      });
  }

  protected beginAuthenticatorSetup(): void {
    if (this.authBusy()) return;
    this.authBusy.set(true);
    this.authError.set('');
    defer(() => this.chatApi.beginAuthenticatorEnrollment())
      .pipe(timeout({ first: 10_000 }), take(1), finalize(() => this.authBusy.set(false)))
      .subscribe({
        next: (result) => {
          this.enrollmentId.set(result.enrollment_id);
          this.qrDataUri.set(result.qr_data_uri);
          this.authCode.set('');
        },
        error: () => this.authError.set(this.language() === 'th'
          ? 'สร้าง QR สำหรับ Authenticator ไม่สำเร็จ'
          : 'Could not create the authenticator QR code.'),
      });
  }

  protected onAuthCodeInput(event: Event): void {
    this.authCode.set((event.target as HTMLInputElement).value.replace(/[^0-9]/g, '').slice(0, 6));
  }

  protected confirmAuthenticatorSetup(): void {
    const enrollmentId = this.enrollmentId();
    const code = this.authCode();
    if (!enrollmentId || !/^\d{6}$/.test(code) || this.authBusy()) return;
    this.authBusy.set(true);
    this.authError.set('');
    defer(() => this.chatApi.confirmAuthenticatorEnrollment(enrollmentId, code))
      .pipe(timeout({ first: 10_000 }), take(1), finalize(() => this.authBusy.set(false)))
      .subscribe({
        next: (result) => {
          if (result.enrolled !== true) {
            this.authError.set('Authenticator confirmation failed.');
            return;
          }
          this.enrollmentId.set('');
          this.qrDataUri.set('');
          this.authCode.set('');
          this.authenticatorEnrolled.set(true);
          this.authenticatorStorageAvailable.set(true);
          this.refreshAuthSession();
        },
        error: () => this.authError.set(this.language() === 'th'
          ? 'รหัสไม่ถูกต้องหรือหมดอายุ ลองเริ่มลงทะเบียนใหม่'
          : 'Invalid or expired code. Start enrollment again.'),
      });
  }

  protected cancelAuthenticatorSetup(): void {
    this.enrollmentId.set('');
    this.qrDataUri.set('');
    this.authCode.set('');
  }

  protected closeProfileMenu(event: Event): void {
    (event.currentTarget as HTMLElement).closest('details')?.removeAttribute('open');
  }

  protected logout(): void {
    if (this.authBusy()) return;
    this.authBusy.set(true);
    defer(() => this.chatApi.logout())
      .pipe(timeout({ first: 10_000 }), take(1), finalize(() => this.authBusy.set(false)))
      .subscribe({
        next: () => {
          this.authenticated.set(false);
          this.authenticatorEnrolled.set(false);
          this.enrollmentId.set('');
          this.qrDataUri.set('');
        },
        error: () => this.authError.set(this.language() === 'th'
          ? 'ออกจากระบบไม่สำเร็จ'
          : 'Could not sign out.'),
      });
  }

  protected installJobStateLabel(state: SoftwareInstallJobSummary['state']): string {
    const labels: Record<SoftwareInstallJobSummary['state'], [string, string]> = {
      QUEUED: ['รอ Worker รับงาน', 'Queued for worker'],
      CLAIMED: ['Worker รับงานแล้ว', 'Claimed by worker'],
      RUNNING: ['กำลังติดตั้ง', 'Installing'],
      VERIFYING: ['กำลังตรวจสอบผล', 'Verifying installation'],
      SUCCEEDED: ['ติดตั้งสำเร็จ', 'Installed successfully'],
      FAILED: ['ติดตั้งไม่สำเร็จ', 'Installation failed'],
      REBOOT_REQUIRED: ['ต้องรีสตาร์ต', 'Restart required'],
      UNKNOWN: ['ไม่สามารถยืนยันผลได้', 'Outcome unknown'],
    };
    return labels[state][this.language() === 'th' ? 0 : 1];
  }

  protected installJobFailureHint(resultCode: string): string {
    const hints: Record<string, [string, string]> = {
      installer_manifest_hash_mismatch: ['Hash ไม่ตรงกับ Manifest', 'Manifest hash mismatch'],
      authenticode_verification_failed: ['ตรวจสอบลายเซ็นไม่ผ่าน', 'Signature verification failed'],
      installer_source_http_error: ['ดาวน์โหลดจากแหล่งติดตั้งไม่สำเร็จ', 'Installer source request failed'],
      installer_size_mismatch: ['ขนาดไฟล์ไม่ตรง', 'Installer size mismatch'],
      installer_content_type_mismatch: ['ชนิดไฟล์ไม่ตรง', 'Installer type mismatch'],
      worker_timeout: ['หมดเวลารอ Worker', 'Worker timed out'],
      installer_timeout: ['หมดเวลาติดตั้ง', 'Installer timed out'],
      request_timeout: ['หมดเวลารอคำขอ', 'Request timed out'],
    };
    const hint = hints[resultCode.toLowerCase()];
    return hint
      ? hint[this.language() === 'th' ? 0 : 1]
      : (this.language() === 'th' ? 'ต้องตรวจสอบรายละเอียดผลลัพธ์' : 'Review result details');
  }

  protected toggleSidebar(): void {
    const collapsed = !this.isSidebarCollapsed();
    this.isSidebarCollapsed.set(collapsed);
    try {
      this.document.defaultView?.localStorage.setItem(SIDEBAR_COLLAPSED_STORAGE_KEY, String(collapsed));
    } catch {
      // Keep the sidebar usable for this session when browser storage is blocked.
    }
  }

  protected toggleMobileNav(): void {
    this.isMobileNavOpen.update((open) => !open);
  }

  protected closeMobileNav(): void {
    const wasOpen = this.isMobileNavOpen();
    this.isMobileNavOpen.set(false);
    if (wasOpen) {
      this.document.querySelector<HTMLButtonElement>('.mobile-nav-toggle')?.focus();
    }
  }

  protected setActiveView(view: 'chat' | 'workflow' | 'jobs' | 'uninstall' | 'settings' | 'invoices'): void {
    this.persistChatSession();
    this.activeView.set(view);
    this.closeMobileNav();
  }

  private persistChatSession(): void {
    try {
      const snapshot = {
        version: 1,
        messages: this.entries().filter((entry) => entry.kind === 'user' || entry.kind === 'agent')
          .slice(-100).map((entry) => ({ kind: entry.kind, text: entry.text.slice(0, 20_000),
            discovery: entry.discovery?.packageId && entry.discovery.result
              ? { query: entry.discovery.query.slice(0, 200), packageId: entry.discovery.packageId,
                  availableVersions: entry.discovery.result.available_versions.slice(0, 100),
                  manifestVersions: entry.discovery.result.manifest_versions.slice(0, 100),
                  officialVersions: entry.discovery.result.official_versions?.slice(0, 100) ?? null,
                  selectedVersion: entry.discovery.result.candidate?.version ?? null,
                  availableScopes: entry.discovery.result.available_scopes }
              : undefined })),
      };
      const serialized = JSON.stringify(snapshot);
      if (serialized.length <= 250_000) window.sessionStorage.setItem(CHAT_SESSION_STORAGE_KEY, serialized);
    } catch {
      // Chat remains usable when session storage is unavailable or full.
    }
  }

  private restoreChatSession(): boolean {
    try {
      const raw = window.sessionStorage.getItem(CHAT_SESSION_STORAGE_KEY);
      if (!raw || raw.length > 250_000) return false;
      const value: unknown = JSON.parse(raw);
      if (!isRecord(value) || value['version'] !== 1 || !Array.isArray(value['messages'])
        || value['messages'].length > 100) return false;
      const messageSnapshots = value['messages'] as unknown[];
      const restored: ChatEntry[] = [];
      for (const item of messageSnapshots) {
        if (!isRecord(item) || (item['kind'] !== 'user' && item['kind'] !== 'agent')
          || typeof item['text'] !== 'string' || item['text'].length > 20_000) return false;
        const entry: ChatEntry = { id: ++this.nextEntryId, kind: item['kind'], text: item['text'] };
        const discovery = item['discovery'];
        if (isRecord(discovery) && typeof discovery['query'] === 'string'
          && typeof discovery['packageId'] === 'string'
          && Array.isArray(discovery['availableVersions'])
          && discovery['availableVersions'].length <= 100
          && discovery['availableVersions'].every((v) => typeof v === 'string')
          && Array.isArray(discovery['manifestVersions'])
          && discovery['manifestVersions'].length <= 100
          && discovery['manifestVersions'].every((v) => typeof v === 'string')
          && (discovery['officialVersions'] === null || (Array.isArray(discovery['officialVersions'])
            && discovery['officialVersions'].length <= 100 && discovery['officialVersions'].every((v) => typeof v === 'string')))
          && (discovery['selectedVersion'] === null || typeof discovery['selectedVersion'] === 'string')
          && Array.isArray(discovery['availableScopes'])
          && discovery['availableScopes'].every((v) => v === 'user' || v === 'machine')) {
          entry.discovery = {
            query: discovery['query'].slice(0, 200), status: 'version_required', packageId: discovery['packageId'],
            result: { status: 'VERSION_REQUIRED', package_id: discovery['packageId'],
              available_versions: discovery['availableVersions'], manifest_versions: discovery['manifestVersions'],
              official_versions: discovery['officialVersions'], available_scopes: discovery['availableScopes'],
              candidate: null, source: 'winget-community-repository' },
          };
        }
        restored.push(entry);
      }
      if (restored.length) {
        this.entries.set(restored);
        restored.forEach((entry, index) => {
          const discovery = messageSnapshots[index];
          if (entry.discovery && isRecord(discovery) && isRecord(discovery['discovery'])
            && typeof discovery['discovery']['selectedVersion'] === 'string'
            && entry.discovery.result?.available_versions.includes(discovery['discovery']['selectedVersion'])) {
            // Re-query the backend for the exact package/version. Never restore approval or execution state.
            this.selectSoftwareVersion(entry.id, discovery['discovery']['selectedVersion']);
          }
        });
      }
      return restored.length > 0;
    } catch {
      return false;
    }
  }

  protected setThemePreference(preference: ThemePreference): void {
    this.themePreference.set(preference);
    try {
      this.document.defaultView?.localStorage.setItem(THEME_STORAGE_KEY, preference);
    } catch {
      // Keep the selected theme active for this session when browser storage is blocked.
    }
    this.applyTheme();
  }

  protected themePreferenceLabel(): string {
    const preference = this.themePreference();
    if (this.language() === 'th') {
      return preference === 'dark' ? 'กำลังใช้ธีมมืด'
        : preference === 'light' ? 'กำลังใช้ธีมสว่าง'
          : 'กำลังใช้ธีมตามการตั้งค่า Windows';
    }
    return preference === 'dark' ? 'Using Dark theme'
      : preference === 'light' ? 'Using Light theme'
        : 'Following Windows theme';
  }

  private applyTheme(): void {
    const theme = this.isDarkTheme() ? 'dark' : 'light';
    this.document.documentElement.setAttribute('data-theme', theme);
    this.document.documentElement.style.colorScheme = theme;
  }

  protected setLanguage(language: UiLanguage): void {
    this.language.set(language);
    this.document.documentElement.lang = language;
    try {
      if (typeof window !== 'undefined') {
        window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
      }
    } catch {
      // Keep the UI usable when browser storage is blocked or unavailable.
    }
  }

  protected onInput(event: Event): void {
    const value = (event.target as HTMLTextAreaElement).value;
    this.draft.set(value.slice(0, MAX_MESSAGE_LENGTH));
  }

  protected onKeydown(event: KeyboardEvent): void {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    this.send();
  }

  protected onSubmit(event: Event): void {
    event.preventDefault();
    this.send();
  }

  protected send(): void {
    const message = this.draft().trim();
    if (!message || message.length > MAX_MESSAGE_LENGTH || !this.canSend) return;

    const languageAtSend = this.language();
    const conversationId = this.conversationId();
    this.entries.update((entries) => [
      ...entries,
      { id: ++this.nextEntryId, kind: 'user', text: message },
    ]);
    this.draft.set('');

    this.pending.set(true);
    defer(() => this.chatApi.sendMessage(message, languageAtSend, conversationId))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.pending.set(false)),
      )
      .subscribe({
        next: (value: unknown) => {
          if (!this.isGeminiChatResponse(value)) {
            this.appendError('MSG-08');
            return;
          }
          const contract = value.gemini_response;
          const entryId = ++this.nextEntryId;
          this.entries.update((entries) => [
            ...entries,
            {
              id: entryId,
              kind: 'agent',
              text: contract.message,
              requestId: value.request_id,
              geminiRawJson: value.gemini_raw_json,
              geminiResponse: contract,
            },
          ]);

          // Gemini suggestions are untrusted. Only the backend catalog and
          // evidence pipeline may resolve and verify a software artifact.
          if (contract.intent === 'software.install' && contract.status === 'ready'
            && contract.data.packages.length === 1) {
            const query = contract.data.packages[0].name;
            this.entries.update((entries) => entries.map((entry) => entry.id === entryId
              ? { ...entry, discovery: { query, status: 'searching' } }
              : entry));
            this.beginSoftwareCatalogSearch(entryId, query, isExplicitNodePackageIntent(message));
            return;
          }

          // Removal remains on its existing preview-only backend path.
          if (contract.intent === 'software.remove' && contract.status === 'ready') {
            this.planning.set(true);
            defer(() => this.chatApi.createPlan(message, languageAtSend))
              .pipe(
                timeout({ first: REQUEST_TIMEOUT_MS }),
                take(1),
                finalize(() => this.planning.set(false)),
              )
              .subscribe({
                next: (review: PlanReviewResponse) => this.entries.update((entries) =>
                  entries.map((entry) => entry.id === entryId
                    ? isPlanReviewResponse(review) ? { ...entry, review } : { ...entry, planError: true }
                    : entry),
                ),
                error: () => this.entries.update((entries) => entries.map((entry) =>
                  entry.id === entryId ? { ...entry, planError: true } : entry,
                )),
              });
          }
        },
        error: (error: unknown) => this.appendError(
          this.classifyError(error),
          this.getStatus(error),
          this.getProviderErrorType(error),
          this.getProviderDiagnostic(error, 'stage'),
          this.getProviderDiagnostic(error, 'trace'),
        ),
      });
  }

  private beginSoftwareCatalogSearch(entryId: number, query: string, explicitNodeIntent: boolean): void {
    this.planning.set(true);
    defer(() => this.chatApi.searchSoftwareAcrossSources(query, explicitNodeIntent))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (result: unknown) => this.entries.update((entries) => entries.map((entry) => {
          if (entry.id !== entryId || !entry.discovery) return entry;
          if (!isSoftwareMultiSourceSearchResponse(result)) {
            return { ...entry, discovery: { ...entry.discovery, status: 'error', error: this.language() === 'th' ? 'Backend ส่งผลการค้นหาหลายแหล่งในรูปแบบที่ไม่ถูกต้อง' : 'The backend returned an invalid multi-source search response.' } };
          }
          return {
            ...entry,
            discovery: {
              ...entry.discovery,
              status: result.candidates.length ? 'matches' : 'not_found',
              multiSource: result,
              selectedSecondaryCandidate: undefined,
            },
          };
        })),
        error: () => this.entries.update((entries) => entries.map((entry) => (
          entry.id === entryId && entry.discovery
            ? { ...entry, discovery: { ...entry.discovery, status: 'error', error: this.language() === 'th' ? 'ค้นหาหลายแหล่งไม่สำเร็จ ตรวจสอบการเชื่อมต่อ Backend แล้วลองใหม่' : 'Multi-source search failed. Check the backend connection and try again.' } }
            : entry
        ))),
      });
  }

  protected selectSoftwarePackage(entryId: number, packageId: string): void {
    const entry = this.entries().find((item) => item.id === entryId);
    const discovery = entry?.discovery;
    const isKnownWinGetCandidate = discovery?.multiSource?.candidates.some((candidate) => (
      candidate.source === 'microsoft-winget-source2' && candidate.package_id === packageId
    )) ?? discovery?.catalog?.candidates.some((candidate) => candidate.package_id === packageId) ?? false;
    if (!discovery || !isKnownWinGetCandidate || this.planning()) return;
    this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
      ? { ...item, discovery: { ...item.discovery, status: 'checking_versions', packageId, result: undefined, selectedSecondaryCandidate: undefined, error: undefined } }
      : item));
    this.planning.set(true);
    defer(() => this.chatApi.discoverSoftware(packageId, null))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (result: unknown) => this.updateSoftwareDiscovery(entryId, result),
        error: () => this.setSoftwareDiscoveryError(entryId),
      });
  }

  protected selectSecondarySoftwareCandidate(entryId: number, candidate: SecondaryDiscoveryCandidate): void {
    const entry = this.entries().find((item) => item.id === entryId);
    const discovery = entry?.discovery;
    const isKnownCandidate = discovery?.multiSource?.candidates.some((item) => (
      (item.source === 'scoop' || item.source === 'npm')
      && item.source === candidate.source
      && item.source_id === candidate.source_id
    ));
    if (!discovery || !isKnownCandidate || this.planning()) return;
    this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
      ? { ...item, discovery: { ...item.discovery, selectedSecondaryCandidate: candidate } }
      : item));
  }

  protected wingetCandidates(discovery: SoftwareDiscoveryUiState): Array<Extract<SoftwareDiscoveryCandidate, { source: 'microsoft-winget-source2' }>> {
    const candidates = discovery.multiSource?.candidates.filter((candidate) => (
      candidate.source === 'microsoft-winget-source2'
    ));
    if (candidates?.length) return candidates;
    return (discovery.catalog?.candidates ?? []).map((candidate) => ({
      source: 'microsoft-winget-source2' as const,
      ...candidate,
    }));
  }

  protected secondaryCandidates(discovery: SoftwareDiscoveryUiState): SecondaryDiscoveryCandidate[] {
    return discovery.multiSource?.candidates.filter((candidate): candidate is SecondaryDiscoveryCandidate => (
      candidate.source === 'scoop' || candidate.source === 'npm'
    )) ?? [];
  }

  protected discoverySourceName(source: string): string {
    if (source === 'microsoft-winget-source2') return 'Microsoft WinGet Catalog';
    return source === 'scoop' ? 'Scoop Main' : source === 'npm' ? 'npm Registry' : source;
  }

  protected limitationLabel(code: string): string {
    const isSafeCode = typeof code === 'string' && /^[a-z][a-z0-9_]{0,127}$/.test(code);
    if (!isSafeCode) {
      return this.language() === 'th'
        ? 'มีข้อจำกัดเพิ่มเติมที่ระบบไม่สามารถแสดงรายละเอียดได้'
        : 'An additional limitation is present but its details cannot be displayed.';
    }
    const labels: Record<string, readonly [string, string]> = {
      installer_authenticode_signature_not_yet_verified: [
        'ยังไม่ได้ตรวจสอบลายเซ็น Authenticode ของไฟล์ติดตั้ง',
        'Installer Authenticode signature has not yet been verified',
      ],
      publisher_official_source_not_yet_cross_checked: [
        'ยังไม่ได้ตรวจสอบแหล่งข้อมูลผู้เผยแพร่อย่างอิสระ',
        'Publisher source has not been independently cross-checked',
      ],
      publisher_official_release_mismatch: [
        'ข้อมูล Release ทางการไม่ตรงกับ Manifest',
        'Official release does not match the manifest',
      ],
      manifest_not_fetched: [
        'ยังไม่ได้ดึง Manifest มาตรวจสอบ',
        'Manifest has not been fetched',
      ],
      not_install_authorized: [
        'Candidate นี้ยังไม่ได้รับอนุญาตให้ติดตั้ง',
        'This candidate is not authorized for installation',
      ],
      registry_metadata_only: [
        'มีเฉพาะข้อมูล Metadata จาก Registry',
        'Registry metadata only',
      ],
    };
    const label = labels[code];
    if (label) return label[this.language() === 'th' ? 0 : 1];
    return this.language() === 'th'
      ? 'มีข้อจำกัดเพิ่มเติมที่ระบบไม่สามารถแสดงรายละเอียดได้'
      : 'An additional limitation is present but its details cannot be displayed.';
  }

  protected sourceResultsHaveUnavailable(discovery: SoftwareDiscoveryUiState): boolean {
    return discovery.multiSource?.source_results.some((result) => result.status === 'UNAVAILABLE') ?? false;
  }

  protected shortHash(value: string): string {
    return value.length > 20 ? `${value.slice(0, 8)}…${value.slice(-8)}` : value;
  }

  protected async copyHash(value: string): Promise<void> {
    this.copyHashError.set(false);
    try {
      const clipboard = this.document.defaultView?.navigator.clipboard;
      if (!clipboard) throw new Error('Clipboard API unavailable');
      await clipboard.writeText(value);
      this.copiedHash.set(value);
    } catch {
      this.copyHashError.set(true);
    }
  }

  protected selectSoftwareScope(entryId: number, scope: 'user' | 'machine'): void {
    const discovery = this.entries().find((item) => item.id === entryId)?.discovery;
    const candidate = discovery?.result?.candidate;
    if (!candidate || candidate.scope === scope) return;
    this.changeSoftwareScope(entryId, candidate.version, candidate.architecture, scope);
  }

  protected selectSoftwareScopeForVersion(entryId: number, version: string, scope: 'user' | 'machine'): void {
    this.changeSoftwareScope(entryId, version, 'x64', scope);
  }

  private changeSoftwareScope(
    entryId: number,
    version: string,
    architecture: 'x86' | 'x64' | 'arm64',
    scope: 'user' | 'machine',
  ): void {
    const discovery = this.entries().find((item) => item.id === entryId)?.discovery;
    if (!discovery?.packageId || this.planning() || discovery.reservationId) return;

    const beginDiscovery = (): void => {
      this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
        ? {
            ...item,
            discovery: {
              ...item.discovery,
              status: 'verifying_manifest',
              proposal: undefined,
              proposalStatus: undefined,
              proposalError: undefined,
              approvalChallenge: undefined,
              totpCode: '',
              reservationId: undefined,
              error: undefined,
            },
          }
        : item));
      defer(() => this.chatApi.discoverSoftware(discovery.packageId!, version, architecture, scope))
        .pipe(
          timeout({ first: REQUEST_TIMEOUT_MS }),
          take(1),
          finalize(() => this.planning.set(false)),
        )
        .subscribe({
          next: (result: unknown) => this.updateSoftwareDiscovery(entryId, result),
          error: () => this.setSoftwareDiscoveryError(entryId),
        });
    };

    this.planning.set(true);
    if (!discovery.proposal) {
      beginDiscovery();
      return;
    }
    defer(() => this.chatApi.revokeSoftwareInstallProposal(discovery.proposal!.plan_id))
      .pipe(timeout({ first: REQUEST_TIMEOUT_MS }), take(1))
      .subscribe({
        next: (result) => {
          if (!result || result.revoked !== true) {
            this.planning.set(false);
            this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
              ? { ...item, discovery: { ...item.discovery, proposalError: this.language() === 'th' ? 'ยกเลิกข้อเสนอเดิมไม่สำเร็จ จึงยังเปลี่ยน Scope ไม่ได้' : 'The previous proposal was not revoked; Scope was not changed.' } }
              : item));
            return;
          }
          beginDiscovery();
        },
        error: () => {
          this.planning.set(false);
          this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
            ? { ...item, discovery: { ...item.discovery, proposalError: this.language() === 'th' ? 'ยกเลิกข้อเสนอเดิมไม่สำเร็จ จึงยังเปลี่ยน Scope ไม่ได้' : 'Could not revoke the previous proposal; Scope was not changed.' } }
            : item));
        },
      });
  }

  protected sortedSoftwareVersions(versions: string[]): string[] {
    const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
    return [...versions].sort((left, right) => collator.compare(right, left));
  }

  protected selectSoftwareVersion(entryId: number, version: string): void {
    const entry = this.entries().find((item) => item.id === entryId);
    const packageId = entry?.discovery?.packageId;
    if (!packageId || this.planning()) return;
    this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
      ? { ...item, discovery: { ...item.discovery, status: 'verifying_manifest', error: undefined } }
      : item));
    this.planning.set(true);
    defer(() => this.chatApi.discoverSoftware(packageId, version))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (result: unknown) => this.updateSoftwareDiscovery(entryId, result),
        error: () => this.setSoftwareDiscoveryError(entryId),
      });
  }

  private updateSoftwareDiscovery(entryId: number, value: unknown): void {
    let loadReadiness = false;
    this.entries.update((entries) => entries.map((entry) => {
      if (entry.id !== entryId || !entry.discovery) return entry;
      if (!isSoftwareDiscoveryResponse(value)) {
        return { ...entry, discovery: { ...entry.discovery, status: 'error', error: this.language() === 'th' ? 'Backend ส่งข้อมูล Manifest ในรูปแบบที่ไม่ถูกต้อง' : 'The backend returned an invalid manifest response.' } };
      }
      loadReadiness = value.status === 'CONDITIONAL'
        && ['VERIFIED', 'NOT_CHECKED'].includes(value.candidate?.publisher_verification ?? '');
      const safeValue: SoftwareDiscoveryResponse = value.candidate
        ? {
          ...value,
          candidate: {
            ...value.candidate,
            limitations: value.candidate.limitations.map((code) =>
              /^[a-z][a-z0-9_]{0,127}$/.test(code) ? code : 'unknown_limitation',
            ),
          },
        }
        : value;
      return {
        ...entry,
        discovery: {
          ...entry.discovery,
          status: value.status === 'VERSION_REQUIRED'
            ? 'version_required'
            : value.status === 'SCOPE_REQUIRED'
              ? 'scope_required'
              : value.status === 'SOURCE_MISMATCH'
              ? 'source_mismatch'
              : value.status === 'SOURCE_CHECK_UNAVAILABLE'
                ? 'source_check_unavailable'
                : 'conditional',
          result: safeValue,
          packageId: safeValue.package_id,
          readiness: undefined,
          readinessChecking: loadReadiness,
          readinessError: undefined,
          proposal: undefined,
          proposalStatus: undefined,
          proposalError: undefined,
          approvalChallenge: undefined,
          totpCode: '',
          reservationId: undefined,
        },
      };
    }));
    if (loadReadiness) this.loadSoftwareInstallReadiness(entryId);
  }

  protected refreshSoftwareInstallReadiness(entryId: number): void {
    this.entries.update((entries) => entries.map((entry) => (
      entry.id === entryId && entry.discovery
        ? { ...entry, discovery: { ...entry.discovery, proposal: undefined, proposalStatus: undefined, proposalError: undefined, approvalChallenge: undefined, totpCode: "", reservationId: undefined } }
        : entry
    )));
    this.loadSoftwareInstallReadiness(entryId);
  }

  private loadSoftwareInstallReadiness(entryId: number): void {
    defer(() => this.chatApi.getSoftwareInstallReadiness())
      .pipe(timeout({ first: 10_000 }), take(1))
      .subscribe({
        next: (value: unknown) => this.entries.update((entries) => entries.map((entry) => (
          entry.id === entryId && entry.discovery
            ? isSoftwareInstallReadiness(value)
              ? { ...entry, discovery: { ...entry.discovery, readiness: value, readinessChecking: false, readinessError: undefined } }
              : { ...entry, discovery: { ...entry.discovery, readinessChecking: false, readinessError: 'Invalid install readiness response.' } }
            : entry
        ))),
        error: () => this.entries.update((entries) => entries.map((entry) => (
          entry.id === entryId && entry.discovery
            ? { ...entry, discovery: { ...entry.discovery, readinessChecking: false, readinessError: this.language() === 'th' ? 'ตรวจสอบความพร้อมติดตั้งจริงไม่ได้' : 'Could not check real-install readiness.' } }
            : entry
        ))),
      });
  }

  protected prepareSoftwareInstall(entryId: number): void {
    const entry = this.entries().find((item) => item.id === entryId);
    const discovery = entry?.discovery;
    const candidate = discovery?.result?.candidate;
    if (
      !discovery
      || !candidate
      || (candidate.scope !== 'user' && candidate.scope !== 'machine')
      || discovery.readiness?.platform_supported !== true
      || discovery.readiness.authenticode_verification_available !== true
      || this.planning()
    ) return;

    this.planning.set(true);
    this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
      ? { ...item, discovery: { ...item.discovery, proposalStatus: 'preparing', proposalError: undefined } }
      : item));
    defer(() => this.chatApi.createSoftwareInstallProposal(
      candidate.package_id,
      candidate.version,
      candidate.architecture,
      candidate.scope,
    ))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (value: unknown) => this.entries.update((entries) => entries.map((item) => {
          if (item.id !== entryId || !item.discovery) return item;
          if (
            !isSoftwareInstallProposalResponse(value)
            || value.package_id !== candidate.package_id
            || value.version !== candidate.version
            || value.scope !== candidate.scope
          ) {
            return { ...item, discovery: { ...item.discovery, proposalStatus: 'error', proposalError: this.language() === 'th' ? 'Backend ส่งข้อมูลข้อเสนอการติดตั้งไม่ตรงกับ Package ที่เลือก' : 'The install proposal did not match the selected package.' } };
          }
          return { ...item, discovery: { ...item.discovery, proposal: value, proposalStatus: 'ready', proposalError: undefined } };
        })),
        error: () => this.entries.update((entries) => entries.map((item) => (
          item.id === entryId && item.discovery
            ? { ...item, discovery: { ...item.discovery, proposalStatus: 'error', proposalError: this.language() === 'th' ? 'เตรียมหลักฐานไฟล์ติดตั้งไม่สำเร็จ ระบบจึงยังไม่อนุญาตให้อนุมัติ โปรดตรวจ failure_code และ failure_reason ใน Runtime Diagnostics' : 'Installer evidence preparation failed. Approval remains blocked. Check failure_code and failure_reason in Runtime Diagnostics.' } }
            : item
        ))),
      });
  }

  protected requestSoftwareApproval(entryId: number): void {
    const discovery = this.entries().find((item) => item.id === entryId)?.discovery;
    const proposal = discovery?.proposal;
    if (!discovery || !proposal || discovery.readiness?.real_install_enabled !== true || !this.authenticated() || !this.authenticatorEnrolled() || !this.authenticatorStorageAvailable() || this.planning()) return;

    this.planning.set(true);
    defer(() => this.chatApi.createSoftwareApprovalChallenge(proposal.plan_id, proposal.evidence_id))
      .pipe(
        timeout({ first: 10_000 }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (value: unknown) => this.entries.update((entries) => entries.map((item) => {
          if (item.id !== entryId || !item.discovery) return item;
          if (!isSoftwareApprovalChallenge(value) || value.plan_id !== proposal.plan_id || value.package_id !== proposal.package_id || value.version !== proposal.version || value.scope !== proposal.scope) {
            return { ...item, discovery: { ...item.discovery, proposalStatus: 'error', proposalError: this.language() === 'th' ? 'ข้อมูล Approval ไม่ตรงกับข้อเสนอที่ตรวจสอบไว้' : 'Approval challenge did not match the verified proposal.' } };
          }
          return { ...item, discovery: { ...item.discovery, approvalChallenge: value, proposalStatus: 'challenge', proposalError: undefined } };
        })),
        error: () => this.entries.update((entries) => entries.map((item) => (
          item.id === entryId && item.discovery
            ? { ...item, discovery: { ...item.discovery, proposalError: this.language() === 'th' ? 'สร้างคำขอ TOTP ไม่สำเร็จ กรุณาตรวจสอบการเข้าสู่ระบบและ Authenticator' : 'Could not create the TOTP challenge. Check sign-in and authenticator enrollment.' } }
            : item
        ))),
      });
  }

  protected onSoftwareProposalTotpInput(entryId: number, event: Event): void {
    const value = (event.target as HTMLInputElement).value.replace(/[^0-9]/g, '').slice(0, 6);
    this.entries.update((entries) => entries.map((entry) => (
      entry.id === entryId && entry.discovery
        ? { ...entry, discovery: { ...entry.discovery, totpCode: value, proposalError: undefined } }
        : entry
    )));
  }

  protected confirmSoftwareInstall(entryId: number): void {
    const discovery = this.entries().find((item) => item.id === entryId)?.discovery;
    const proposal = discovery?.proposal;
    const challenge = discovery?.approvalChallenge;
    const code = discovery?.totpCode ?? '';
    if (!discovery || !proposal || !challenge || discovery.reservationRecoveryPending || discovery.readiness?.real_install_enabled !== true || !/^\d{6}$/.test(code) || this.planning()) return;

    this.planning.set(true);
    defer(() => this.chatApi.confirmSoftwareApproval(proposal.plan_id, challenge.challenge_id, code))
      .pipe(
        timeout({ first: 10_000 }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (value: unknown) => {
          let reservationId: string | undefined;
          this.entries.update((entries) => entries.map((item) => {
            if (item.id !== entryId || !item.discovery) return item;
            if (
              !isSoftwareApprovalResult(value)
              || value.plan_id !== proposal.plan_id
              || value.package_id !== proposal.package_id
              || value.version !== proposal.version
            ) {
              return { ...item, discovery: { ...item.discovery, proposalStatus: 'error', proposalError: this.language() === 'th' ? 'ผลอนุมัติไม่ตรงกับ Package ที่เลือก จึงไม่แสดงว่าสำเร็จ' : 'Approval result did not match the selected package.' } };
            }
            reservationId = value.reservation_id;
            return { ...item, discovery: { ...item.discovery, proposalStatus: 'queued', reservationId: value.reservation_id, totpCode: '', proposalError: undefined, jobStatusChecking: true } };
          }));
          if (reservationId) {
            this.refreshSoftwareInstallJobs();
            this.loadSoftwareInstallJobStatus(entryId, reservationId);
          }
        },
        error: (error: unknown) => {
          if (isRecord(error) && error['status'] === 410) {
            this.entries.update((entries) => entries.map((item) => (
              item.id === entryId && item.discovery
                ? {
                  ...item,
                  discovery: {
                    ...item.discovery,
                    approvalChallenge: undefined,
                    reservationRecoveryPending: false,
                    jobStatusChecking: false,
                    totpCode: '',
                    proposalError: this.language() === 'th'
                      ? 'รหัสอนุมัติหมดอายุแล้ว กรุณาสร้างคำขออนุมัติใหม่'
                      : 'The approval challenge expired. Create a new approval challenge and try again.',
                  },
                }
                : item
            )));
            return;
          }
          if (isRecord(error) && error['status'] === 404) {
            this.entries.update((entries) => entries.map((item) => (
              item.id === entryId && item.discovery
                ? {
                  ...item,
                  discovery: {
                    ...item.discovery,
                    proposal: undefined,
                    proposalStatus: undefined,
                    approvalChallenge: undefined,
                    reservationRecoveryPending: false,
                    jobStatusChecking: false,
                    totpCode: '',
                    proposalError: this.language() === 'th'
                      ? 'ไม่พบแผนติดตั้งที่ยังใช้งานได้แล้ว กรุณาตรวจสอบไฟล์และเตรียม Approval ใหม่'
                      : 'The install proposal is no longer available. Verify the installer and prepare a new approval.',
                  },
                }
                : item
            )));
            return;
          }
          if (isRecord(error) && error['status'] === 403) {
            this.entries.update((entries) => entries.map((item) => (
              item.id === entryId && item.discovery
                ? {
                  ...item,
                  discovery: {
                    ...item.discovery,
                    reservationRecoveryPending: false,
                    jobStatusChecking: false,
                    totpCode: '',
                    proposalError: this.language() === 'th'
                      ? 'รหัส Authenticator ไม่ถูกต้องหรือหมดอายุ กรุณากรอกรหัสใหม่แล้วลองอนุมัติอีกครั้ง'
                      : 'The authenticator code was rejected or expired. Enter a new code and try approval again.',
                  },
                }
                : item
            )));
            return;
          }
          this.recoverSoftwareInstallReservation(entryId, proposal.plan_id);
        },
      });
  }

  protected retrySoftwareInstallReservation(entryId: number): void {
    const discovery = this.entries().find((item) => item.id === entryId)?.discovery;
    const planId = discovery?.proposal?.plan_id;
    if (!planId || discovery?.jobStatusChecking) return;
    this.recoverSoftwareInstallReservation(entryId, planId);
  }

  private recoverSoftwareInstallReservation(entryId: number, planId: string): void {
    this.entries.update((entries) => entries.map((item) => (
      item.id === entryId && item.discovery
        ? { ...item, discovery: { ...item.discovery, reservationRecoveryPending: true, jobStatusChecking: true, totpCode: '' } }
        : item
    )));
    defer(() => this.chatApi.getSoftwareInstallJobForPlan(planId))
      .pipe(timeout({ first: 10_000 }), take(1))
      .subscribe({
        next: (value: unknown) => {
          if (!isSoftwareInstallJobStatus(value)) {
            this.entries.update((entries) => entries.map((item) => (
              item.id === entryId && item.discovery
                ? { ...item, discovery: { ...item.discovery, totpCode: '', jobStatusChecking: false, reservationRecoveryPending: true, proposalError: this.language() === 'th' ? 'ข้อมูล Reservation ที่กู้คืนไม่ถูกต้อง กรุณาลองตรวจสอบซ้ำก่อนอนุมัติใหม่'  : 'Recovered install receipt was invalid. Check install jobs before retrying.' } }
                : item
            )));
            return;
          }
          this.entries.update((entries) => entries.map((item) => (
            item.id === entryId && item.discovery
              ? { ...item, discovery: { ...item.discovery, proposalStatus: 'queued', reservationId: value.reservation_id, jobStatus: value, jobStatusChecking: false, reservationRecoveryPending: false, totpCode: '', approvalChallenge: undefined, proposalError: undefined } }
              : item
          )));
          this.refreshSoftwareInstallJobs();
          this.loadSoftwareInstallJobStatus(entryId, value.reservation_id);
        },
        error: (error: unknown) => {
          const notFound = typeof error === 'object' && error !== null
            && 'status' in error && (error as { status?: number }).status === 404;
          this.entries.update((entries) => entries.map((item) => (
            item.id === entryId && item.discovery
              ? notFound
                ? { ...item, discovery: { ...item.discovery, totpCode: '', jobStatusChecking: false, reservationRecoveryPending: false, approvalChallenge: undefined, proposalError: this.language() === 'th' ? 'ไม่พบ Reservation ที่บันทึกไว้ กรุณาขอการอนุมัติใหม่' : 'No reservation was found. Request a new approval to continue.' } }
                : { ...item, discovery: { ...item.discovery, totpCode: '', jobStatusChecking: false, reservationRecoveryPending: true, proposalError: this.language() === 'th' ? 'การยืนยันคิวถูกขัดจังหวะ งานอาจถูกบันทึกแล้ว กรุณากดตรวจสอบ Reservation ซ้ำก่อนอนุมัติใหม่' : 'Queue confirmation was interrupted. The job may already be committed; check its status before attempting approval again.' } }
              : item
          )));
        },
      });
  }
  protected refreshSoftwareInstallStatus(entryId: number): void {
    const discovery = this.entries().find((item) => item.id === entryId)?.discovery;
    if (!discovery?.reservationId || discovery.jobStatusChecking) return;
    this.loadSoftwareInstallJobStatus(entryId, discovery.reservationId);
  }

  private hasActiveSoftwareInstallJobs(): boolean {
    return this.installJobs().some((job) =>
      ['QUEUED', 'CLAIMED', 'RUNNING', 'VERIFYING'].includes(job.state),
    );
  }

  private refreshSoftwareInstallJobs(): void {
    this.chatApi.getSoftwareInstallJobs(50)
      .pipe(take(1), catchError(() => of(null)))
      .subscribe((response) => {
        if (response === null) {
          this.installJobStatusUnavailable.set(true);
          return;
        }
        this.installJobs.set(response.jobs);
        this.installJobStatusUnavailable.set(false);
      });
  }

  private loadSoftwareInstallJobStatus(entryId: number, reservationId: string): void {
    this.entries.update((entries) => entries.map((item) => item.id === entryId && item.discovery
      ? { ...item, discovery: { ...item.discovery, jobStatusChecking: true, jobStatusError: undefined } }
      : item));
    defer(() => this.chatApi.getSoftwareInstallJobStatus(reservationId))
      .pipe(timeout({ first: 10_000 }), take(1))
      .subscribe({
        next: (value: unknown) => this.entries.update((entries) => entries.map((item) => {
          if (item.id !== entryId || !item.discovery) return item;
          if (!isSoftwareInstallJobStatus(value) || value.reservation_id !== reservationId) {
            return { ...item, discovery: { ...item.discovery, jobStatusChecking: false, jobStatusError: this.language() === 'th' ? 'สถานะงานติดตั้งไม่ถูกต้อง' : 'Install job status response was invalid.' } };
          }
          return { ...item, discovery: { ...item.discovery, jobStatus: value, jobStatusChecking: false, jobStatusError: undefined } };
        })),
        error: () => this.entries.update((entries) => entries.map((item) => (
          item.id === entryId && item.discovery
            ? { ...item, discovery: { ...item.discovery, jobStatusChecking: false, jobStatusError: this.language() === 'th' ? 'อ่านสถานะงานติดตั้งไม่ได้' : 'Could not read install job status.' } }
            : item
        ))),
      });
  }

  private setSoftwareDiscoveryError(entryId: number): void {
    this.entries.update((entries) => entries.map((entry) => (
      entry.id === entryId && entry.discovery
        ? { ...entry, discovery: { ...entry.discovery, status: 'error', error: this.language() === 'th' ? 'ตรวจสอบ Manifest ไม่สำเร็จ แหล่งข้อมูลไม่พร้อมใช้งานหรือข้อมูลไม่ผ่านการตรวจสอบ' : 'Manifest verification failed. The source is unavailable or the data did not pass validation.' } }
        : entry
    )));
  }

  protected canApproveReview(review: PlanReviewResponse): boolean {
    return Boolean(
      this.authEnabled()
      && this.authenticated()
      && this.authenticatorEnrolled()
      && this.authenticatorStorageAvailable()
      && review.dry_run_plan
      && review.dry_run_plan.tool_id !== 'software.install'
      && !review.approved
      && review.questions.length === 0
      && review.dry_run_plan.programs.length > 0
      && review.dry_run_plan.programs.every((program) => program.status === 'PLANNED')
    );
  }

  protected flowEligibilityLabel(review: PlanReviewResponse): string {
    if (review.approved) return this.language() === 'th' ? 'Backend ยืนยันแล้ว' : 'Backend confirmed';
    return this.canApproveReview(review)
      ? (this.language() === 'th' ? 'ข้อมูลครบ' : 'Ready')
      : (this.language() === 'th' ? 'ติดเงื่อนไข' : 'Blocked');
  }

  protected flowApprovalLabel(entry: ChatEntry, review: PlanReviewResponse): string {
    if (review.approved) return this.language() === 'th' ? 'ยืนยันแล้ว' : 'Confirmed';
    if (entry.approvalStage === 'challenge') return this.language() === 'th' ? 'กำลังสร้างคำขอ' : 'Requesting challenge';
    if (entry.approvalStage === 'dry_run') return this.language() === 'th' ? 'กำลังตรวจสอบ' : 'Verifying';
    if (entry.stepUpChallengeId) return this.language() === 'th' ? 'รอรหัส Authenticator' : 'Waiting for code';
    return this.canApproveReview(review)
      ? (this.language() === 'th' ? 'รอผู้ใช้ยืนยัน' : 'Waiting for user')
      : (this.language() === 'th' ? 'ยังไม่พร้อม' : 'Not ready');
  }

  protected flowDryRunLabel(entry: ChatEntry, review: PlanReviewResponse): string {
    if (review.approved && review.tool_result) return this.language() === 'th' ? 'เสร็จสมบูรณ์' : 'Completed';
    if (entry.approvalStage === 'dry_run') return this.language() === 'th' ? 'กำลังประมวลผลคำขอ' : 'Processing request';
    if (entry.stepUpChallengeId) return this.language() === 'th' ? 'รอการยืนยัน' : 'Waiting for approval';
    return this.canApproveReview(review)
      ? (this.language() === 'th' ? 'รอเริ่มจำลอง' : 'Ready to start')
      : (this.language() === 'th' ? 'ยังไม่พร้อม' : 'Not ready');
  }

  protected approvePlan(entry: ChatEntry): void {
    const review = entry.review;
    const planId = review?.dry_run_plan?.plan_id;
    if (!review || !planId || !this.canApproveReview(review) || this.planning()) return;

    this.planning.set(true);
    this.entries.update((entries) => entries.map((item) =>
      item.id === entry.id ? { ...item, approvalError: false, stepUpError: false, approvalStage: 'challenge' } : item,
    ));
    defer(() => this.chatApi.createPlanStepUpChallenge(planId))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => {
          this.planning.set(false);
          this.entries.update((entries) => entries.map((item) =>
            item.id === entry.id ? { ...item, approvalStage: null } : item,
          ));
        }),
      )
      .subscribe({
        next: (challenge) => this.entries.update((entries) => entries.map((item) =>
          item.id === entry.id
            ? (challenge.plan_id === planId && /^[0-9a-f]{32}$/.test(challenge.challenge_id)
              ? { ...item, stepUpChallengeId: challenge.challenge_id, totpCode: '', stepUpError: false }
              : { ...item, stepUpError: true })
            : item,
        )),
        error: () => this.entries.update((entries) => entries.map((item) =>
          item.id === entry.id ? { ...item, stepUpError: true } : item,
        )),
      });
  }

  protected onTotpInput(entryId: number, event: Event): void {
    const value = (event.target as HTMLInputElement).value.replace(/[^0-9]/g, '').slice(0, 6);
    this.entries.update((entries) => entries.map((entry) =>
      entry.id === entryId ? { ...entry, totpCode: value, stepUpError: false } : entry,
    ));
  }

  protected confirmPlanApproval(entry: ChatEntry): void {
    const review = entry.review;
    const planId = review?.dry_run_plan?.plan_id;
    const challengeId = entry.stepUpChallengeId;
    const code = entry.totpCode ?? '';
    if (!review || !planId || !challengeId || !/^\d{6}$/.test(code) || !this.canApproveReview(review) || this.planning()) return;

    this.planning.set(true);
    this.entries.update((entries) => entries.map((item) =>
      item.id === entry.id ? { ...item, approvalError: false, stepUpError: false, approvalStage: 'dry_run' } : item,
    ));
    defer(() => this.chatApi.approvePlan(planId, challengeId, code))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => {
          this.planning.set(false);
          this.entries.update((entries) => entries.map((item) =>
            item.id === entry.id ? { ...item, approvalStage: null } : item,
          ));
        }),
      )
      .subscribe({
        next: (result) => this.entries.update((entries) => entries.map((item) =>
          item.id === entry.id
            ? (result?.approved === true
              && result.plan_id === planId
              && result.notice === 'DRY_RUN_ONLY_NO_CHANGES_MADE'
              && result.tool_result?.status === 'dry_run'
              ? { ...item, review: { ...review, approved: true, tool_result: result.tool_result }, approvalError: false, stepUpChallengeId: '', totpCode: '' }
              : { ...item, approvalError: true })
            : item,
        )),
        error: () => this.entries.update((entries) => entries.map((item) =>
          item.id === entry.id
            ? { ...item, approvalError: true, stepUpChallengeId: '', totpCode: '' }
            : item,
        )),
      });
  }

  protected onClarificationInput(entryId: number, event: Event): void {
    const value = (event.target as HTMLTextAreaElement).value;
    this.entries.update((entries) => entries.map((entry) =>
      entry.id === entryId ? { ...entry, clarificationDraft: value.slice(0, 500), refineError: false } : entry,
    ));
  }

  protected refinePlan(entry: ChatEntry): void {
    const review = entry.review;
    const clarification = entry.clarificationDraft?.trim() ?? '';
    const planId = review?.dry_run_plan?.plan_id;
    if (!review || !planId || !clarification || clarification.length > 500 || this.planning()) return;

    const languageAtSend = this.language();
    this.planning.set(true);
    this.entries.update((entries) => entries.map((item) =>
      item.id === entry.id ? { ...item, refineError: false } : item,
    ));
    defer(() => this.chatApi.refinePlan(planId, review.request, clarification, languageAtSend))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.planning.set(false)),
      )
      .subscribe({
        next: (refined: PlanReviewResponse) => this.entries.update((entries) => entries.map((item) =>
          item.id === entry.id
            ? (isPlanReviewResponse(refined)
              ? { ...item, review: refined, clarificationDraft: '', refineError: false, stepUpChallengeId: '', totpCode: '' }
              : { ...item, refineError: true })
            : item,
        )),
        error: () => this.entries.update((entries) => entries.map((item) =>
          item.id === entry.id ? { ...item, refineError: true } : item,
        )),
      });
  }

  protected startNewChat(): void {
    if (this.pending() || this.planning() || this.restoring() || this.clearing()) return;
    const conversationId = this.conversationId();
    this.clearing.set(true);
    this.conversationNotice.set('');
    defer(() => this.chatApi.clearConversation(conversationId))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.clearing.set(false)),
      )
      .subscribe({
        next: () => {
          this.entries.set([]);
          const nextConversationId = globalThis.crypto.randomUUID();
          this.conversationId.set(nextConversationId);
          writeStoredConversationId(nextConversationId);
        },
        error: () => {
          this.conversationNotice.set(this.language() === 'th'
            ? 'ล้างบทสนทนาไม่ได้ โปรดลองอีกครั้ง'
            : 'Could not clear the conversation. Please try again.');
        },
      });
  }

  protected programStatusLabel(status: string): string {
    const labels: Record<UiLanguage, Record<string, string>> = {
      th: {
        PLANNED: 'วางแผนแล้ว',
        NEEDS_CLARIFICATION: 'ต้องการข้อมูลเพิ่มเติม',
        BLOCKED: 'ถูกระงับ',
        UNSUPPORTED: 'ไม่รองรับ',
      },
      en: {
        PLANNED: 'Planned',
        NEEDS_CLARIFICATION: 'Needs clarification',
        BLOCKED: 'Blocked',
        UNSUPPORTED: 'Unsupported',
      },
    };
    return labels[this.language()][status] ?? (this.language() === 'th' ? 'สถานะไม่รู้จัก' : 'Unknown status');
  }

  protected prerequisiteLabel(status: string): string {
    const labels: Record<UiLanguage, Record<string, string>> = {
      th: {
        known: 'ทราบแล้ว',
        user_confirmation_needed: 'รอการยืนยันจากผู้ใช้',
        discovery_not_available: 'ยังตรวจสอบไม่ได้ในระยะนี้',
      },
      en: {
        known: 'Known',
        user_confirmation_needed: 'User confirmation needed',
        discovery_not_available: 'Discovery unavailable in this phase',
      },
    };
    return labels[this.language()][status] ?? (this.language() === 'th' ? 'สถานะเงื่อนไขไม่รู้จัก' : 'Unknown prerequisite status');
  }

  protected labelFor(kind: EntryKind): string {
    const labels: Record<UiLanguage, Record<EntryKind, string>> = {
      th: { user: 'คุณ', agent: 'Agent', error: 'ข้อผิดพลาด' },
      en: { user: 'You', agent: 'Agent', error: 'Error' },
    };
    return labels[this.language()][kind];
  }

  protected get hint(): string {
    return this.language() === 'th'
      ? 'เชื่อมต่อ Gemini เพื่อสนทนาได้โดยตรง โดยไม่มีการสั่งงานคอมพิวเตอร์ในขั้นตอนนี้.'
      : 'Chat with Gemini directly. Computer actions are not enabled in this MVP.';
  }

  protected get placeholder(): string {
    return this.language() === 'th' ? 'พิมพ์ข้อความของคุณ...' : 'Type your message...';
  }

  protected get sendLabel(): string {
    return this.language() === 'th' ? 'ส่งข้อความ' : 'Send';
  }

  protected get pendingLabel(): string {
    return this.language() === 'th'
      ? (this.planning() ? 'กำลังจัดทำแผนงาน…' : 'กำลังรอคำตอบจาก Agent…')
      : (this.planning() ? 'Preparing the task plan…' : 'Waiting for the Agent…');
  }

  protected get canSend(): boolean {
    return !this.pending() && !this.planning() && !this.restoring() && !this.clearing()
      && this.draft().trim().length > 0 && this.draft().length <= MAX_MESSAGE_LENGTH;
  }

  protected get newChatLabel(): string {
    return this.language() === 'th' ? 'เริ่มแชตใหม่' : 'New chat';
  }

  protected get newChatDisabled(): boolean {
    return this.pending() || this.planning() || this.restoring() || this.clearing();
  }

  protected get storageNotice(): string {
    return this.language() === 'th'
      ? 'Backend เก็บบริบท 10 คู่ล่าสุดไว้ในหน่วยความจำชั่วคราว และส่งให้ Gemini ข้อมูลจะถูกล้างเมื่อ Backend รีสตาร์ตหรือไม่มีการใช้งาน 1 ชั่วโมง'
      : 'The backend temporarily stores the 10 most recent exchanges in memory and sends them to Gemini. Context is cleared when the backend restarts or after 1 hour of inactivity.';
  }

  protected errorText(entry: ChatEntry): string {
    if (!entry.errorCode) return entry.text;
    const template = MESSAGES[this.language()][entry.errorCode];
    const message = template.replace('{status}', entry.text || 'unknown');
    if (entry.errorCode === 'MSG-17' || entry.errorCode === 'MSG-23') {
      const diagnostics = [entry.diagnosticType, entry.diagnosticStage, entry.diagnosticTrace]
        .filter((value): value is string => !!value);
      return diagnostics.length ? `${message} (${diagnostics.join(' · ')})` : message;
    }
    return message;
  }

  private appendError(
    code: ErrorCode,
    status?: number,
    diagnosticType?: string,
    diagnosticStage?: string,
    diagnosticTrace?: string,
  ): void {
    this.entries.update((entries) => [
      ...entries,
      {
        id: ++this.nextEntryId,
        kind: 'error',
        text: status === undefined ? '' : String(status),
        errorCode: code,
        diagnosticType,
        diagnosticStage,
        diagnosticTrace,
      },
    ]);
  }

  private restoreConversation(conversationId: string, hasRestoredSession = false): void {
    this.restoring.set(true);
    defer(() => this.chatApi.getConversation(conversationId))
      .pipe(
        timeout({ first: REQUEST_TIMEOUT_MS }),
        take(1),
        finalize(() => this.restoring.set(false)),
      )
      .subscribe({
        next: (history: ConversationHistory) => {
          if (!this.isConversationHistory(history)) {
            this.conversationNotice.set(this.language() === 'th'
              ? 'Backend ส่งประวัติสนทนาในรูปแบบที่ไม่คาดคิด'
              : 'The backend returned an unexpected conversation history.');
            return;
          }
          if (hasRestoredSession || this.entries().length > 0) return;
          this.entries.set(history.messages.map((message) => ({
            id: ++this.nextEntryId,
            kind: message.role === 'user' ? 'user' : 'agent',
            text: message.text,
          })));
        },
        error: (error: unknown) => {
          if (this.getStatus(error) === 404) {
            this.conversationId.set(globalThis.crypto.randomUUID());
            writeStoredConversationId(this.conversationId());
            this.conversationNotice.set(this.language() === 'th'
              ? 'เซสชันหมดอายุหรือ Backend รีสตาร์ต — กดเริ่มแชตใหม่'
              : 'Session expired or the backend restarted — start a new chat.');
            return;
          }
          this.conversationNotice.set(this.language() === 'th'
            ? 'โหลดประวัติสนทนาไม่ได้ โปรดลองรีโหลดหรือตรวจสอบ Backend'
            : 'Could not load conversation history. Check the backend and try again.');
        },
      });
  }

  private isConversationHistory(value: unknown): value is ConversationHistory {
    if (typeof value !== 'object' || value === null || !('messages' in value)) return false;
    const messages = (value as { messages: unknown }).messages;
    return Array.isArray(messages) && messages.every((message) =>
      typeof message === 'object' && message !== null
      && 'role' in message && (message.role === 'user' || message.role === 'assistant')
      && 'text' in message && typeof message.text === 'string',
    );
  }

  private isGeminiChatResponse(value: unknown): value is GeminiChatResponse {
    if (!isRecord(value)
      || typeof value['request_id'] !== 'string'
      || !UUID_PATTERN.test(value['request_id'])
      || typeof value['gemini_raw_json'] !== 'string'
      || value['gemini_raw_json'].length > 16000
      || value['provider'] !== 'gemini'
      || typeof value['model'] !== 'string'
      || value['provider_connected'] !== true
      || !isRecord(value['gemini_response'])) return false;

    const response = value['gemini_response'];
    const intents = [
      'conversation.chat', 'system.help', 'software.install',
      'software.install_multiple', 'software.remove',
      'environment.prepare', 'environment.inspect',
    ];
    const statuses = ['completed', 'ready', 'needs_clarification', 'unsupported'];
    if (response['schema_version'] !== '1.0'
      || typeof response['message'] !== 'string'
      || !intents.includes(String(response['intent']))
      || !statuses.includes(String(response['status']))
      || typeof response['needs_clarification'] !== 'boolean'
      || !(typeof response['clarification'] === 'string' || response['clarification'] === null)
      || !isRecord(response['data'])) return false;

    const data = response['data'];
    if (!Array.isArray(data['packages']) || !Array.isArray(data['checks'])
      || !Array.isArray(data['notes'])
      || !(isRecord(data['environment']) || data['environment'] === null)) return false;
    if (!data['packages'].every((item) => isRecord(item)
      && typeof item['name'] === 'string'
      && typeof item['version'] === 'string'
      && typeof item['purpose'] === 'string'
      && typeof item['suggested_source'] === 'string'
      && typeof item['suggested_method'] === 'string')) return false;
    if (!data['checks'].every((item) => typeof item === 'string')
      || !data['notes'].every((item) => typeof item === 'string')) return false;
    if (data['environment'] !== null) {
      const environment = data['environment'] as Record<string, unknown>;
      if (typeof environment['name'] !== 'string'
        || typeof environment['purpose'] !== 'string'
        || typeof environment['development_type'] !== 'string'
        || typeof environment['framework_version'] !== 'string') return false;
    }
    const packageCount = data['packages'].length;
    const intent = String(response['intent']);
    if (intent === 'software.install' && packageCount !== 1) return false;
    if (packageCount > 20) return false;
    if (intent === 'software.install_multiple' && (packageCount < 2 || packageCount > 20)) return false;
    if (intent === 'environment.prepare' && response['status'] === 'ready' && packageCount < 2) return false;
    if (intent === 'environment.prepare' && data['environment'] === null) return false;
    if (intent === 'environment.inspect' && data['checks'].length < 1) return false;
    if (intent === 'software.remove' && packageCount !== 1) return false;
    if (['conversation.chat', 'system.help'].includes(intent)
      && (packageCount !== 0 || data['environment'] !== null || data['checks'].length !== 0)) return false;
    if (response['needs_clarification'] === true
      && (response['status'] !== 'needs_clarification' || !response['clarification'])) return false;
    if (response['needs_clarification'] === false
      && (response['status'] === 'needs_clarification' || response['clarification'] !== null)) return false;

    try {
      const raw = JSON.parse(value['gemini_raw_json']) as unknown;
      return isRecord(raw)
        && raw['schema_version'] === response['schema_version']
        && raw['message'] === response['message']
        && raw['intent'] === response['intent'];
    } catch {
      return false;
    }
  }

  private getStatus(error: unknown): number | undefined {
    if (typeof error !== 'object' || error === null || !('status' in error)) return undefined;
    const status = Number((error as { status: unknown }).status);
    return Number.isFinite(status) ? status : undefined;
  }

  private hasBackendDetail(value: unknown): boolean {
    if (typeof value !== 'object' || value === null) return false;
    const error = value as Record<string, unknown>;
    const body = 'error' in error ? error['error'] : error;
    return typeof body === 'object' && body !== null
      && 'detail' in body && typeof (body as { detail: unknown }).detail === 'string';
  }

  private classifyError(error: unknown): ErrorCode {
    if (error instanceof TimeoutError) return 'MSG-07';
    if (typeof error !== 'object' || error === null || !('status' in error)) return 'MSG-03';

    const status = Number((error as { status: unknown }).status);
    if (status === 409) return 'MSG-11';
    if (status === 0 || status === 503 || status === 504) return 'MSG-03';
    if (status === 400 || status === 403 || status === 415) return 'MSG-05';
    if (status === 413) return 'MSG-09';
    if (status === 422) return 'MSG-04';
    if (status === 200) return 'MSG-08';
    if (status === 502) return this.providerErrorCode(error) ?? 'MSG-06';
    if (status >= 500 && status <= 599) {
      return this.hasBackendDetail(error) ? 'MSG-06' : 'MSG-03';
    }
    return 'MSG-10';
  }

  private providerErrorCode(error: unknown): ErrorCode | undefined {
    if (typeof error !== 'object' || error === null || !('error' in error)) return undefined;
    const body = (error as { error: unknown }).error;
    if (typeof body !== 'object' || body === null || !('detail' in body)) return undefined;
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail !== 'object' || detail === null || !('code' in detail)) return undefined;
    const codes: Record<string, ErrorCode> = {
      key_or_access: 'MSG-12',
      quota_exceeded: 'MSG-13',
      model_unavailable: 'MSG-14',
      provider_unavailable: 'MSG-15',
      request_rejected: 'MSG-16',
      unknown: 'MSG-17',
      network_error: 'MSG-18',
      request_timeout: 'MSG-19',
      invalid_response: 'MSG-20',
      empty_response: 'MSG-21',
      google_cloud_auth_missing: 'MSG-22',
      sdk_runtime_error: 'MSG-23',
    };
    const code = (detail as { code: unknown }).code;
    return typeof code === 'string' ? codes[code] : undefined;
  }

  private getProviderErrorType(error: unknown): string | undefined {
    return this.getProviderDiagnostic(error, 'error_type');
  }

  private getProviderDiagnostic(error: unknown, key: 'error_type' | 'stage' | 'trace'): string | undefined {
    if (typeof error !== 'object' || error === null || !('error' in error)) return undefined;
    const body = (error as { error: unknown }).error;
    if (typeof body !== 'object' || body === null || !('detail' in body)) return undefined;
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail !== 'object' || detail === null || !(key in detail)) return undefined;
    const value = (detail as Record<string, unknown>)[key];
    const pattern = key === 'trace'
      ? /^[A-Za-z0-9_.,-]{1,256}$/
      : /^[A-Za-z][A-Za-z0-9_]{0,63}$/;
    return typeof value === 'string' && pattern.test(value) ? value : undefined;
  }
}
