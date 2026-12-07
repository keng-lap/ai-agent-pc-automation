# Desktop UI Visual Refinement — NN/g

**Task:** Desktop Visual Refinement  
**Baseline:** `ff0f5d65938f1068c3f2c4f07986b9654f93fd7d`  
**Status:** Implementation candidate; final visual review depends on fresh Playwright evidence and CI.

## User-observed problem

The desktop interface looked washed out in light mode, while increasing overall brightness made the screen too bright. The existing desktop captures also showed near-white panels against a pale mint canvas, a very dark near-black dark theme, and large low-priority empty areas competing with the main work surface.

## Design references

Apply NN/g principles as design guidance, not as a substitute for the repository's approved UI Quality Gate:

- [Good Visual Design, Explained](https://www.nngroup.com/articles/good-visual-design/) — grid alignment, typographic system, strategic color palette, and consistency.
- [5 Principles of Visual Design in UX](https://www.nngroup.com/articles/principles-visual-design/) — scale, visual hierarchy, balance, contrast, and Gestalt.
- [Aesthetic and Minimalist Design (Heuristic #8)](https://www.nngroup.com/articles/aesthetic-minimalist-design/) — keep content focused on essentials; clarity over visual flourish.
- [The Characteristics of Minimalism in Web Design](https://www.nngroup.com/articles/characteristics-minimalism/) — limited color palette, intentional accents, sufficient contrast, and avoid removing useful content.

## Applied design decisions

1. Replace the pale mint light canvas and pure-white surfaces with a restrained warm-neutral palette. Use multiple surface levels to create hierarchy without raising overall luminance.
2. Keep primary text dark and secondary text measurable against the app canvas and surface. Do not fade essential labels to create a minimalist appearance.
3. Keep the existing deep green product identity and reserve saturated color for primary actions, selected navigation, and semantic status.
4. Soften the dark theme from near-black to layered charcoal-green surfaces; preserve readable text and focus indicators.
5. Apply the semantic tokens to chat, settings, Job Monitor, uninstall, and Workflow Builder surfaces. Avoid adding gradients, glow, decorative cards, or new dependencies.
6. Preserve the existing layout and behavior; this task is a visual refinement, not a workflow or authorization change.

## Playwright acceptance

- Capture fresh Desktop screenshots at 1280×720, 1440×900, and 1920×1080 in both Light and Dark themes.
- Verify the selected theme is actually applied at each viewport.
- Measure text contrast from computed semantic tokens: primary text >= 7:1 against app/surface; secondary text >= 4.5:1 against app/surface.
- Verify no horizontal overflow at each target viewport.
- Run existing frontend unit tests, all Playwright E2E tests, and production build; inspect GitHub Actions for the exact PR HEAD.
- Review screenshots against NN/g visual hierarchy, balance, alignment, limited palette, and essential-information principles.

## Scope and limitations

- No external design/evaluation provider, remote screenshot upload, new dependency, backend change, install/uninstall change, or security-policy change.
- Playwright validates deterministic rendering, layout, and computed contrast. It does not independently judge aesthetic quality or prove keyboard/screen-reader behavior not explicitly exercised.
- Do not claim a UI Quality Gate PASS from the implementation agent's own visual review. Use the existing 10-category rubric and mark independent evaluation NOT VERIFIED if no separate evaluator is available.
