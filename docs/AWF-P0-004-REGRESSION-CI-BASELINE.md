# AWF-P0-004 — Regression and CI Baseline

**Status:** Initial evidence baseline; documentation only  
**Repository:** `keng-lap/ai-agent-pc-automation`  
**Baseline source ref:** `main` at `944d50e9be60e399ccaa638ef225678cb0990518`  
**CI evidence ref:** `caa3cf6e1b052361aedbee85846fc51d5b3794fd` (PR #276, documentation-only change; based on the baseline source ref)  
**Workflow run:** [CI #2667 / run 49005716168](https://github.com/keng-lap/ai-agent-pc-automation/actions/runs/49005716168)  
**Related issue:** #271

## 1. Executive summary

The repository has a substantial automated test inventory:

- 53 backend pytest test modules under `tests/backend/`.
- 5 frontend unit-test spec files under `src/frontend/src/app/`.
- 7 Playwright E2E spec files under `src/frontend/e2e/`.
- A general Linux-hosted CI workflow and five path-filtered Windows workflows.
- One manually dispatched Gemini live API smoke-test workflow.

This is a **file-level inventory**, not a count of individual test cases. The repository does not expose a single cross-platform test matrix that runs every suite on every pull request.

The exact CI run recorded above completed successfully:
- Backend job: PASS — backend pytest command and Ruff.
- Frontend job: PASS — frontend unit tests, Playwright Chromium E2E, UI quality report/artifact step, and production build.

This successful run validates the checks executed by that workflow on the cited commit. It does **not** establish macOS support, full Windows coverage, live Gemini API availability, or production readiness.

## 2. Reproducible commands

Run from the repository root unless a working directory is specified.

### Backend (Python 3.12 in CI)

```bash
python -m pip install -e "src/backend[dev]"
cd src/backend
APP_ENV=test BACKEND_HOST=127.0.0.1 BACKEND_PORT=8000 FRONTEND_PORT=4200 LOCAL_AGENT_TOKEN=<64-character-test-token> python -m pytest ../../tests/backend
ruff check agent_backend ../../tests/backend
```

The shared test fixture also sets deterministic local environment values and overrides the shared app's session dependency for route tests. Auth-specific tests construct their own configured app.

### Frontend (Node 24 in CI)

```bash
cd src/frontend
npm ci
npm test -- --watch=false
npx playwright install --with-deps chromium
CI=true LOCAL_AGENT_TOKEN=<64-character-test-token> npm run test:e2e
npm run report:ui-quality
npm run build
```

Playwright configuration currently uses Chromium, headless mode, one worker, zero retries, and retains traces on failure. The E2E specs include desktop/mobile viewport and accessibility-oriented coverage; this is not equivalent to testing on native mobile devices or multiple browser engines.

## 3. Test inventory and regression mapping

| Product area | Existing evidence | Baseline assessment |
|---|---|---|
| Chat | `tests/backend/test_chat.py`, `test_conversation_contract.py`; frontend `chat/chat-api.spec.ts` | Core API/contract and frontend API client have named tests. Confirm provider error, bounded history, and multi-user ownership behavior remain covered as implementation evolves. |
| Authentication / TOTP / step-up | `test_auth_api.py`, `test_authenticator.py`, `test_oidc.py`, `test_step_up.py`, `test_totp.py`, `test_windows_secret_storage.py` | Strong named backend coverage; Windows DPAPI-specific execution belongs to Windows workflow, not Ubuntu CI. |
| Approval / authorization | `test_software_approval_api.py`, `test_approval_reservation_store.py`, `test_approval_reservation_worker_queue.py`, `test_policy.py`, `test_security.py` | Named regression modules exist. Preserve exact-action approval, replay protection, reservation lifecycle, and owner scoping. |
| Install / WinGet | `test_software_install_api.py`, `test_software_install_worker.py`, `test_software_staging.py`, `test_software_evidence.py`, `test_software_catalog.py`, `test_winget_adapter.py`, `test_winget_execution.py` and related catalog tests | Broad backend coverage exists. Actual Windows adapter behavior is selectively exercised by Windows CI. Do not interpret mocked/unit coverage as proof of a successful real install on a user's machine. |
| Uninstall | `test_software_uninstall_api.py`, `test_software_uninstall_approval.py`, `test_software_uninstall_approval_store.py`, `test_software_uninstall_plans.py`, `test_software_uninstall_worker.py`; frontend `software-uninstall.spec.ts` | Named backend and frontend regression modules exist. Keep approval, worker lifecycle, and failure handling distinct. |
| Diagnostics | `test_runtime_diagnostics.py`, `test_diagnostics_publisher.py` | Named tests exist. Windows PowerShell/exporter checks run only in the relevant Windows workflow paths. |
| Workflow Builder | Frontend `e2e/workflow-builder.spec.ts` | UI E2E coverage exists. The P0-003 baseline found the Builder is currently a local/in-memory prototype, not a persisted workflow definition or execution engine. There is no production workflow-run regression suite to claim yet. |
| Job Monitor / Jobs | `test_job_lifecycle.py`, `test_job_store.py`, `test_jobs_api.py`; frontend `job-monitor.spec.ts` | Generic job lifecycle and monitor have named coverage. These tests do not establish a Workflow Run / Node Run API. |
| Bundle execution / monitor | `test_bundle_coordinator.py`, `test_software_bundles.py`; frontend coverage to be checked as bundle UX evolves | Backend bundle orchestration has named tests. Keep bundle status/events distinct from generic job and future workflow-run state. |

## 4. CI workflow inventory

### General CI — `.github/workflows/ci.yml`

Triggers on every pull request and pushes to `main` or `feat/P6-609-C-winget-execution`.

- Backend job: Ubuntu latest, Python 3.12, install `src/backend[dev]`, run `pytest ../../tests/backend`, then Ruff.
- Frontend job: Ubuntu latest, Node 24, `npm ci`, frontend unit tests, Playwright Chromium install, E2E, UI quality report, screenshot/scorecard artifact upload, and frontend build.

### Windows-specific workflows

All five workflows use path filters. They are important platform checks, but they are **not unconditional Windows jobs on every PR**.

| Workflow | Main focus | Trigger limitation |
|---|---|---|
| `windows-authenticator.yml` | DPAPI authenticator, step-up/TOTP, selected Windows catalog checks and PowerShell parsing | Only relevant auth/storage/catalog paths and workflow file trigger it. |
| `windows-installer-integrity.yml` | Installer manifest hash and Authenticode integrity checks | Only selected catalog/discovery/staging/evidence/install/diagnostics paths trigger it. |
| `windows-process-containment.yml` | Windows storage, process/job containment, diagnostics and selected install/approval tests; PowerShell/Python acceptance checks | Large but explicit path filter; unrelated changes do not run it. |
| `windows-real-install-frontend.yml` | Frontend unit tests and build on Windows | Only selected app/chat frontend and package files trigger it. |
| `windows-winget-adapter.yml` | WinGet adapter and execution tests on Windows | Only adapter/execution source, test, dependency or workflow paths trigger it. |

### Manual live API smoke test

`.github/workflows/gemini-api-smoke-test.yml` is triggered by `workflow_dispatch`, uses the repository's configured `GEMINI_API_KEY` secret, and calls the live Gemini API. It is not part of ordinary PR CI and should be reported separately from deterministic tests.

## 5. Verified execution evidence

### CI run 49005716168

- Workflow: `CI`, run number 2667.
- Event: `pull_request`.
- Head commit: `caa3cf6e1b052361aedbee85846fc51d5b3794fd`.
- Overall conclusion: **success**.
- Backend job: completed / success. Steps for dependency installation, backend pytest, and Ruff all succeeded.
- Frontend job: completed / success. Steps for dependency installation, frontend unit tests, Playwright Chromium installation, browser E2E (desktop and mobile viewports), UI quality report, screenshot/scorecard artifact upload, and frontend build all succeeded.

The run was attached to documentation-only PR #276. The product source baseline was the same main commit `944d50e9be60e399ccaa638ef225678cb0990518`. This is useful baseline evidence for the general CI workflow, but it is not a new runtime-code change validation.

### Checks not established by this run

- No Windows-specific workflow job is included in this run's two-job CI result.
- No macOS workflow was found in the inspected `.github/workflows/` directory.
- No live Gemini API smoke test result is included.
- No native macOS or Linux desktop runtime acceptance test is established by the Ubuntu-hosted unit/E2E jobs.
- Individual test-case counts and historical flake rates were not derived from the available run summary; do not invent them.

## 6. Known gaps and risks

1. **OS coverage is asymmetric.** The general suite runs on Ubuntu; Windows coverage is split across path-filtered workflows; macOS CI is absent from the inspected workflow inventory.
2. **Path-filter omissions can silently skip platform-specific checks.** Any new Windows-sensitive source or test path must be reviewed against the appropriate workflow filters.
3. **No macOS regression baseline.** macOS-specific secure storage, process management, packaging, installer/update and runtime behavior require a planned native runner and tests before claiming support.
4. **Workflow execution tests do not yet exist as a product suite.** The current Workflow Builder UI E2E does not test durable workflow definitions, versioning, execution scheduling, node lifecycle, event streaming or workflow-run monitoring.
5. **Live provider checks are separate.** Gemini live smoke testing depends on a secret and external service availability; it must not be conflated with deterministic unit tests.
6. **Flake history is not established.** Playwright currently has zero retries and one worker, but a single successful run cannot establish a flake rate. Preserve run IDs and failure artifacts for future trend analysis.
7. **Real-world installation remains environment-dependent.** Adapter tests and CI do not replace controlled acceptance tests on a disposable Windows machine with explicit user approval and observable install/uninstall results.

## 7. Regression gates recommended for future changes

- Chat/provider/API changes: backend chat and conversation-contract tests plus frontend Chat API tests; add provider contract tests when provider abstraction changes.
- Approval/auth/security changes: relevant approval, policy, TOTP, step-up, replay, auth and ownership tests; run Windows authenticator/process-containment workflows when their path filters apply.
- Install/discovery/catalog changes: discovery, evidence, staging, approval, install worker/API, WinGet adapter/execution and catalog suites; require applicable Windows checks for Windows-only behavior.
- Uninstall changes: uninstall API, approval/store/plan/worker tests plus frontend uninstall tests.
- Diagnostics changes: runtime diagnostics and publisher tests plus relevant Windows PowerShell/exporter checks.
- Workflow Builder UI changes: workflow-builder Playwright E2E and frontend unit/build checks.
- Job Monitor changes: jobs API/store/lifecycle backend tests and frontend job-monitor tests.
- Future workflow engine changes: introduce explicit tests for workflow definition validation/versioning, owner/tenant access, execution lifecycle, node retries/timeouts/cancellation, event ordering/retention, correlation IDs, crash recovery and unknown states before enabling production execution.

## 8. Product and security invariants

Regression work must preserve the Product Owner's established decisions:
- Approval must launch the real, explicitly approved operation; no simulated/no-op success path.
- Multi-program processing uses a coherent approval flow, and a failed/unknown item must not prevent later items from being processed.
- Real-install enablement remains configurable per program; switching the setting does not require TOTP.
- Do not add Publisher Verification checks.
- Chat intent or AI-generated workflow drafts must never become approval or execution authorization by themselves.
- Do not broaden execution to arbitrary shell/script commands. Continue using fixed, backend-owned adapters and exact-action authorization.
- Do not conflate generic Background Jobs, Bundle Execution and future Workflow Runs.

## 9. AI-to-AI handoff

### Objective
Use this report as the starting regression baseline for subsequent AI agents and developers.

### Files inspected
- `.github/workflows/ci.yml`
- `.github/workflows/gemini-api-smoke-test.yml`
- `.github/workflows/windows-authenticator.yml`
- `.github/workflows/windows-installer-integrity.yml`
- `.github/workflows/windows-process-containment.yml`
- `.github/workflows/windows-real-install-frontend.yml`
- `.github/workflows/windows-winget-adapter.yml`
- `src/backend/pyproject.toml`
- `src/frontend/package.json`
- `src/frontend/playwright.config.ts`
- `tests/backend/` test module inventory
- Frontend unit/E2E spec inventory
- PR #276 CI run 49005716168 and its two job step summaries

### Next-agent pickup checklist
1. Re-check the current main SHA and this report's evidence before extending it.
2. For each runtime-code change, identify the exact affected suites and applicable path-filtered workflows before editing.
3. Execute local checks when an execution environment is available; record exact command, OS, runtime version, commit SHA and outcome.
4. Inspect failed job logs and artifacts; distinguish product regression, environment failure, external service failure and flaky test.
5. Add missing tests in the same change as the behavior where practical; do not label a gap closed based only on documentation.
6. Propose a separate macOS CI work item and Workflow Engine regression suite; do not silently expand this documentation-only task into implementation.
7. Do not merge this report or dependent PRs without explicit Product Owner approval.

### Scope boundary
This change is documentation-only. It does not modify runtime behavior, CI workflow triggers, test implementation, security policy, platform support claims or product capabilities.
