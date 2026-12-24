# TAX-CLOUD-SAAS-ADR-001 — Separate Cloud Workspace for Tax Report AI

- **Status:** Accepted at product-direction level; detailed deployment and data-processing decisions remain gated.
- **Decision date:** 2026-12-24
- **Product:** Tax Report AI MVP — Thai VAT return ภ.พ.30
- **Parent:** [Epic #348](https://github.com/keng-lap/ai-agent-pc-automation/issues/348)
- **Related:** [TAX-001 #349](https://github.com/keng-lap/ai-agent-pc-automation/issues/349), [TAX-002 #350](https://github.com/keng-lap/ai-agent-pc-automation/issues/350)
- **Supersedes:** No existing local-first decision. This ADR adds a bounded SaaS product plane; it does not supersede the local-first desktop architecture.

## 1. Context

The Product Owner selected accounting firms as the initial market and Cloud SaaS as the deployment direction for Tax Report AI. The existing AI Workforce architecture is explicitly local-first. Its accepted ADRs do not authorize a cloud control plane, remote Agent fleet, centralized execution service, or external customer-data flow.

The Tax Report AI MVP prepares and validates ภ.พ.30 workpapers and exports a review package for a human to file manually. It does not submit returns, pay tax, sign tax forms, or autonomously decide legal tax eligibility.

## 2. Decision

Adopt a **separate Tax SaaS Cloud Workspace / deployment plane**. Reuse only explicitly approved, deployment-neutral domain components and versioned contracts from AI Workforce. Do not convert the existing local PC Automation application or local Agent into SaaS infrastructure.

The separation is logical and security-enforced, not merely a UI or route distinction.

### 2.1 Deployment and trust boundaries

- Tax SaaS is a separately deployable application with its own cloud identity boundary, tenant authorization, data stores, secrets, operational telemetry, backup/restore and release lifecycle.
- The existing local PC Automation deployment remains local-first and retains its current security boundaries and backward compatibility.
- The SaaS must not call local machine-changing capabilities, install/uninstall workers, local privileged helpers, or desktop Agent execution endpoints.
- No inbound remote-control channel from SaaS to a user's desktop is introduced by this decision.
- Shared domain code must not import OS-specific adapters, local machine state, DPAPI, local credentials, or privileged execution services.
- Shared components are reused only after a dependency and security review confirms that they are deployment-neutral.

### 2.2 Domain boundaries

The following are candidate shared domain capabilities, not a claim that they are currently production-ready or SaaS-safe:

- Workflow definitions, versioned node contracts and validation primitives.
- Document metadata and extraction result contracts.
- VAT calculation and reconciliation domain logic.
- Human-review task and audit-event contracts.

Cloud-specific adapters for identity, tenant resolution, document storage, key management, queues, telemetry and retention remain isolated within the Tax SaaS deployment plane. Reuse of Workflow Studio or Node Registry is conditional on verifying their actual implementation and execution semantics; prototype UI nodes must not be represented as executable capabilities.

### 2.3 Tenant and authorization model

The intended ownership hierarchy is:

1. SaaS tenant / accounting firm.
2. Firm users and role assignments.
3. Taxpayer / client owned by the firm.
4. Taxpayer establishment / branch.
5. Tax period, source documents, VAT registers, return draft and export package.

Every read, write, search, export, background task and document access must be authorized against the tenant and relevant client/establishment scope on the server. Client-supplied tenant IDs are never authorization evidence. Cross-tenant access must fail closed and be covered by negative tests.

The detailed roles, delegated client access, multi-firm relationships and conflict-of-interest rules require product discovery before implementation.

## 3. Explicitly not approved by this ADR

This decision does **not** authorize:

- Creating cloud accounts, provisioning infrastructure, enabling paid services, purchasing subscriptions or incurring usage charges.
- Selecting a cloud provider, hosting region, database, object store, key-management service or backup provider.
- Uploading, storing or processing real taxpayer/customer documents or personal/business data.
- Sending documents, extracted text, prompts, logs or other repository/customer data to external AI, OCR, analytics or support providers.
- Enabling public endpoints, production deployment, customer onboarding or production use.
- Selecting a retention period or deleting records before legal, contractual and operational requirements are verified.
- Implementing e-Filing, tax payment, electronic signatures or autonomous tax/legal decisions.

A separate Product Owner decision is required for provider, region/data residency, expected cost envelope, data-processing agreements, privacy notice/consent, external processors, retention/deletion, incident response and production launch.

Until then, discovery and design must use public legal materials, synthetic data and explicitly authorized redacted examples only.

## 4. Data protection and security requirements before implementation

A threat model and data-flow review using the repository's approved template are mandatory before any taxpayer-data processing implementation. At minimum, the design must specify:

- Tenant isolation and authorization checks for every API, job, file, export and audit query.
- Encryption in transit and at rest, key ownership/rotation and secret isolation.
- Private document access; no guessable or permanently public file URLs.
- Malware/file-type/size validation and safe document parsing.
- Prompt-injection and malicious-content isolation for uploaded documents.
- Auditability of source document, extraction, correction, calculation, reviewer decision and export version.
- Retention, legal hold, backup, restore, deletion and deletion-verification behavior.
- Staff least privilege, support access, break-glass controls and incident response.
- Data minimization and redaction of sensitive values from logs and telemetry.
- Processor inventory and explicit data-transfer approval for any external service.

Tax calculation and input-VAT eligibility exceptions remain reviewable and traceable. OCR confidence is not proof of tax eligibility. Section 82/5 judgment-dependent cases must be flagged for a qualified human reviewer, not silently auto-disallowed or approved.

## 5. Options considered

| Option | Summary | Decision |
|---|---|---|
| A. Keep Tax Report AI local-first | Run tax workflows only inside the existing desktop deployment. | Rejected for this product direction because the Product Owner selected Cloud SaaS for accounting firms. |
| B. Separate Tax SaaS workspace | Independent cloud deployment and trust boundary; reuse approved domain packages/contracts only. | **Selected.** |
| C. Convert existing local PC Agent into cloud-controlled infrastructure | Centralized remote execution/control plane for desktop Agents. | Rejected. It expands the attack surface and conflicts with the existing local-first security boundary. |

Option B minimizes coupling and allows SaaS-specific controls without changing the existing desktop product. Its operational cost and provider choices remain unknown and unapproved.

## 6. Consequences and constraints

### Positive

- Enables the selected SaaS direction without silently changing the local desktop product.
- Allows tax-specific tenancy, data lifecycle and audit controls to be designed explicitly.
- Makes reuse of shared domain logic possible while keeping deployment adapters separate.

### Costs / risks

- Requires a distinct SaaS identity, tenancy, storage, operations and security design.
- Shared packages/contracts need dependency review and versioning.
- A separate deployment plane creates additional maintenance and operational work.
- Cost, data residency, privacy obligations and provider suitability remain unresolved.

## 7. Required follow-up work

1. Complete TAX-001 regulatory and accounting-firm workflow traceability, including practitioner validation.
2. Produce a tenant/role/client/establishment authorization matrix and abuse cases.
3. Produce the threat model and end-to-end data-flow diagram before implementation.
4. Compare no-cost/self-hostable and hosted provider options, including realistic monthly cost scenarios; do not provision anything.
5. Verify which existing Workflow Studio, Node Registry, Document Intelligence and Human Review components are genuinely reusable versus prototype-only.
6. Obtain separate Product Owner approval for provider, region, cost ceiling and each external data processor.
7. Create implementation cards only after the above requirements and security boundaries are sufficiently defined.

## 8. Verification status

- Existing local-first ADR conflict: **PASS** — reviewed and retained as the desktop architecture.
- Product direction for a separate Tax SaaS workspace: **ACCEPTED** — Product Owner approved in conversation on 2026-12-24.
- Tenant isolation design: **PENDING**.
- Threat model and data-flow review: **PENDING**.
- Provider, region, cost and processor approval: **PENDING**.
- Cloud provisioning and customer-data processing: **NOT AUTHORIZED**.
- Runtime implementation and tests: **NOT STARTED**.

## 9. Compatibility guarantee

This ADR does not change or authorize changes to the existing local PC Automation behavior, install/uninstall execution, Google OAuth callback, TOTP/WebAuthn step-up, Windows DPAPI, privilege boundaries, ports 4200/8000, or existing local-first deployment. Any future shared-package extraction must preserve these contracts and receive its own scoped review and approval.
