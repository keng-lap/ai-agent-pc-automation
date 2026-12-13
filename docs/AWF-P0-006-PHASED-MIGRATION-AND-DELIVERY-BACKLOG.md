# AWF-P0-006 — Phased Migration Plan and Dependency-Based Delivery Backlog

**Status:** Draft delivery proposal; no implementation card is Ready or Sprint-committed.  
**Parent:** #258 Architecture Discovery & Product Baseline  
**Related epic:** #259 Cross-Platform Application Foundation  
**Architecture input:** P0-005 proposal in PR #278 (not yet accepted).  
**Scope:** Delivery sequencing, dependency map and AI-ready candidate cards only. No runtime, packaging, CI or platform behavior changed.

## 1. Executive delivery strategy

Deliver AI Workforce as one installable product across Windows, macOS and Linux, without a big-bang rewrite. Preserve the existing Windows PC Automation behavior as the compatibility baseline while introducing OS-neutral contracts and native providers incrementally.

Use a gated, evidence-based sequence:

1. **Accept architecture and product decisions.** Reconcile P0-001 through P0-005; explicitly accept, revise or defer each ADR. No implementation begins while target boundaries remain disputed.
2. **Establish contracts and regression gates.** Define platform ports, capability semantics, workflow identity boundaries and cross-platform test strategy without changing runtime behavior.
3. **Extract Windows compatibility providers.** Move existing Windows behavior behind interfaces with no reduction in security or user-visible behavior.
4. **Prove Linux and macOS foundations independently.** Build small native proof-of-concepts for storage/secrets, process supervision, lifecycle and packaging. Select platform release order using evidence and product demand.
5. **Enable platform capabilities incrementally.** Each capability is released only when native implementation, permission handling, security tests, installer and recovery behavior pass on that OS.
6. **Deliver Workflow Runtime as a separate product workstream.** Do not confuse Workflow Runs with existing Background Jobs or Bundle Execution. Workflow execution must consume registered capabilities and explicit approval policies.
7. **Commercialize per OS.** Release readiness includes install/upgrade/rollback/uninstall, update integrity, diagnostics, support, documentation and real-device acceptance.

This sequence intentionally allows different capability levels by OS. “Cross-platform” means a truthful per-OS capability matrix, not forced feature parity or silent fallback.

## 2. Dependency and release gates

| Gate | Entry dependency | Exit evidence | Blocks |
|---|---|---|---|
| G0 Architecture baseline | P0-001..P0-005 reviewed | Product Owner decision log; accepted/revised/deferred ADRs; reconciled source evidence | All platform implementation |
| G1 Contract foundation | G0 accepted | Versioned ports and schemas; contract tests; ownership and failure semantics | Adapter extraction |
| G2 Windows compatibility | G1 | Native Windows CI proves behavior/security parity; regression baseline maintained | Linux/macOS capability parity work |
| G3 Platform proof-of-concepts | G1; G2 informs provider contracts | Reproducible Linux and macOS POCs with lifecycle/security/packaging comparison | Platform selection |
| G4 Native platform foundations | G3 decision and prioritized OS | Per-OS secure storage, process, lifecycle and CI evidence | Enabling side-effecting capabilities |
| G5 Capability enablement | G4 | Each capability has provider self-check, policy/approval, native tests and honest UI state | Platform feature release |
| G6 Workflow Runtime | G1 and G5 capability contracts | Versioned definitions/runs/nodes, durable state, event/monitoring, recovery and approval tests | Production workflow execution |
| G7 Commercial release | G4-G6 as applicable | Per-OS release checklist, real-device acceptance, support/update/recovery evidence | General availability |

**Hard rules**
- No candidate below G0 is Ready. A card may be refined in Backlog while architecture review is pending.
- No Sprint commitment is implied by a candidate estimate.
- No platform capability is advertised as Available until its native acceptance evidence passes.
- Keep the existing Windows install/approval behavior and regression suite intact.
- No arbitrary shell/script execution, automatic elevation, plaintext secret fallback, or authorization inferred from capability availability.
- Preserve the Product Owner decisions: no Publisher Verification check; per-program real-install toggle without TOTP for toggling; approved real installs must launch the actual install; AI-generated workflows remain drafts and never self-approve or self-execute.
- No PR is merged by this task.

## 3. Proposed delivery cards

These are candidate cards, not created issues yet. Create them only after reviewing this backlog and reconciling any already-existing issue so that work is not duplicated.

### P1 — Contract and Windows foundation

#### C01 — Accept target architecture and record Product Owner decisions
- **Outcome:** One approved architecture baseline and explicit decision log.
- **Scope:** Review P0-001..P0-005; reconcile PR #274-#278 evidence; decide ADR-001..ADR-007; assign owners to unresolved product decisions.
- **Acceptance:** Every ADR marked Accepted / Revised / Deferred with rationale; unresolved decisions have owner and due gate; no conflicting discovery evidence remains untracked.
- **Estimate:** 3 SP.
- **Dependencies:** #268, #269, #270, #271, #272; Product Owner review.
- **Platforms:** All.
- **Gate:** G0. Blocks all implementation cards.

#### C02 — Define versioned platform ports and capability contract
- **Outcome:** Stable OS-neutral contracts for platform providers and capability discovery.
- **Scope:** SecureStateStorage, SecretProtector, ProcessSupervisor, PrivilegeInspector, SoftwareInstaller, DesktopLifecycle, Updater and Notification; capability status/reason/permission/version semantics.
- **Acceptance:** Typed schemas, compatibility/version policy, error/unknown semantics, provider conformance tests and examples for Windows/Linux/macOS; discovery remains read-only and separate from authorization.
- **Estimate:** 8 SP.
- **Dependencies:** C01; ADR-002/003/005 accepted.
- **Platforms:** All.
- **Gate:** G1.

#### C03 — Define Workflow Definition/Run/Node Run contracts
- **Outcome:** Workflow lifecycle is separate from Background Job and Bundle Execution.
- **Scope:** Versioned graph schema, node registry, ownership, run/node states, event/log contract, correlation to existing jobs, retention and unknown-outcome semantics.
- **Acceptance:** API/data contract and migration note; contract tests; no reuse of generic Job ID as Workflow Run ID; AI-generated output is draft-only.
- **Estimate:** 8 SP.
- **Dependencies:** C01; ADR-004/007 accepted; C02 capability contract.
- **Platforms:** All.
- **Gate:** G1; may proceed in parallel with C02 only after C01.

#### C04 — Extract Windows compatibility adapters without behavior change
- **Outcome:** Existing Windows-specific implementations sit behind the accepted ports.
- **Scope:** Storage/secrets, privilege inspection, process containment and WinGet integration; preserve existing approval and install flow.
- **Acceptance:** Existing Windows tests pass; new provider conformance tests pass on Windows; no weakened security or changed install semantics; feature flags are not used to hide missing implementation.
- **Estimate:** 13 SP.
- **Dependencies:** C02; G1 complete.
- **Platforms:** Windows.
- **Gate:** G2.

### P2 — Native platform foundations

#### C05 — Build Linux native foundation proof-of-concept
- **Outcome:** Evidence that the selected Linux distributions can support secure local state, secret protection, process lifecycle and packaging.
- **Scope:** Compare supported secret-store integrations and permission behavior; process supervision; app lifecycle; packaging format options; CI runner feasibility.
- **Acceptance:** Reproducible POC on named Linux distribution/version; threat/limitations notes; no plaintext fallback; installation, launch, upgrade and uninstall demonstrated; decision record recommends supported baseline.
- **Estimate:** 8 SP.
- **Dependencies:** C01, C02; C04 contract findings.
- **Platforms:** Linux.
- **Gate:** G3.

#### C06 — Build macOS native foundation proof-of-concept
- **Outcome:** Evidence for macOS secure storage, process lifecycle, packaging and distribution requirements.
- **Scope:** Keychain-backed secret protection, app state permissions, process supervision, desktop lifecycle, signing/notarization implications and CI runner feasibility.
- **Acceptance:** Reproducible POC on named macOS version; native secret storage and permission tests; packaging/signing path documented; known limitations and operational cost recorded.
- **Estimate:** 8 SP.
- **Dependencies:** C01, C02; C04 contract findings.
- **Platforms:** macOS.
- **Gate:** G3.

#### C07 — Establish per-OS CI and provider conformance matrix
- **Outcome:** CI validates contracts and native behavior on every supported OS.
- **Scope:** Linux/macOS runners, Windows regression preservation, OS/architecture matrix, artifact retention and test categorization.
- **Acceptance:** Required checks cover each claimed supported OS; provider conformance suite runs on native runners; unsupported runner/test states are visible, not silently skipped.
- **Estimate:** 5 SP.
- **Dependencies:** C02, C04, C05, C06; platform runner availability.
- **Platforms:** All.
- **Gate:** G4.

#### C08 — Implement native secure state and secret protection
- **Outcome:** Production-grade per-OS local state and secret protection.
- **Scope:** Implement only the providers selected by C05/C06; migration, key lifecycle, backup/restore, permission and failure handling.
- **Acceptance:** Native security tests pass; fail-closed behavior proven; no plaintext fallback; data migration/recovery tested; capability stays unavailable until prerequisites pass.
- **Estimate:** 13 SP per platform provider (split into separate OS cards when prioritized).
- **Dependencies:** C02, C05/C06, C07; G0-G4 accepted.
- **Platforms:** Linux and macOS initially; Windows parity tests retained.
- **Gate:** G4-G5.

#### C09 — Implement process supervision and privilege inspection providers
- **Outcome:** Safe fixed-executable process lifecycle and truthful privilege state per OS.
- **Scope:** Fixed executable/argv, environment allowlist, timeout, cancellation, process-tree containment, output redaction and explicit unknown/unsupported privilege states.
- **Acceptance:** Native containment tests, adversarial argv/environment tests, timeout/cancellation tests and no shell concatenation; unknown privilege state fails closed for protected operations.
- **Estimate:** 13 SP per platform provider (split by OS).
- **Dependencies:** C02, C05/C06, C07.
- **Platforms:** All.
- **Gate:** G4-G5.

### P3 — Product capabilities and commercial release

#### C10 — Define and implement per-OS software installer providers
- **Outcome:** Explicit install/uninstall capability per OS with consistent approval and monitoring contracts.
- **Scope:** Provider-specific package discovery/staging/execute/post-condition verification; preserve WinGet Windows provider; evaluate Linux/macOS package sources separately.
- **Acceptance:** Exact-action approval binds package/provider/version; actual installation launches only after approval; each item outcome is isolated and next eligible item continues after FAILED/UNKNOWN; no Publisher Verification check; post-condition evidence and job correlation are recorded.
- **Estimate:** 13 SP per OS provider.
- **Dependencies:** C02, C04, C08, C09, C07; product source policy decision.
- **Platforms:** Windows/Linux/macOS.
- **Gate:** G5.

#### C11 — Select desktop host and production packaging strategy
- **Outcome:** Evidence-based desktop host and installer decision for each OS.
- **Scope:** Compare host candidates for lifecycle, loopback API authentication, crash isolation, accessibility, bundle size, signing, update/rollback, maintenance and platform support.
- **Acceptance:** Working POC on prioritized OS; decision matrix and threat analysis; reproducible install/upgrade/uninstall; explicit Product Owner selection; packaging is not treated as solved by Python bundling alone.
- **Estimate:** 8 SP.
- **Dependencies:** C01, C05, C06; ADR-006 decision.
- **Platforms:** All.
- **Gate:** G3-G4.

#### C12 — Implement Workflow Runtime and Workflow Monitor
- **Outcome:** Users can save/version workflows, run them through registered capabilities and monitor truthful execution.
- **Scope:** Definition persistence, validation, publish/activation, run scheduler, node lifecycle, events/logs, recovery, cancellation and monitor UI.
- **Acceptance:** Workflow Run/Node Run IDs distinct from Jobs/Bundles; owner-scoped APIs; replay/recovery and unknown outcome tests; AI drafts require user review and explicit activation; no arbitrary script nodes or auto-execution.
- **Estimate:** 21 SP, split into contract/store/runtime/monitor stories before sprinting.
- **Dependencies:** C03, C02, C05-C09 as required by enabled nodes; G1 and capability-specific G5.
- **Platforms:** All supported platforms.
- **Gate:** G6.

#### C13 — Commercial release readiness per OS
- **Outcome:** Supportable, updateable release with clear platform support commitments.
- **Scope:** Signing, release channels, update/rollback, uninstall/data retention, diagnostics, support documentation, licensing if approved, accessibility and real-device acceptance.
- **Acceptance:** OS-specific release checklist passes; reproducible artifacts and checksums; upgrade/rollback/uninstall tested; diagnostics are bounded/redacted; support and incident process documented; only validated capabilities marketed.
- **Estimate:** 13 SP per OS release.
- **Dependencies:** C07-C12 as applicable; commercial policy decisions.
- **Platforms:** Each release OS separately.
- **Gate:** G7.

## 4. Parallel workstreams

After G0 is accepted:
- **Contract stream:** C02 and C03 can run in parallel with separate owners.
- **Windows preservation stream:** C04 follows C02 and can run while Linux/macOS POCs are being planned.
- **Platform POC stream:** C05 and C06 can run in parallel if native hardware/runners and reviewers are available.
- **CI stream:** C07 starts when provider contracts and first POCs are sufficiently stable; do not add empty matrix jobs that create false coverage.
- **Workflow stream:** C03 can progress independently of packaging, but production runtime C12 must wait for capability and persistence contracts.
- **Commercial stream:** C11 can compare desktop-host options after architecture acceptance; final per-OS release work waits for native POCs.

No parallel stream may edit the same adapter or contract without an agreed ownership boundary and integration plan.

## 5. Sprint planning policy

- Sprint length: 14 days, consistent with the existing Project #1 plan.
- Pull only cards with accepted dependencies, named owner, bounded scope, test environment and explicit acceptance evidence.
- Do not treat story points as hours or promise a delivery date from points alone.
- Keep candidates in Backlog until G0 and their direct dependencies are satisfied.
- Sprint candidates are recommendations only; no Sprint is committed by this document.
- Split any card larger than 8 SP before implementation unless the team records a reason and intermediate acceptance gates.
- Each card must include objective, non-goals, files/contracts likely affected, dependencies, acceptance criteria, test commands/environments, risks, rollback and AI-to-AI handoff notes.

## 6. AI-to-AI handoff

### Current verified state at authoring
- P0-001 PR #274, P0-002 PR #275, P0-003 PR #276, P0-004 PR #277 and P0-005 PR #278 are separate draft/unmerged discovery artifacts.
- P0-005 proposes the target architecture but is not approved.
- P0-005 CI run 49100794239 was still running at last inspection: backend job passed; frontend unit tests passed and browser E2E was in progress. Recheck the exact head before making any CI claim.
- P0-006 is issue #273; do not create a duplicate issue.
- Parent epic #258 and platform epic #259 remain open.

### Next-agent pickup checklist
1. Recheck PR #274-#278 current head SHAs, draft state and exact-head CI.
2. Reconcile any changed source baseline since P0-001..P0-005.
3. Ask Product Owner to review P0-005 ADRs; do not treat the proposal as approved.
4. Review this candidate backlog against existing issues before creating any card; update existing cards instead of duplicating.
5. Assign each implementation card only after its dependency gate passes.
6. Keep Windows behavior/security intact and preserve explicit Product Owner preferences listed in Section 2.
7. Record test commands, native runner/device, CI run IDs, evidence and residual risks in every PR.
8. Do not merge PRs or enable new runtime capabilities without explicit Product Owner approval.

## 7. Acceptance checklist

- [x] Migration sequence and release gates defined.
- [x] Candidate backlog includes outcomes, scope, estimates, dependencies, platform applicability and acceptance criteria.
- [x] Parallel workstreams and Sprint policy defined.
- [x] Existing Windows PC Automation is retained as a compatibility baseline.
- [x] Product and security invariants recorded.
- [x] AI-to-AI handoff and current state included.
- [ ] P0-005 architecture decisions accepted/revised/deferred by Product Owner.
- [ ] Candidate cards reconciled with existing issue tracker and created/updated without duplicates.
- [ ] Delivery backlog approved by Product Owner.
