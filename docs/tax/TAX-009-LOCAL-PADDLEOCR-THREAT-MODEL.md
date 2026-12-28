# Threat Model — TAX-009 Local PaddleOCR Runtime

- **Status:** Draft implementation threat model
- **Author:** Coding agent
- **Date:** 2026-12-28
- **Base commit:** `1067a7084d349e6409a24fa43c76f7010d0140c0`
- **Scope:** Optional local PaddleOCR 3.8 runtime factory and image decoder
- **Applicable decisions:** TAX-009 #358; TAX-019 #374 benchmark; local-only/no runtime model downloads

## 1. Intended behavior and non-goals

Create a CPU-only OCR provider from two explicit, pre-provisioned local model directories and adapt predictions to the existing OCRProvider contract. No default model resolution, model download, external service, real taxpayer data, UI, API or automatic tax decision.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Invoice image bytes | May contain taxpayer and commercial data | Process in memory locally; no external transmission or content logging |
| Model directories | Executable model/configuration inputs | Require explicit complete paths; do not auto-discover or download |
| Extracted OCR text/provenance | Used for tax-field candidates | Preserve page/polygon/confidence; keep NEEDS_REVIEW |
| Local machine resources | OCR can consume CPU/RAM | CPU-only; page/file limits remain enforced by InvoiceReader |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Local application caller | Authenticated local process | Explicit model paths and image bytes | No arbitrary path from remote/cloud client |
| Runtime factory | Trusted code, untrusted filesystem state | Validates model folders; constructs predictor | Requires both paths and required artifacts |
| PaddleOCR/PaddleX | Third-party native runtime | Local image -> OCR prediction | Pinned version, CPU, explicit local model dirs, optional modules disabled |
| Model artifacts | Local but integrity not yet independently attested | Model config and weights | Explicit provisioning; no runtime download; distribution review pending |

## 4. Data-flow trace

The caller provides detection and recognition model paths. The factory resolves each path strictly, checks directory/config/weight presence, then imports PaddleOCR lazily and passes both exact local paths to the constructor. The factory disables optional preprocessing modules and sets CPU. The caller supplies image bytes to the provider; Pillow/NumPy decode to RGB in memory; PaddleOCR predicts locally; the existing adapter returns OCR lines with confidence and polygon provenance; InvoiceReader forces OCR-derived results to NEEDS_REVIEW.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Impact | Mitigation / invariant | Test |
|---|---|---|---|---|
| T-01 | Only one model path is set; PaddleOCR resolves a remote/default counterpart | Unapproved network access/model substitution | Require both directories before importing/constructing PaddleOCR | Missing detection/recognition tests |
| T-02 | Directory exists but lacks model artifacts | Unclear initialization or fallback behavior | Require inference.yml and inference.pdiparams | Incomplete-artifact test |
| T-03 | Optional orientation/unwarping modules trigger implicit model resolution | Unexpected model download | Pass all three optional-module flags as false | Constructor-argument test |
| T-04 | Native runtime initialization error leaks local paths | Sensitive filesystem metadata disclosure | Return a sanitized RuntimeError without chaining internals | Constructor error redaction test |
| T-05 | High OCR confidence is treated as tax approval | Incorrect tax data enters downstream workflow | Existing InvoiceReader policy requires NEEDS_REVIEW for every OCR result | End-to-end synthetic reader test |
| T-06 | Malformed/large image exhausts local resources | Availability loss | Existing file/page bounds remain in InvoiceReader; broader pixel/memory isolation remains a deployment gate | Existing reader limit tests; resource isolation NOT VERIFIED |

## 6. Security invariants

- Both explicit local model directories MUST exist and contain the expected inference config and weights before PaddleOCR is imported or constructed.
- The factory MUST NOT select a model name/default, auto-discover a cache, download a model, or create a network client.
- CPU MUST be selected and optional model modules MUST be disabled.
- OCR-derived InvoiceReader results MUST remain NEEDS_REVIEW regardless of confidence.
- No invoice content, OCR text, tax identifiers or amounts may be logged or transmitted externally.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Runtime dependency | Optional lazy import | Add PaddleOCR to default backend dependencies | Avoid large native dependencies on every installation |
| Model selection | Two explicit local directories | Default model names/cache | Fail closed; no implicit downloads |
| Inference device | CPU | Implicit accelerator selection | Reproducible target baseline |
| Optional modules | Disabled | Default preprocessor/orientation models | Prevent additional implicit model resolution |

## 8. Verification plan

| Test ID | Case | Expected result |
|---|---|---|
| T01 | Both model directories complete | Constructor receives both exact paths and CPU flags |
| T02 | Detection or recognition path missing | Fail before constructor invocation |
| T03 | Required model artifact missing | Fail before constructor invocation |
| T04 | Constructor raises with private path | Sanitized exception only |
| T05 | Synthetic high-confidence OCR reaches InvoiceReader | NEEDS_REVIEW and provenance retained |
| T06 | Target Windows 11 with egress disabled | NOT VERIFIED; required before deployment |

## 9. Privacy, logging, and retention

No persistence is added. Images are decoded in memory. The factory emits no logs. OCR text remains in the existing in-process reader result and is not sent to cloud services. Existing temporary handling and parser resource limits remain applicable.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Revisit trigger |
|---|---|---|---|---|
| Model artifact authenticity and redistribution rights not reviewed | Medium / high | Explicit operator provisioning; no automatic download | Product Owner | Before packaging/distribution |
| Runtime no-egress and Windows CPU compatibility not measured | High / high | Keep feature unapproved for real-data use | Product Owner | Target-machine acceptance |
| Native runtime resource isolation not implemented | Medium / high | Existing bounded file/page inputs; no real taxpayer data | Engineering | Before production |

## 11. Review disposition

- [x] Scope and source decisions recorded
- [x] Trust boundaries and data flow documented
- [x] Security invariants are testable
- [x] Negative tests are defined
- [ ] Native Windows/offline evidence complete
- **Disposition:** DRAFT — implementation evidence only; not an independent security review.
