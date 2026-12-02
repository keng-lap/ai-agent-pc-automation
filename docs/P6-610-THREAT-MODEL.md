# Threat Model — P6-610 Multi-source Software Discovery

- **Status:** Draft — implementation gate
- **Author:** OpenAI coding assistant
- **Reviewer:** Pending independent review
- **Date:** 2026-12-01
- **Base commit:** b86e5cd1b10f04af29be2aee666a378f0825fc36
- **Scope:** Read-only metadata discovery from fixed WinGet, Chocolatey, Scoop and npm endpoints, plus bounded official-publisher evidence lookup.
- **Applicable decisions:** docs/PHASE-6.md; docs/P6-601-TRUSTED-SOFTWARE-DISCOVERY.md; docs/P6-604-TRUSTED-DISCOVERY.md; GEMINI.md; AGENTS.md.

## 1. Intended behavior and non-goals
Search additional registries only after WinGet has no suitable candidate; return source-attributed metadata and evidence limitations. No downloads, package scripts, install commands, staging, approval creation, queue writes, worker calls, or Windows machine changes.

## 2. Assets and security objectives
| Asset | Why it matters | Required protection |
|---|---|---|
| Local host integrity | Discovery must not alter the PC | No process execution, download, or filesystem write |
| Install authorization boundary | Search results must not authorize installs | Keep existing WinGet approval/install path unchanged |
| Source identity/evidence | Wrong package/source can lead to unsafe future action | Immutable provenance and exact source IDs |
| Network trust | Malicious endpoints/redirects can control responses | Fixed HTTPS origins, no user-selected URLs, bounded requests |
| Credentials and diagnostics | Upstream responses/errors may contain sensitive data | No credentials in logs; bounded sanitized error codes |
| Availability | Malicious responses can exhaust resources | Timeouts, size limits, concurrency and rate limits |

## 3. Actors and trust boundaries
| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| User/browser | Untrusted | Natural-language product query | Strict backend schema; no source/URL authority |
| Gemini/model | Untrusted | Search hints only | Never supplies package ID, URL, publisher, hash, or source evidence as trusted facts |
| Discovery API | Trusted policy boundary | Canonical query -> candidates | Fixed routes, schemas, source selection rules |
| Source adapters | Trusted code, untrusted remote data | HTTPS metadata responses | Fixed hosts, timeouts, response bounds, parsing validation |
| External registries | Untrusted evidence providers | Package metadata | Source-specific normalization; no trust upgrade from listing alone |
| Publisher sites/repos | External vendor-controlled claims | Identity/release evidence | Exact host validation and cross-check; still not proof of harmlessness |
| Installer/approval/worker | Side-effect boundary | Not reachable from this task | No imports/calls from discovery adapters into side-effect handlers |

## 4. Data-flow trace
User query -> authenticated discovery API -> strict normalization -> WinGet search -> if no suitable match, fixed secondary source adapters -> bounded HTTPS metadata -> strict parsing -> immutable candidate schema -> UI. The candidate remains a display/research object only. No candidate is passed to approval, staging, queue, or worker paths.

## 5. Threats and abuse cases
| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Model/user injects arbitrary URL or registry | Untrusted query | SSRF, credential leak, local service access | Fixed origins; no URL fields accepted | N-01 | Search text can influence remote query only |
| T-02 | Registry metadata lies about publisher/version/hash | Malicious or compromised package maintainer | Misleading candidate | Preserve source and evidence; default CONDITIONAL; no install-ready result | N-02 | Metadata can still mislead user |
| T-03 | Redirect to attacker-controlled host | Remote server response | SSRF or untrusted content | Reject redirects by default; test 3xx | F-03 | Some legitimate sources may be unavailable |
| T-04 | Huge/slow/malformed response | Malicious/upstream fault | Memory/CPU exhaustion or API stall | Timeouts, streamed byte caps, strict parser, result caps | B-01/F-04 | Bounded provider latency |
| T-05 | npm appears as desktop app source | Ambiguous intent | Wrong product/install method | npm only for explicit Node.js/developer-tool intent | N-03 | Intent classifier ambiguity; fail closed |
| T-06 | Chocolatey package script executes during lookup | Unsafe implementation | Arbitrary code execution | Never fetch/execute package scripts or call choco | N-04 | Package metadata cannot prove script safety |
| T-07 | Scoop bucket manifest is treated as trusted code | Untrusted bucket metadata | Future arbitrary execution | Fixed allowlisted bucket; parse metadata only; no evaluation | N-05 | Manifest claims remain untrusted |
| T-08 | Duplicate names collapse different editions/products | Similar names | Wrong candidate selection | Preserve exact IDs; dedupe only with strong identity match | B-02 | Similar display names can confuse users |
| T-09 | Discovery result reaches install approval/worker | Accidental wiring | Unauthorized install | Separate candidate type; zero-call spy tests; existing WinGet install contract untouched | I-01 | None if isolation tests hold |
| T-10 | Source outage incorrectly appears as NOT FOUND | Partial failures | Misleading absence claim | Per-source status and aggregate partial/unavailable state | F-05 | External availability varies |
| T-11 | Forged or malformed search-all response is rendered as trusted evidence | Backend/proxy defect or compromised response | Misleading source/trust display or incorrect selection | Validate the complete response and fixed HTTPS source hosts; fail closed with no candidate actions | FE-N-02 | Browser validation is presentation defense only |
| T-12 | Scoop/npm candidate is passed to WinGet discovery or install endpoints | UI wiring or forged event | Cross-source identity confusion and unauthorized install proposal | Separate candidate type; allow manifest discovery only for a returned WinGet package ID; secondary selection is metadata-only | FE-N-03 | Backend remains authoritative |
| T-13 | Model-suggested npm source enables npm search for a desktop request | Confused deputy between model and user intent | Unwanted registry query and misleading package matches | Derive `explicit_node_intent` only from explicit Node/npm wording in the original user message | FE-N-01 | Client signal is a search hint, never install authority |
| T-14 | Upstream exception text or stack details are serialized in discovery response | Malformed source response or internal exception | Internal paths/details exposed to user | Do not serialize exception text; return only fixed status/source codes and assert response excludes a synthetic traceback | API-N-01 | Server logs retain only allowlisted failure categories |

## 6. Security invariants
- No discovery request accepts an arbitrary URL, host, repository, bucket, or registry.
- All source adapters use fixed HTTPS origins, bounded timeouts, response sizes, and result counts.
- No redirects are followed by default.
- Remote metadata is untrusted and cannot self-assert VERIFIED publisher status.
- npm is unreachable for generic Windows desktop-app intent.
- Chocolatey scripts, Scoop manifests, npm lifecycle scripts, and package binaries are never downloaded or executed.
- Candidate results cannot be passed to existing approval, staging, queue, or worker APIs.
- Frontend schema validation requires `install_authorized: false`, coherent orchestration status, exact source identity, and source-specific fixed HTTPS hosts before rendering candidates.
- Only a candidate whose source is `microsoft-winget-source2` and whose exact package ID appears in the validated result may enter WinGet manifest discovery.
- Selecting a Scoop/npm candidate performs no API call; it only reveals bounded metadata and limitations.
- `explicit_node_intent` is derived from the original user text, never from model output or candidate metadata.
- API responses MUST NOT include exception messages, stack traces, paths, or other exception-derived strings; source failures use a fixed status and source code.
- Partial source failure is reported as partial/unavailable, never silently as NOT FOUND.
- Existing WinGet install approval digest and worker behavior remain unchanged.

## 7. Design decisions
| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Fallback | WinGet first; secondary sources only on no suitable match | Search every registry for every request | Minimize outbound calls and ambiguity |
| Trust | All non-WinGet community results default CONDITIONAL | Treat registry listing as verification | Catalog presence is not publisher trust |
| npm | Explicit developer-tool intent only | Generic fallback | npm is not a desktop-app catalog |
| URLs | Fixed backend-owned origins | User/model-provided endpoints | Prevent SSRF |
| Side effects | Discovery-only | Auto-download/install | No capability expansion |
| Frontend intent | Pass npm intent only for explicit Node/npm wording in the user's original message | Trust Gemini's suggested source | Provider output is untrusted and cannot authorize broader search |
| Secondary selection | Display selected metadata and limitations without calling install APIs | Coerce secondary source IDs into WinGet IDs | Prevent cross-source identity confusion |

## 8. Verification plan
| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| P-01 | WinGet exact candidate | Return WinGet only; do not call fallback | Backend unit tests |
| P-02 | No WinGet candidate | Query enabled secondary sources | Backend unit tests |
| N-01 | Query contains URL/host injection | No arbitrary host request | HTTP spy |
| N-02 | Missing or conflicting publisher/hash | CONDITIONAL/BLOCKED, never VERIFIED | Adapter tests |
| N-03 | Desktop app query | npm adapter called zero times | Spy |
| N-04 | Chocolatey script payload | No package content fetch or execution | HTTP/process spies |
| N-05 | Unknown Scoop bucket | Rejected; no network call | HTTP spy |
| I-01 | Candidate result returned | Zero approval, staging, queue, worker calls | Integration spies |
| FE-P-01 | User submits an explicit npm/Node.js request | Search-all receives explicit intent; metadata candidates render with source, version and limitations | Frontend unit + HTTP client tests |
| FE-P-02 | User selects a WinGet candidate | Existing exact-package manifest/discovery path runs | Existing frontend regression tests |
| FE-N-01 | Desktop request without explicit Node/npm intent | `explicit_node_intent=false`; npm is shown as skipped | Frontend unit test |
| FE-N-02 | Response claims install authorization or has malformed/untrusted source URL | Fail closed; no candidate action or side-effect API call | Frontend unit test |
| FE-N-03 | User selects Scoop/npm candidate | Metadata is selected; zero manifest, proposal, approval, download or install calls | Frontend unit test |
| API-N-01 | Secondary source throws an exception containing synthetic traceback/private text | Response contains only fixed source/status codes and no exception text | Backend endpoint/orchestrator tests |
| B-01 | Oversized/slow payload | Bounded failure | Failure injection |
| B-02 | Same name, different IDs | Preserve separate candidates | Normalization tests |
| F-03 | Redirect response | Reject without following | HTTP fake |
| F-04 | Invalid/truncated JSON | Source-specific unavailable result | HTTP fake |
| F-05 | One or more source outages | Partial status, not false NOT_FOUND | Multi-adapter fake |

## 9. Privacy, logging, and retention
Only bounded query metadata and safe source status/error codes may be logged. Do not log raw user prompts, full upstream bodies, package script content, credentials, tokens, or sensitive machine inventory. No new persistence or retention.

## 10. Residual risks and decisions required
| Risk | Severity / confidence | Compensating control | Owner | Expiry / revisit trigger |
|---|---|---|---|---|
| Registry metadata may be malicious or outdated | Medium / High | Conditional status; no installation | Product Owner | Before any future source-specific installer adapter |
| Official-site identity matching may be incomplete | Medium / High | Do not auto-verify; show source evidence | Product Owner | Before any VERIFIED status |
| Independent A4 review pending | High / High | Keep feature read-only and unmerged until review | Reviewer | Before PR approval/merge |

## 11. Review disposition
- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow reviewed
- [x] Threats and abuse cases covered
- [x] Security invariants are testable
- [x] Negative tests are defined
- [ ] Platform-specific evidence identified (no host mutation expected; CI and local API tests required)
- [x] Residual risks and approvals explicit
- **Disposition:** PENDING INDEPENDENT REVIEW
- **Reviewer rationale:** This is a read-only discovery task. No package execution or installation authority is introduced.
