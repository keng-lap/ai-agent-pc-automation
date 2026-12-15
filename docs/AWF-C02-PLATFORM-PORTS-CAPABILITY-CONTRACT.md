# AWF-C02 — Versioned Platform Ports and Capability Contract

**Status:** Contract v1.0 proposal  
**Scope:** OS-neutral provider boundary only; no native provider implementation or runtime wiring.

## Contract rules

- The contract version is explicit (1.0). Breaking schema or protocol changes require a new major contract version; additive optional fields may be introduced compatibly.
- Platform identifiers are windows, macos, and linux.
- Capability states are AVAILABLE, UNAVAILABLE, NEEDS_PERMISSION, DEGRADED, and UNKNOWN.
- A capability result is an observation, not authorization. Policy, identity, exact-action approval, owner scoping, and execution remain backend responsibilities.
- Discovery is read-only: it must not prompt for permission, elevate, create resources, execute commands, or mutate host state.
- UNKNOWN, missing providers, malformed results, and unsupported operations fail closed. Callers must not silently substitute a weaker provider or infer permission from AVAILABLE.
- Reason codes are stable uppercase identifiers. Human-readable messages are diagnostic only and must not contain secrets or sensitive host data.
- Provider conformance tests using fakes validate the contract shape only; they do not establish native OS support.

## Platform ports

agent_backend.platform_ports defines Protocol boundaries for:

| Port | Responsibility | Security boundary |
|---|---|---|
| SecureStateStorage | Read/write/delete application state by logical key | Provider owns OS-specific storage protection; no plaintext fallback |
| SecretProtector | Protect/unprotect bytes for an explicit purpose | Provider must fail closed if native protection is unavailable |
| ProcessSupervisor | Start, inspect and terminate a bounded process | Caller supplies a fixed executable and argument vector; no shell string or arbitrary script API |
| PrivilegeInspector | Observe current privilege and elevation capability | Inspection never elevates or authorizes an action |
| SoftwareInstaller | Invoke an approved artifact/installation identifier | Exact approval and policy checks remain outside the provider |
| DesktopLifecycle | Request application shutdown/restart | No automatic elevation or policy bypass |
| Updater | Check and stage an approved update | Staging is not approval or installation |
| Notification | Deliver a user-facing notification | Notifications do not authorize actions |

These Protocols intentionally avoid importing Windows APIs or pretending a platform-neutral interface proves equivalent OS behavior. Concrete adapters will be introduced in later, platform-specific work after the relevant proof-of-concept and conformance gates.

## Capability snapshot

A snapshot includes contract version, host platform, observation time, and named capability statuses. Each status includes state, provider identity/version, and an optional structured reason.

Consumers must distinguish:
- AVAILABLE: provider reports the capability is usable; policy approval is still required.
- UNAVAILABLE: capability is not present or cannot be used.
- NEEDS_PERMISSION: an explicit user/system permission prerequisite remains.
- DEGRADED: provider exists but reports a constrained or partial mode.
- UNKNOWN: no trustworthy conclusion is available; treat as unavailable for safety-sensitive operations.

## Explicit non-goals

No changes to existing Windows execution, storage, approval, privilege, process-containment, installation, or uninstall paths. No Publisher Verification. No arbitrary shell/script execution, automatic elevation, plaintext secret fallback, or AI-generated workflow auto-publish/approve/execute behavior.