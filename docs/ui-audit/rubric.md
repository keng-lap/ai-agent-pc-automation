# UI Review Rubric — UI Quality Gate v1.0

This file mirrors the **canonical 10-category, 100-point rubric** in `docs/UI-QUALITY-GATE.md`. If the two documents ever differ, stop and reconcile them; do not use the legacy six-category rubric.

| Category | Weight | Assessment criteria |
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

## Scoring and evidence rules

- Award whole or half points only where evidence supports them. Score every category; do not redistribute points.
- Every deduction must cite an observable defect with screen/page, viewport, theme, state, and screenshot or test reference.
- Do not infer behavior from a static image. Keyboard navigation, focus order, hover, transitions, validation, and screen-reader behavior require appropriate interaction/accessibility tests. Otherwise mark the evidence **NOT VERIFIED**.
- Measure contrast where possible. Target WCAG 2.2 AA: 4.5:1 for normal text and 3:1 for large text and applicable non-text UI boundaries. Visual guesses are not measurements.
- Evaluate all applicable approved themes, supported viewports, and representative states. Record omitted combinations as **NOT VERIFIED**.
- If a category lacks enough evidence, mark it **NOT VERIFIED**; the overall gate cannot PASS.
- Report category points and category percentage. Each category must earn at least 90% of its allocated weight.
- Overall score is the exact sum; do not round up.

## Quality Gate

A formal **PASS** requires every condition:
1. Total score strictly greater than 95/100.
2. Every category at least 90% of its allocated weight.
3. Zero unresolved Critical defects.
4. All required screens, supported viewports, themes, and interaction states verified.
5. Fresh screenshots from the current implementation commit.
6. Scorecard records commit, PR/run, capture timestamp, environment, rubric version, evaluator, and evidence.

Exactly 95.0 is FAIL. Missing evidence is NOT VERIFIED, never PASS. The implementation agent must not be the sole evaluator. If an independent evaluator is unavailable, explicitly record independent evaluation as **NOT VERIFIED**.

## Defect severity

- **Critical:** Core task cannot be completed safely, primary content/action is inaccessible or unusable, or a serious user-impacting failure exists.
- **Major:** Materially impairs comprehension, navigation, accessibility, responsive use, or a key workflow.
- **Minor:** Local visual inconsistency or polish issue with limited workflow impact.

A numerical score never overrides a Critical defect.
