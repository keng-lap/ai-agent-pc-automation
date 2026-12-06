# UI Quality Gate v1.0

**Status:** Approved documentation standard for UI design and implementation tasks.  
**Owner:** Product Owner  
**Primary design reference:** The approved application design decisions, design tokens, shared components, and Product Owner-approved visual requirements maintained in this repository. No external design or AI evaluation service is required.

## 1. Purpose and boundary

Use one stable rubric to evaluate the implemented application UI against the approved in-repository design requirements. The evaluator must inspect fresh screenshots of the **running application**, not award points from design descriptions, source code, mockups, or the implementer's claims alone.

This document defines an evaluation and remediation process. It does **not** add or call Gemini or any other external AI provider, authorize sending repository data or screenshots to an external service, create credentials, change required CI, or authorize automatic edits/merges. UI capture and evaluation use local Playwright evidence, the in-repository rubric, and repository CI. No external AI API, reviewer integration, or provider credential is part of this workflow.

The evaluator is advisory. Evaluation must not call an external AI provider or upload evidence outside the repository workflow. Deterministic tests, accessibility checks, build results, and human Product Owner acceptance remain separate evidence. A score is not a security review and must never be represented as one.

## 2. Score model (100 points)

Award whole or half points only where evidence supports them. Score every category; do not redistribute points between categories.

| Category | Weight | What to inspect |
|---|---:|---|
| Visual Hierarchy | 15 | Primary/secondary action prominence (4); grouping and scan order (4); emphasis and information hierarchy (4); state/status distinction (3) |
| Color & Contrast | 10 | Text/background contrast (4); semantic color meaning (2); approved palette/token consistency (2); visible focus/disabled states (2) |
| Typography | 10 | Clear type hierarchy (3); legibility at target sizes (3); line length and line spacing (2); font/weight consistency (2) |
| Spacing & Alignment | 10 | Grid and alignment (4); consistent spacing scale (3); component padding and density (3) |
| Component Consistency | 10 | Shared component consistency (4); variant/state consistency (3); icon style/meaning (1); design-token use (2) |
| Navigation & Usability | 10 | Information architecture (3); clear labels (2); discoverability (2); orientation and feedback (3) |
| Information Density | 10 | Signal-to-noise balance (4); grouping and prioritization (3); empty/loading/error-state clarity (3) |
| Responsive Design | 10 | Layout adaptation (4); no blocking overflow/clipping (2); readability and touch usability (2); breakpoint consistency (2) |
| Interaction & Feedback | 10 | Interaction-state clarity (3); action confirmation/feedback (3); keyboard/focus behavior (2); loading/error/disabled behavior (2) |
| Professional Polish | 5 | Alignment and finishing detail (2); image/icon quality (1); micro-detail consistency (1); coherent product finish (1) |
| **Total** | **100** | |

### Scoring rules

- Each deduction must cite an observable defect and its evidence: screen/page, viewport, theme, state, and screenshot or test reference.
- Do not infer behavior from a static image. Keyboard navigation, focus order, hover, transitions, validation, and screen-reader behavior require an appropriate interaction/accessibility test. If not tested, mark that evidence **NOT VERIFIED**; do not award assumed points.
- Check contrast with measured values where possible. Target WCAG 2.2 AA: 4.5:1 for normal text and 3:1 for large text and applicable non-text UI boundaries. A visual guess is not a contrast measurement.
- Evaluate only applicable approved themes and supported viewports, but record any omitted combination as NOT VERIFIED.
- If a category lacks enough evidence, mark it NOT VERIFIED and the overall gate cannot PASS. Do not turn missing evidence into a zero or a guessed score.
- Report both category points and category percentage. A category passes only when it earns at least 90% of its allocated weight.
- Overall score is the sum of category points, with no rounding up to pass.

## 3. Quality Gate — all conditions required

A UI review is **PASS** only when all conditions are true:

1. Total score is **strictly greater than 95/100**.
2. Every category earns at least **90% of its allocated points**.
3. There are **zero unresolved Critical defects**.
4. Required screens, supported viewports, themes, and interaction states have evidence; no required item is NOT VERIFIED.
5. The review uses fresh screenshots from the current implementation commit.
6. The scorecard identifies the exact commit, test/run, capture set, evaluator, rubric version, and review date.

A score of exactly 95.0 is FAIL. Any missing evidence is NOT VERIFIED, never PASS.

### Defect severity

- **Critical:** A core task cannot be completed, primary content/action is inaccessible or unusable, or a defect causes a serious user-impacting failure. Must be fixed before PASS.
- **Major:** Materially impairs comprehension, navigation, accessibility, responsive use, or a key workflow. Must be fixed or explicitly dispositioned by the Product Owner; it still prevents PASS when it violates a gate condition.
- **Minor:** Local visual inconsistency or polish issue with limited workflow impact. Record and prioritize; it may remain only if all score thresholds and other gate conditions still pass.

## 4. Evidence and capture protocol

1. Use the existing Playwright setup and supported test environment to launch the application and capture the **rendered UI**. Do not use hand-authored mock screenshots as implementation evidence.
2. Capture every in-scope primary screen at the supported desktop and mobile viewport sizes defined by the project tests. Include each approved theme and representative empty, loading, success, validation, and error states where applicable.
3. Keep the approved in-repository design requirements as the visual reference. Map each evaluated application screen to the relevant in-repository design decision, component, or token; do not penalize intentional, documented implementation constraints as if they were accidental deviations.
4. Attach the capture set to the corresponding GitHub Actions run/PR as an artifact when the workflow supports it. Store the scorecard (Markdown or machine-readable JSON) with the task's review evidence. Do not commit bulky generated screenshots into source directories by default.
5. Name evidence consistently, for example: `<screen>__<theme>__<viewport>__<state>.png`. Include the commit SHA in the artifact/scorecard metadata.
6. A screenshot from an older commit, a different environment, or an earlier run is not valid evidence for the current review.

## 5. Evaluation and remediation loop

1. **Capture:** run the relevant Playwright flows and collect fresh screenshots and interaction/accessibility evidence.
2. **Reference:** compare the implementation with the approved in-repository design decisions, shared components, and design tokens.
3. **Evaluate:** score all 10 categories using the rubric; cite evidence for every deduction; list Critical/Major/Minor defects.
4. **Prioritize:** fix Critical defects first, then Major defects, then the lowest-scoring categories below 90%, then remaining improvements. Preserve approved design intent.
5. **Implement:** the UI implementation agent makes scoped changes on the task branch. The evaluator does not silently edit the product or its own scorecard.
6. **Re-capture:** rerun affected Playwright flows and capture fresh evidence after each meaningful change. Re-evaluate all categories affected by the change and perform a regression review of the full screen set.
7. **Repeat:** continue until every Quality Gate condition passes or a genuine blocker requires Product Owner direction.
8. **Human approval:** present the scorecard, evidence links, unresolved defects, and changed screens to the Product Owner. Only after explicit approval may the approved UI work be translated into Agile backlog items and implementation scope.

The implementation agent must not be the sole evaluator of its own work. Prefer a separate evaluator/review instance. If a genuinely separate evaluator is unavailable, disclose that limitation and mark independent evaluation NOT VERIFIED; do not claim independent review.

## 6. Required scorecard output

Every review must produce:

- Repository, branch, commit SHA, PR/run URL, capture timestamp, environment, rubric version, and evaluator identity (if known).
- Evidence inventory: screens, themes, viewports, states, and any missing combinations.
- A 10-row category table with earned points, maximum points, percentage, PASS/FAIL/NOT VERIFIED, and evidence-backed rationale.
- Overall weighted score and explicit Quality Gate decision.
- Defect register with severity, screen/viewport/state, evidence reference, user impact, and recommended correction.
- Prioritized remediation list and the exact items to re-capture/re-test.
- Explicit limitations; never fabricate an evaluator, model, test, screenshot, or result.

## 7. Reusable evaluator prompt

Use this as an internal review instruction for an authorized independent evaluator operating within the approved repository workflow. Supply only the in-repository design requirements and fresh implementation screenshots/test evidence. Do not call an external AI API/provider or upload evidence externally. Do not supply secrets, tokens, personal data, or unrelated repository content.

> You are an independent Senior UI/UX Auditor. Evaluate the **rendered application**, not the implementation agent's claims. Use **UI Quality Gate v1.0** and its exact 10-category, 100-point rubric and weights. Compare the supplied fresh screenshots with the approved in-repository design requirements. Inspect all supplied themes, viewports, screens, and states.
>
> Score every category separately. For each deduction, cite the exact screenshot, screen, viewport, theme, state, visible element, and user impact. Never invent evidence or assume behavior that a screenshot cannot prove. Mark missing interaction/accessibility evidence NOT VERIFIED. Measure contrast when possible and report the measured ratio and affected text/UI element.
>
> Identify Critical, Major, and Minor defects. Give actionable, prioritized corrections without changing approved design intent. Do not inflate scores, redistribute category weights, round a failing score upward, or declare PASS because the design looks attractive.
>
> **PASS only if** total score is strictly greater than 95/100, every category is at least 90% of its allocated points, there are zero unresolved Critical defects, and all required evidence is present and verified. Exactly 95/100 is FAIL. Missing evidence is NOT VERIFIED and cannot PASS.
>
> Return the required scorecard, evidence inventory, category scores, weighted total, defect register, remediation plan, limitations, and a final PASS / FAIL / NOT VERIFIED decision. You are an evaluator, not an approver; do not edit code, alter evidence, create backlog items, or claim Product Owner approval.

## 8. Change control

- Keep this rubric versioned. Changes to category weights, thresholds, evidence requirements, or PASS conditions require explicit Product Owner approval.
- A rubric change must not be applied retroactively to make an earlier failing review pass.
- This standard does not replace existing frontend design, accessibility, test, CI, secure-development, or Product Owner approval requirements.
