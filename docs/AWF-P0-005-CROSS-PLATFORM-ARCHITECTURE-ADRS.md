# AWF-P0-005 — Target Cross-Platform Architecture and ADRs

**Status:** Product Owner architecture decisions recorded. ADR-001–005 and ADR-007 are ACCEPTED; ADR-006 is DEFERRED pending a focused proof-of-concept. This records architecture direction only and does not authorize runtime implementation.  
**Baseline source:** `main` at `944d50e9be60e399ccaa638ef225678cb0990518`; P0-003 discovery merged as `235737f9317964aa3e6881bf8df2c3532f21384d`.  
**Related discovery:** #268 / PR #274 (P0-001), #269 / PR #275 (P0-002), #270 / PR #276 (P0-003), #271 / PR #277 (P0-004)  
**Parent issues:** #258, #259, #260, #272  
**Scope:** Architecture and decision records only. No runtime, packaging, OS adapter, CI or security behavior changes.

## 1. Executive architecture direction

Build AI Workforce as a **local-first, installable desktop product with a shared OS-neutral product core and explicit native platform adapters**.

The target is one product experience installable on Windows, macOS and Linux. Each installation owns its local UI, backend/API, workflow runtime, local Agent services, operational data and platform capability adapters. The architecture does not require a cloud control plane, remote Agent fleet, LAN listener or centralized execution service.

Use a modular monolith for the initial cross-platform product rather than splitting the application into independently deployed microservices. Keep process boundaries explicit where privilege separation or crash isolation requires them, but do not introduce network services between local modules without evidence.

The existing Angular frontend and FastAPI backend remain the migration starting point. Existing Windows PC Automation is retained as a Windows capability provider behind stable contracts, not rewritten as generic workflow logic.

**Decision boundary:** The Product Owner has accepted the architecture decisions recorded below. This does not claim that macOS/Linux installers or native automation currently work, and it does not authorize implementation. Implementation still requires separately scoped cards, acceptance criteria and explicit authorization.

## 2. Current-state evidence and constraints

The inspected source baseline is Windows-first:

- Angular 22 browser UI and FastAPI backend run as a local application. No desktop-shell or cross-platform installer dependency is declared in the inspected frontend manifest.
- Backend composition currently occurs in `agent_backend.main`; existing install/uninstall workers and WinGet integrations are capability-specific.
- `config.py` enforces loopback-only binding and currently uses `LOCALAPPDATA` on Windows, with a repository-local fallback elsewhere. The fallback is not a production per-user state-root design.
- `platform_storage.py` defines a narrow secure-storage interface with Linux and Windows implementations; macOS is explicitly rejected pending reviewed native protections.
- Authentication/secret protection includes Windows DPAPI and Windows-specific file/ACL APIs.
- Runtime privilege inspection uses Win32 APIs; non-Windows behavior is not equivalent native privilege verification.
- Workflow Builder is an in-memory UX prototype. There is no production Workflow Definition or Workflow Run API established by discovery.
- Generic Background Jobs and Bundle Execution exist and must remain distinct from future Workflow Runs.
- Current CI is Ubuntu-based for general backend/frontend checks, with path-filtered Windows workflows. No macOS CI workflow was found in the inspected workflow tree.

Source evidence is detailed in the P0-001, P0-002, P0-003 and P0-004 discovery artifacts. P0-001 (#274), P0-002 (#275) and P0-003 (#276) are merged. P0-004 (#277) remains a separate draft PR; its regression/CI findings are referenced as supporting evidence but are not represented as merged.

## 3. Target architecture

```mermaid
flowchart TB
  USER[Local user]
  subgraph APP[AI Workforce installed on one desktop OS]
    HOST[Desktop host / launcher / lifecycle]
    UI[Shared Angular UI]
    API[Local application API / composition root]
    CORE[OS-neutral product core]
    CHAT[Chat and AI orchestration]
    WF[Workflow Definition and Workflow Runtime]
    JOB[Background Job subsystem]
    CAP[Capability Registry and Policy]
    AGENT[Local Agent service]
    DATA[Local operational stores]
    subgraph PORTS[Platform capability ports]
      STORAGE[Secure Storage]
      SECRET[Secret Protection]
      PROCESS[Process and Privilege]
      INSTALL[Software Install / Uninstall]
      NOTIFY[Notifications]
      UPDATE[Updater]
    end
    subgraph ADAPTERS[OS-specific adapters]
      WIN[Windows adapters]
      MAC[macOS adapters]
      LNX[Linux adapters]
    end
  end
  USER --> HOST
  HOST --> UI
  UI --> API
  API --> CORE
  CORE --> CHAT
  CORE --> WF
  CORE --> JOB
  CORE --> CAP
  CORE --> AGENT
  CORE --> DATA
  CAP --> PORTS
  PORTS --> WIN
  PORTS --> MAC
  PORTS --> LNX
```

### 3.1 Deployment and trust boundaries

- One local installation is the default deployment unit. UI and backend communicate through authenticated loopback APIs or an equivalent private in-process boundary selected by the desktop host ADR.
- The backend is the authority for identity, policy, approvals, capability selection, job creation and execution dispatch. The frontend and model are untrusted request sources.
- The Workflow Runtime consumes validated, versioned workflow definitions and dispatches only registered capability IDs through backend-owned adapters.
- The Local Agent is a bounded local execution component. It is not a remote-control listener or arbitrary command runner.
- Local operational stores remain on the device and are protected by the OS-specific storage adapter. Chat persistence is a separate decision and is not implied by job persistence.
- No LAN/public binding, cloud coordinator, remote trigger, multi-device fleet or remote machine selection is introduced by this architecture proposal.

### 3.2 OS-neutral core

The OS-neutral core owns product semantics and must not import Win32, DPAPI, WinGet, macOS frameworks, Linux-specific syscalls or shell-specific behavior.

Core modules:
- Workflow Definition: canonical schema, validation, immutable versions and compatibility metadata.
- Workflow Runtime: scheduling/dispatch lifecycle, dependency graph, state transitions, bounded retries/timeouts and event production.
- Node Registry: stable node/capability IDs, versioned input/output schemas and platform requirements.
- Capability Registry: reports capabilities available on this installation and their readiness/permission state.
- Policy and Approval: exact-action authorization, owner binding, policy evaluation and audit requirements.
- Job/Run coordination: keep Workflow Run, Node Run, Background Job and Bundle Execution identities separate, with explicit correlation links.
- AI orchestration: model output is an untrusted draft/intent; validate it into a typed object before saving or proposing execution.
- UI/API contracts: platform-independent response shapes; expose capability availability without leaking OS internals or secrets.

### 3.3 Platform adapter ports

Define narrow interfaces before adding a new platform implementation. Initial ports:

| Port | Contract responsibility | Existing evidence / migration |
|---|---|---|
| SecureStateStorage | Private app state directory, atomic files, SQLite database and sidecar protection, owner isolation | Reuse the existing SecureStorageAdapter seam; retain Linux/Windows implementations only after contract review; macOS remains unavailable until reviewed. |
| SecretProtector | Protect/unprotect user-bound secrets with explicit key lifecycle and fail-closed errors | Extract DPAPI use behind an interface; implement separate native Windows/macOS/Linux providers. Never fall back to plaintext. |
| ProcessSupervisor | Start fixed executable/argv, environment allowlist, timeout, cancellation, process-tree containment and result capture | Move Windows Job Object/Win32 logic behind a provider; do not use shell concatenation or model-supplied command strings. |
| PrivilegeInspector | Return explicit privilege state, evidence and unsupported/unknown result | Replace non-Windows “not elevated” assumptions with native implementations or an explicit unsupported/unknown capability. Never infer safe privilege state. |
| SoftwareInstaller | Discover, stage, approve, execute and independently verify a specific package using a provider-specific contract | Keep WinGet as Windows provider. Add macOS/Linux providers as separate product capabilities with their own source evidence, policy and acceptance tests. |
| DesktopLifecycle | Start/stop local backend and UI, health readiness, crash handling and single-instance policy | New port; desktop host/packaging decision is still open. |
| Updater | Verify signed update metadata/artifacts, stage, apply, rollback and report version | New port; do not let self-update bypass integrity or approval policy. |
| Notification | Local OS notification and user-visible execution status | Optional capability; unavailable state must be explicit. |

Every port returns typed results such as `SUPPORTED`, `UNSUPPORTED`, `DEGRADED`, `NEEDS_PERMISSION`, or `UNKNOWN` where appropriate. Do not represent unsupported as success or as a silent no-op.

## 4. Platform capability model

A platform name alone is not a capability guarantee. Each installation discovers capabilities at startup and refreshes them after relevant permission, dependency or OS changes.

Proposed capability record:
- `capability_id`: stable backend-owned identifier.
- `contract_version`: compatible interface version.
- `provider_id`: selected native provider.
- `provider_version`: implementation version.
- `status`: `AVAILABLE`, `UNAVAILABLE`, `NEEDS_PERMISSION`, `DEGRADED`, or `UNKNOWN`.
- `reason_code`: allowlisted machine-readable explanation.
- `required_permissions`: declarative permission names, never secret values.
- `supported_operations`: explicit operation IDs.
- `constraints`: bounded typed limits and platform/architecture support.
- `last_verified_at`: timestamp and verification source.

Rules:
1. Capability discovery is read-only and must not request elevation or modify the machine.
2. A capability is AVAILABLE only after provider self-check and required dependency/permission checks pass.
3. Execution rechecks critical preconditions; cached availability is not authorization.
4. The UI may display unavailable features and explain prerequisites, but cannot override provider state.
5. Unknown provider or schema versions fail closed.
6. A workflow node must declare required capability IDs and minimum contract versions. The runtime validates them before queueing and again before execution.
7. Cross-platform workflow definitions may be shared, but a run is bound to the local platform and its resolved provider versions.

## 5. Workflow contracts and lifecycle separation

The production workflow model is OS-neutral:

- **Workflow Definition** — immutable, validated graph/version and typed configuration.
- **Workflow Run** — one execution of one exact definition version, owner and parameter digest.
- **Node Run** — one node's attempt/state/output reference within a Workflow Run.
- **Background Job** — bounded asynchronous operation owned by an existing capability adapter (for example, install/uninstall).
- **Bundle Execution** — existing multi-item software operation with its own parent/child semantics.

Do not reuse one identifier or state machine for these entities. A Workflow Node may create or reference a Background Job through an explicit correlation contract; it does not turn the Job into a Workflow Run.

Node types are registered contracts, not arbitrary code. Each node declares:
- Stable node type ID and version.
- Strict input/output JSON schema and size limits.
- Required capability IDs and minimum versions.
- Side-effect classification and approval policy.
- Timeout, concurrency and retry semantics.
- Redaction and output retention rules.
- Cancellation and unknown-outcome semantics.

AI-generated workflows are drafts. They must pass backend schema, graph, capability, policy and safety validation. They require user review and explicit publish/activation. AI generation never approves, publishes, starts or grants privileges by itself.

## 6. Security architecture invariants

1. Preserve local-first, loopback-only network exposure by default. Cross-platform installability does not authorize LAN or cloud access.
2. Keep all machine-changing operations behind authenticated backend policy, exact-action approval, immutable action binding, fixed capability IDs and independent post-condition verification.
3. Do not introduce arbitrary shell, BAT, PowerShell, terminal, Python or user-authored script nodes as general-purpose execution.
4. No automatic elevation. Privilege requirements are capability-specific and must be explicit and user-approved where applicable.
5. Secret storage must be OS-native, owner-bound and fail closed. No plaintext fallback or weaker generic permission fallback.
6. Keep user/session/tenant ownership checks in the backend. Frontend state is never an authorization boundary.
7. Model/provider outputs are untrusted data. They cannot select executable paths, arbitrary arguments, adapters, secrets or approval outcomes.
8. Preserve Windows security controls during migration; do not reduce Windows guarantees to match the weakest platform.
9. Do not add Publisher Verification checks. Existing artifact-integrity controls and the Product Owner's explicit decision remain in force.
10. Operational audit, bounded/redacted logs, retention and deletion semantics are part of every side-effecting adapter contract.

## 7. Proposed Architecture Decision Records

### ADR-001 — Local-first modular monolith
**Decision proposal:** Keep one locally installed application with a modular backend and explicit local service boundaries. No cloud control plane or remote Agent fleet in the initial cross-platform milestone.

**Rationale:** Reuses the current Angular/FastAPI composition and local job model, minimizes operational dependencies, preserves local ownership of execution and avoids premature distributed-system complexity.

**Rejected for initial milestone:** Microservices and remote coordinator; they add deployment, identity, network and data-flow complexity without a current product requirement.

**Trade-offs:** A modular monolith requires disciplined module boundaries and can become tightly coupled if imports/contracts are not enforced. Separate processes may still be introduced for privilege/crash isolation when justified.

**Migration:** Extract ports and module contracts first; do not split deployments as part of the first OS port.

**Status:** ACCEPTED by Product Owner.

### ADR-002 — OS-neutral core with native adapter ports
**Decision proposal:** Core workflow, policy, approval and job semantics must not import OS APIs. Native behavior is provided through explicit, versioned ports and per-OS providers.

**Rationale:** Prevents Windows APIs leaking into Workflow Engine and allows capability-specific platform support.

**Rejected:** Scattered `sys.platform` branches across business logic; a single generic adapter that silently degrades security; copying Windows behavior into other OSes without native review.

**Trade-offs:** More interfaces and provider tests; each platform feature may ship at different capability levels.

**Migration:** Extract current Windows secret, privilege, process, storage and WinGet behavior behind ports without changing behavior. Add adapters incrementally.

**Status:** ACCEPTED by Product Owner.

### ADR-003 — Capability discovery is separate from authorization
**Decision proposal:** Runtime capability discovery reports support/readiness only. Policy and exact-action approval independently authorize every side effect.

**Rationale:** A platform having a provider installed does not mean a user approved an operation or that current evidence remains valid.

**Rejected:** Treating capability availability as permission or allowing AI to bypass missing capability checks.

**Trade-offs:** UI must handle partial platform support and explain unavailable features.

**Migration:** Add a typed capability catalog and map existing Windows features; no machine changes during discovery.

**Status:** ACCEPTED by Product Owner.

### ADR-004 — Workflow contracts are OS-neutral and distinct from Jobs
**Decision proposal:** Define Workflow Definition, Workflow Run and Node Run separately from Background Job and Bundle Execution. Workflow nodes invoke registered capabilities through typed contracts.

**Rationale:** Supports reusable workflows and truthful monitoring without overloading existing job APIs.

**Rejected:** Reusing `/api/jobs` as the Workflow Run API or embedding WinGet/Windows behavior in generic nodes.

**Trade-offs:** Additional schemas, stores, lifecycle states and correlation logic; requires a dedicated implementation and regression suite.

**Migration:** Complete API/data contract and schema versioning before implementing production execution.

**Status:** ACCEPTED by Product Owner.

### ADR-005 — Native security adapters fail closed
**Decision proposal:** Each OS must implement and pass an explicit security contract for state storage, secret protection, process containment and privilege inspection before a capability is marked available.

**Rationale:** Cross-platform support must not weaken the existing Windows security posture.

**Rejected:** Plaintext fallback, generic best-effort permissions, silently treating unsupported privilege inspection as unprivileged, or reusing Linux filesystem logic on macOS without review.

**Trade-offs:** Some features remain unavailable on an OS until a native implementation and tests are complete.

**Migration:** Keep existing Windows providers; validate Linux provider; design and review macOS secure storage/secret protection before enabling authentication or durable operational stores there.

**Status:** ACCEPTED by Product Owner as a security architecture invariant. Native platform implementations still require platform-specific review and tests before enablement.

### ADR-006 — Packaging and desktop host are separate decisions
**Decision proposal:** Establish a packaging boundary now, but defer the concrete desktop host (for example, native webview shell versus packaged browser/local service) until a focused comparison validates lifecycle, signing, updates, accessibility, platform support, bundle size, maintenance and security.

**Rationale:** The existing frontend is browser-based and the backend is Python. Choosing a shell without validating process lifecycle, local API authentication, installer signing and update behavior would prematurely lock the product.

**Rejected:** Treating PyInstaller alone as a complete desktop installer/update solution; assuming the current Angular dev server is a production desktop host.

**Trade-offs:** A follow-up decision is required before the first commercial installer milestone.

**Migration:** Define a host-neutral lifecycle interface and per-OS packaging pipeline requirements. Compare candidates in a separate task with a working proof-of-concept and security review.

**Status:** DEFERRED by Product Owner. Select the desktop host and packaging approach only after a focused, evidence-based proof-of-concept and security/lifecycle comparison.

### ADR-007 — Local operational data with explicit data classes
**Decision proposal:** Keep operational Job/Workflow data local and owner-scoped. Treat Chat history, AI provider data, secrets, audit records and operational logs as separate data classes with separate retention and access rules.

**Rationale:** Existing Job persistence approval does not authorize persisting chat prompts/responses or unrestricted machine transcripts.

**Rejected:** One shared unrestricted event/log store for all data.

**Trade-offs:** More explicit schemas and retention controls.

**Migration:** Reuse the secure SQLite storage seam where appropriate, but define each domain schema and retention policy separately.

**Status:** ACCEPTED for separating operational data classes and defining explicit owner-scoped retention/access rules. Chat persistence and retention remain a separate unresolved Product Owner decision; this ADR does not authorize durable Chat history.

## 8. Migration sequence

| Stage | Work | Exit condition |
|---|---|---|
| 0 — Architecture acceptance | Record accepted/deferred ADR decisions and reconcile discovery evidence | ADR-001–005 and ADR-007 accepted; ADR-006 deferred; P0-001/002/003 merged; P0-004 remains a separate draft evidence artifact |
| 1 — Contract foundation | Define platform ports, capability schema, Workflow Definition/Run/Node Run contracts and ownership boundaries | Contract tests and versioning policy exist; no runtime side effects |
| 2 — Windows compatibility adapter | Move current Windows behavior behind ports without weakening behavior | Existing Windows regression suites pass on native Windows CI |
| 3 — Linux foundation | Native state/secret/process/packaging implementations and Linux CI | Each enabled capability has native tests and a reproducible installer |
| 4 — macOS foundation | Native secure storage/secret/process/packaging implementations and macOS CI | Each enabled capability has native tests and a reproducible signed/notarized installer as required |
| 5 — Workflow Runtime | Implement versioned workflow execution and monitor contracts over capability registry | End-to-end run, node state, events, recovery and approval tests pass |
| 6 — Commercial release | Install/update/uninstall, signing, release channels, diagnostics, support and recovery acceptance | Per-OS release checklist and real-device acceptance complete |

The order of Linux/macOS delivery should be set by product prioritization after platform proof-of-concepts. This document does not promise feature parity on the same date. The product may show a capability matrix and ship OS-specific subsets, but must never label an unimplemented capability as supported.

## 9. Open decisions and explicit deferrals

1. **Desktop host and installer UX — DEFERRED (ADR-006):** compare viable candidates in a focused proof-of-concept covering lifecycle, signing, updates, accessibility, security, platform support and maintenance before selection.
2. **Initial non-Windows release order — OPEN:** prioritize Linux, macOS or parallel foundations after platform proof-of-concepts and product validation.
3. **Organization workflow sharing — PRODUCT DIRECTION ACCEPTED:** organization-level sharing is the intended product scope. The initial architecture remains local-first with no cloud control plane; service, identity, synchronization and hosting design require a separately scoped decision before implementation.
4. **Chat persistence and retention — OPEN:** decide separately whether Chat remains ephemeral or gains durable history, with explicit owner binding, retention, deletion and provider-data policy.
5. **Commercial launch capability set — OPEN:** prioritize non-Windows workflow design/run/monitor, software installation, diagnostics and notifications based on customer validation.
6. **Support and update channels — OPEN:** define release channels, update cadence, support and recovery commitments before commercial release.

No implementation should infer answers to these open items. The accepted architecture decisions above remain in force while these delivery choices are evaluated.

## 10. Acceptance checklist

- [x] Target deployment and module boundaries proposed for all three desktop OSes.
- [x] OS-neutral core and OS-specific adapter boundaries defined.
- [x] Existing Windows automation retained as a compatibility provider.
- [x] Workflow contracts separated from Windows APIs and existing Background Jobs.
- [x] Capability discovery separated from authorization.
- [x] Security, secret, update, packaging and install boundaries documented.
- [x] ADRs include rationale, rejected alternatives, trade-offs and migration notes.
- [x] Product Owner architecture decisions recorded: ADR-001–005 and ADR-007 accepted; ADR-006 deferred.
- [x] P0-001 (#274), P0-002 (#275) and P0-003 (#276) discovery evidence merged and reconciled.
- [x] P0-004 (#277) identified as a separate draft evidence artifact; no claim that it is merged.
- [x] Remaining delivery decisions are explicitly listed as open or deferred with an owner/next action.
- [ ] Implementation authorization granted in a separate task.

## 11. AI-to-AI handoff

### Objective
Review and finalize the target cross-platform architecture without implementing runtime changes.

### Inspected evidence
- Main source baseline at initial discovery: `944d50e9be60e399ccaa638ef225678cb0990518`.
- P0-003 merged commit: `235737f9317964aa3e6881bf8df2c3532f21384d`.
- P0-001 repository architecture map on branch `docs/AWF-P0-001-architecture-map`.
- P0-002 OS dependency inventory on branch `docs/AWF-P0-002-os-dependency-inventory`.
- P0-003 Chat/Workflow/Monitor contracts: PR #276 merged; branch `docs/AWF-P0-003-chat-workflow-monitor-contracts`.
- P0-004 Regression/CI baseline on branch `docs/AWF-P0-004-regression-ci-baseline`.
- Existing background-job architecture and Workflow Builder prototype notes.
- Source modules: `config.py`, `main.py`, `platform_storage.py`, `authenticator.py`, `runtime_privilege.py`, WinGet adapter and related tests/workflows.

### Next-agent pickup checklist
1. Treat ADR-001–005 and ADR-007 as accepted architecture direction; ADR-006 remains deferred pending focused POC.
2. Keep P0-004 PR #277's draft/merge state distinct from the already merged P0-001/P0-002/P0-003 evidence.
3. Validate the capability schema against concrete Windows, Linux and macOS examples, including unsupported/unknown states.
4. Validate Workflow Definition/Run/Node Run/Background Job/Bundle identity and correlation boundaries.
5. Run architecture/security review before implementation. Identify exact files and migration steps for the first adapter extraction.
6. Create separate implementation cards for platform ports, native secure storage, process supervision, packaging/desktop host proof-of-concept, per-OS CI, and Workflow Runtime contracts.
7. Preserve the Product Owner's explicit decisions: no Publisher Verification check; no TOTP for toggling per-program real-install setting; real approved installs must execute; AI-generated workflows never self-approve or self-execute.
8. Do not treat architecture acceptance as implementation authorization; do not merge implementation work or enable runtime capabilities without explicit Product Owner approval.

### Scope boundary
Documentation only. No source code, dependencies, CI, packaging, installers, network exposure, permissions, secrets, job schemas, workflow execution or machine-changing behavior is changed.
