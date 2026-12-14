# AWF-P0-001 — Repository Architecture Map

## Status
**Discovery draft — source paths verified against `main` at inspection time.** This document is read-only architecture discovery for Issue #268. It does not change runtime behavior, expand network exposure, enable new capabilities, or authorize any machine-changing action.

## 1. Product direction and current-state boundary

The Product Owner's current product direction is an AI Workforce application installable and usable on **Windows, macOS, and Linux**. This is a product requirement for the target architecture.

The current repository's approved/source-of-truth documents still describe a **Windows 11, local-first, loopback-only** product:
- [`README.md`](../README.md) describes a local web application and FastAPI backend for an explicitly approved Windows 11 PC.
- [`docs/PROJECT.md`](PROJECT.md) identifies Windows 11 as the target environment and preserves loopback-only architecture.
- [`docs/PHASE-6.md`](PHASE-6.md) binds Phase 6 to Windows 11 local automation and prohibits LAN exposure, public tunnels, cloud control planes, mobile remote PC control, and remote machine selection.
- [`docs/SECURE-DEVELOPMENT-STANDARD.md`](SECURE-DEVELOPMENT-STANDARD.md) repeats Windows 11/local-only boundaries.

**Reconciliation required:** the new requirement means the *application software* must be installable on all three desktop OSes. It does not by itself authorize remote control, LAN access, cloud hosting, a distributed control plane, or changing existing security boundaries. The target architecture and migration path must be documented in an ADR and reconciled with the current source-of-truth documents before implementation work that conflicts with those constraints. Preserve local-first and loopback protections unless the Product Owner separately decides otherwise.

## 2. Current high-level architecture

```mermaid
flowchart TD
  U[User] --> FE[Angular local web UI]
  FE -->|HTTP API via local proxy| API[FastAPI application]
  API --> AUTH[Google OIDC / session / TOTP]
  API --> CHAT[Chat and intent interpretation]
  API --> PLAN[Plan review and approval APIs]
  API --> JOB[Job status API and SQLite stores]
  API --> DISC[Software discovery APIs]
  API --> WORKERS[Bounded install / uninstall workers]
  WORKERS --> WINGET[Windows WinGet adapter]
  API --> DIAG[Runtime diagnostics]
```

This is a **single local application/backend with Windows-oriented machine automation**, not a currently implemented cross-platform Agent fleet or general Workflow Engine.

## 3. Frontend map

| Concern | Verified source | Current responsibility / observation |
|---|---|---|
| Browser application entry | [`src/frontend/src/main.ts`](../src/frontend/src/main.ts) | Angular application bootstrap (configured as Angular application browser entry in `angular.json`). |
| Main shell and workspace composition | [`src/frontend/src/app/app.ts`](../src/frontend/src/app/app.ts), `app.html` | Main standalone component imports Chat-related UI plus Workflow Builder and Job Monitor; navigation and active workspace are composed in the main shell. |
| Chat API contracts | [`src/frontend/src/app/chat/chat-api.ts`](../src/frontend/src/app/chat/chat-api.ts) | Typed HTTP API models for chat, software discovery, install proposals, approvals, jobs and diagnostics. |
| Workflow Builder | [`src/frontend/src/app/workflow-builder/workflow-builder.ts`](../src/frontend/src/app/workflow-builder/workflow-builder.ts), `workflow-builder.html` | Angular standalone visual prototype with node library, canvas, selection and properties. Its documented scope is synthetic in-memory data only. |
| Workflow Builder contract note | [`docs/P6-603-VISUAL-WORKFLOW-BUILDER-PROTOTYPE.md`](P6-603-VISUAL-WORKFLOW-BUILDER-PROTOTYPE.md) | Explicitly excludes backend persistence, execution engine, publish API, scheduling and PC actions; current graph types are frontend-local prototype metadata. |
| Job Monitor | [`src/frontend/src/app/job-monitor/job-monitor.ts`](../src/frontend/src/app/job-monitor/job-monitor.ts), `job-monitor.html` | Existing monitor polls install/uninstall job APIs and the general `/api/jobs` status API; preserve current PC job views when adding workflow runs. |
| Build / serve / tests | [`src/frontend/angular.json`](../src/frontend/angular.json), [`src/frontend/package.json`](../src/frontend/package.json) | Angular CLI application; local dev server binds to `127.0.0.1`; unit and Playwright E2E scripts exist. |
| Frontend technology | [`src/frontend/package.json`](../src/frontend/package.json) | Angular 22, TypeScript 6, RxJS 7, Vitest and Playwright. No desktop-shell/installer dependency is declared here. |

### Frontend observations

- Workflow Builder and Job Monitor are already composed in the existing main app shell; a new standalone product UI is not required by the current layout.
- Workflow Builder is a UX prototype, not a persisted workflow product.
- Job Monitor is real for existing PC jobs, but is not yet a Workflow Engine execution monitor.
- The frontend is a browser application today. The checked package manifest and Angular configuration do not establish a Windows/macOS/Linux desktop installer strategy.

## 4. Backend map

| Concern | Verified source | Current responsibility / observation |
|---|---|---|
| ASGI application / composition root | [`src/backend/agent_backend/main.py`](../src/backend/agent_backend/main.py) | `create_app()` configures FastAPI, middleware, application state, routers, startup/shutdown hooks and local workers. |
| Configuration / host restrictions | [`src/backend/agent_backend/config.py`](../src/backend/agent_backend/config.py) | Loads environment configuration; rejects non-loopback `BACKEND_HOST`; uses Windows `LOCALAPPDATA` for default state location when present and repository fallback otherwise. |
| Authentication | [`src/backend/agent_backend/auth_api.py`](../src/backend/agent_backend/auth_api.py) | Google OIDC session, Master User allowlist, authenticator enrollment and TOTP step-up services. Imports `WindowsDpapiProtector` for encrypted TOTP secret storage. |
| Job status API | [`src/backend/agent_backend/jobs_api.py`](../src/backend/agent_backend/jobs_api.py) | Authenticated read-only `/api/jobs` and `/api/jobs/{job_id}` endpoints, owner-scoped responses and bounded event summaries. |
| Background job architecture | [`docs/P6-601-BACKGROUND-JOB-ARCHITECTURE.md`](P6-601-BACKGROUND-JOB-ARCHITECTURE.md) | Approved planning direction for bounded durable jobs and fixed adapters; not a general-purpose workflow runtime. |
| Software install worker | [`src/backend/agent_backend/software_install_worker.py`](../src/backend/agent_backend/software_install_worker.py) | Bounded WinGet worker; fixed argument list, `shell=False`, exact package/version verification and UNKNOWN handling. |
| Runtime privilege guard | [`src/backend/agent_backend/runtime_privilege.py`](../src/backend/agent_backend/runtime_privilege.py) | Windows token inspection via Win32 APIs; non-Windows currently returns not-elevated rather than implementing a cross-platform privilege policy. |
| Python package / platform dependency | [`src/backend/pyproject.toml`](../src/backend/pyproject.toml) | FastAPI/Uvicorn backend; `pywin32` is conditionally installed on Windows; PyInstaller is an optional build dependency. |

### Backend observations

- [`main.py`](../src/backend/agent_backend/main.py) is the current composition root. It imports and registers fixed routers for authentication, chat, diagnostics, plans, discovery, install/uninstall, approvals, bundles, storage and jobs.
- Existing workers are capability-specific and Windows-oriented; they are not generic Workflow Node executors.
- Authenticator setup currently constructs `WindowsDpapiProtector`. Cross-platform credential protection requires an explicit OS abstraction and separate implementations; it cannot be assumed portable.
- Configuration contains Windows-specific state-directory behavior and a hard loopback host restriction.
- The backend package can be installed as a Python package, but no verified cross-platform desktop packaging/release pipeline was found in the inspected manifests.

## 5. Existing user-visible capability boundaries

| Capability | Current evidence | Classification |
|---|---|---|
| Chat | Main Angular shell + `chat-api.ts` + backend chat router | Implemented; preserve API and interaction behavior |
| Google OIDC / TOTP | [`auth_api.py`](../src/backend/agent_backend/auth_api.py), `authenticator.py`, `step_up.py` | Implemented with Windows DPAPI-backed secret protection |
| Visual Workflow Builder | `workflow-builder/*` and P6-603 prototype document | Prototype; in-memory only |
| General Background Job status | [`jobs_api.py`](../src/backend/agent_backend/jobs_api.py), Job Store and Job Monitor | Implemented for bounded existing job records |
| Software install | WinGet adapter/worker and approval pipeline | Existing bounded Windows capability; retain exact approval and integrity gates |
| Software uninstall | Dedicated API/worker and UI | Existing PC-specific capability; preserve behavior |
| Workflow persistence / execution | No production workflow schema/runtime identified in inspected sources | Not established / further discovery required |
| Desktop application installers | No cross-platform desktop packaging declared in inspected frontend manifest/config | Not established / further discovery required |
| macOS/Linux PC automation | No native OS adapters identified in inspected sources | Not established / further discovery required |

## 6. Platform-specific dependency inventory (initial evidence for #269)

| Area | Evidence | Initial classification | Follow-up |
|---|---|---|---|
| TOTP secret protection | [`auth_api.py`](../src/backend/agent_backend/auth_api.py) constructs `WindowsDpapiProtector` | Windows adapter / portability blocker | Define a platform secret-protector contract and per-OS secure storage implementations. |
| Process privilege inspection | [`runtime_privilege.py`](../src/backend/agent_backend/runtime_privilege.py) uses `ctypes.WinDLL`, Win32 token APIs; non-Windows returns False | Windows adapter; current non-Windows behavior is not equivalent evidence | Specify and test per-OS privilege policy; fail closed on inability to verify where required. |
| Software installation | [`software_install_worker.py`](../src/backend/agent_backend/software_install_worker.py), WinGet adapter/execution modules | Windows-specific capability provider | Keep WinGet behind a Windows provider; separately scope macOS/Linux package providers and their approvals. |
| State directory | [`config.py`](../src/backend/agent_backend/config.py) uses `LOCALAPPDATA` and Windows-oriented directory naming | OS-specific storage adapter | Define per-OS app data roots, ownership, ACL/permission and atomic file semantics. |
| Backend host | [`config.py`](../src/backend/agent_backend/config.py) permits loopback hosts only | Platform-independent security boundary | Preserve loopback by default; no network exposure implied by cross-platform installability. |
| Frontend runtime | Angular browser app; dev server bound to loopback | Shared UI, desktop packaging unresolved | Decide supported desktop shell/package model only after evidence and ADR. |
| Build dependency | PyInstaller optional extra | Candidate packaging mechanism only | Validate per-OS build feasibility, signing, updates and distribution; no conclusion yet. |

This is an initial source-backed inventory, not a complete audit of every platform-specific API. The dedicated #269 card owns the exhaustive scan.

## 7. CI and verification map

- Core workflow: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)
  - Ubuntu backend job: Python 3.12, install `src/backend[dev]`, run `pytest ../../tests/backend`, Ruff.
  - Ubuntu frontend job: Node 24, `npm ci`, frontend unit tests, Playwright Chromium E2E, UI evidence report, frontend build.
- Windows-specific workflows are documented in [`AGENTS.md`](../AGENTS.md); exact path filters and commands must be read from each workflow before deciding applicability.
- The current core CI workflow does not itself establish macOS or Linux desktop packaging or native Agent acceptance.
- Local tests were not run for this documentation-only discovery task. GitHub Actions run `48999861018` (initial PR head `6706572151072d851d0de53b4b290ebcc196425c`) completed successfully for both backend and frontend jobs. Any subsequent commit must be verified again against its own HEAD SHA.

## 8. Important constraints to preserve during migration

1. Keep current Chat, Google OIDC, TOTP, DPAPI, approval, install/uninstall, diagnostics and Job Monitor behavior covered by regression tests.
2. Keep machine-changing operations behind fixed backend-owned tool IDs, strict typed schemas, policy, exact-action approval and fixed dispatch.
3. Do not add arbitrary shell/script execution, dynamic handler selection, automatic elevation or remote-control exposure.
4. Do not add a Publisher Verification check. The Product Owner's 2026-12-04 decision explicitly excludes it; existing artifact integrity controls remain governed by the relevant approved decision.
5. Keep Windows install/uninstall behavior as the first compatibility implementation while introducing OS abstractions.
6. Do not label a node/platform supported until a real implementation and matching platform test exist.

## 9. Architecture questions for subsequent cards

- What is the supported desktop application model: packaged web UI + local backend, native desktop shell, or another locally installed composition?
- Does each installation run its own local Workflow Engine and Agent, or is a separate coordinator required? No remote coordinator is implied by the current approved scope.
- What OS-neutral contracts separate Workflow Engine, Node Registry, capability providers and platform adapters?
- How should secrets be protected on Windows, macOS and Linux while preserving owner isolation and fail-closed behavior?
- What is the packaging, signing, update, rollback and uninstall model per OS?
- Which existing local APIs and data stores can be reused without introducing unsupported persistence or external data flows?

## 10. Evidence and scope

Source inspection for the initial PR revision used base commit `944d50e9be60e399ccaa638ef225678cb0990518`; the PR branch was `docs/AWF-P0-001-architecture-map`. Key inspected paths are linked above. The initial PR head was `6706572151072d851d0de53b4b290ebcc196425c`.

This issue is limited to architecture mapping and documentation. No runtime code, security policy, network binding, provider, credential flow, persistence behavior or PC-changing capability is changed by this document.
