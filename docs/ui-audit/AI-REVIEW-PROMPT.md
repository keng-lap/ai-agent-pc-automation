# Local UI Review Checklist

Review the supplied screenshots for the **AI Agent PC Automation** Angular application. The product is a local-first Windows automation control surface intended to be professional, calm, trustworthy, operational, and understandable to Thai-speaking non-developers.

## Mandatory constraints
1. Use only local/repository-approved evidence and the canonical 10-category rubric in `docs/UI-QUALITY-GATE.md` and `rubric.md`.
2. Do not call an external AI provider or upload screenshots/repository content outside the approved repository workflow.
3. Review only what is visible. Do not infer hidden behavior, API correctness, authorization, or runtime safety.
4. Check Thai-first language, Thai glyph clipping, mixed Thai/English wrapping, and technical identifiers.
5. Evaluate navigation, page purpose, primary task, status, supporting details, and next safe action.
6. Check hierarchy, alignment, spacing, typography, density, contrast, icon consistency, surfaces, and responsive composition.
7. Check whether status is understandable without color alone and whether destructive/machine-changing actions clearly communicate scope and approval.
8. Treat all data as synthetic. Any visible secret or personal data is Critical.
9. Do not recommend dependencies without a concrete demonstrated need.
10. Distinguish objective defects from subjective preferences and cite exact evidence.
11. Do not claim WCAG conformance, keyboard behavior, screen-reader support, or interactions from screenshots alone.

## Required output
Use these exact categories and weights:
- Visual Hierarchy /15
- Color & Contrast /10
- Typography /10
- Spacing & Alignment /10
- Component Consistency /10
- Navigation & Usability /10
- Information Density /10
- Responsive Design /10
- Interaction & Feedback /10
- Professional Polish /5

For each category, provide earned points, percentage, evidence, deductions, and status. Mark insufficient evidence **NOT VERIFIED**. Include the exact commit, PR/run, capture timestamp, environment, artifact/file inventory, evaluator identity, Critical/Major/Minor findings, and strengths to preserve.

A formal PASS requires total >95/100, every category >=90% of its weight, zero unresolved Critical defects, all required evidence verified, and fresh captures from the current commit. The implementation agent must not be the sole evaluator; if independent evaluation is unavailable, report **NOT VERIFIED**, never PASS.
