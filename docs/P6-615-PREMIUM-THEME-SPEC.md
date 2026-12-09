# P6-615-A — Premium Dark-first Theme Specification

- **Parent:** #221
- **Task:** #246
- **Status:** Specification baseline for P6-615 implementation
- **Base:** `620072be3e9267824b1d04833c48d2ba1bd011fb`
- **References:** Product Owner-approved Canva Premium Black direction (2026-12-06); merged P6-614 implementation and `docs/P6-614-DARK-THEME.md`; `.agents/skills/frontend-design/SKILL.md` and its design-system / UX-quality references.

## 1. Product direction

The product should read as a premium professional developer/automation tool, not a generic admin template.

- **Dark:** first-run default and primary product identity.
- **Light:** alternate presentation using the same component hierarchy and semantic tokens.
- **System:** follows the Windows/browser `prefers-color-scheme` preference.
- Persist the user's explicit selection. Selecting System removes the explicit override and resumes following OS changes.
- Preserve the forest-green brand and the existing Angular architecture, routes, layout, and operational behavior.

Approved visual direction from the Canva Premium Black reference:
- App background: `#080A09`
- Cards/panels: `#151A18`
- Primary forest-green accent: `#236B53`
- Highlight/success accent: `#34D399`
- A restrained, high-density professional developer-tool aesthetic with clear navigation, KPI/status summaries, readable operational tables, and responsive desktop/mobile behavior.

The Canva concept also establishes the intended consistency scope: Dashboard/Chat, Install, Workflow, Diagnostics, and Settings. It is a visual reference, not authority to change runtime behavior.

## 2. Current implementation audit (P6-614)

P6-614 is merged in PR #220. It already provides:
- Semantic light/dark tokens and forest-charcoal surfaces.
- `html[data-theme="light|dark"]` resolution and a header theme switch.
- `prefers-color-scheme` as the current first-run default, with live OS preference updates while preference is System.
- Explicit Light/Dark persistence under `ai-agent-pc-automation.theme`.
- Styling coverage for chat, Gemini settings, Setup List, Job Monitor, uninstall, and Workflow Builder.
- Automated contrast, focus, persistence, and responsive tests plus desktop/mobile screenshots.

P6-615 must extend this work; do not recreate the theme system.

### Confirmed gaps / follow-up areas

1. **Preference model:** current `ThemePreference` supports `system | light | dark`, but default behavior is System. P6-615 changes only the default to Dark and makes the three-way choice explicit in the UI.
2. **Brand mark and legacy accent colors:** `app.css` still contains violet branding/interaction colors (for example brand mark, empty-state icon, user message bubble, focus and hover states). Audit and migrate these to the approved forest-green semantic palette where the color is brand/action related; preserve semantic error colors.
3. **Semantic token coverage:** retain existing P6-614 tokens and identify remaining hard-coded colors in component-scoped styles/templates. Migrate only when it improves consistency without broad unrelated layout changes.
4. **Cross-surface consistency:** validate Dashboard/Chat, Install/Setup List, Workflow Builder, Diagnostics, Settings, Job Monitor, and Uninstall with the same hierarchy, control states, spacing, border, and status semantics.
5. **Visual hierarchy:** use restrained surfaces and elevation; avoid pure black, excessive nested cards, gradients/glows, and color-only status meaning.

These are audit findings from the current source inspection, not a claim that every component has been exhaustively scanned. P6-615-C/D will complete the detailed component audit and tests.

## 3. Token and component contract

Use semantic CSS custom properties as the single source of truth. Component styles must consume tokens rather than define competing page palettes.

| Category | Semantic tokens | Direction |
|---|---|---|
| Surfaces | `--bg-app`, `--bg-surface`, `--bg-surface-elevated`, `--bg-input`, `--bg-sidebar`, `--bg-overlay`, `--bg-canvas`, `--bg-node` | Dark app `#080A09`; panels `#151A18`; elevated/input/sidebar distinguishable without pure black |
| Text | `--text-primary`, `--text-secondary`, `--text-muted`, `--text-inverse`, `--text-disabled` | High legibility; muted text remains ≥4.5:1 for normal text |
| Borders/focus | `--border-subtle`, `--border-strong`, `--border-focus`, `--focus-ring` | Visible boundaries and keyboard focus on both themes |
| Actions | `--action-primary`, `--action-primary-hover`, `--action-secondary`, `--action-danger`, `--action-quiet` | Forest-green primary action; consistent hover/pressed/disabled states |
| Status | `--status-neutral`, `--status-info`, `--status-success`, `--status-warning`, `--status-error`, `--status-blocked`, `--status-running` | Status always includes text/icon/shape; never color alone |
| Workflow | `--workflow-canvas`, `--workflow-grid`, `--workflow-node`, `--workflow-node-border`, `--workflow-node-selected`, `--workflow-edge`, `--workflow-edge-selected` | Coherent with app surfaces and readable at zoom levels |
| Layout | Existing spacing/radius/shadow/z-index conventions | Reuse current scale; no arbitrary per-screen values |
| Motion | Existing transition conventions plus reduced-motion fallback | Respect `prefers-reduced-motion` |

The P6-614 values remain the contrast baseline until a replacement is measured and tested. The Canva reference's darker values are direction, not permission to lower text contrast. In particular, the former requested muted `#5E7068` must not be used for normal-size informational text on charcoal surfaces unless measured contrast passes WCAG AA.

### Component contract

- Header: product identity/navigation, language switch, and a clear three-option theme control.
- Cards/panels: consistent surface levels, border, radius, and spacing.
- Buttons/inputs: shared dimensions and clear default, hover, pressed, focus-visible, disabled, loading, and error states.
- Badges/status: semantic label plus icon/shape; consistent across chat, install, jobs, diagnostics, and workflow.
- Workflow canvas/nodes/edges: preserve visual distinction and selected/focus states; no change to workflow semantics.
- Thai-first copy: comfortable line-height, no clipped marks, readable technical values, and intentional wrapping on mobile.

## 4. Accessibility and responsive acceptance

- WCAG 2.2 AA: normal text contrast ≥4.5:1; large text ≥3:1; meaningful component boundaries and focus indicators must be discernible.
- Keyboard: all theme options and primary interactions are operable; focus-visible state is obvious and not color-only.
- Reduced motion: transitions and animation respect `prefers-reduced-motion`.
- Zoom/text scaling: no clipped Thai glyphs or hidden essential controls.
- Responsive: validate desktop 1920×1080 and 1440×900, tablet 768×1024, and mobile 390×844; no unintended horizontal overflow.
- Theme choice is presentation-only; it must not affect authentication, approval, TOTP, execution, or backend policy.

## 5. UI quality scoring rubric

Score each applicable category from 0–100 using screenshot/test evidence, not intuition. A category passes only at **≥95%**.

| Category | Weight | Evidence |
|---|---:|---|
| Visual hierarchy and premium product identity | 20 | Consistent page hierarchy, forest-green identity, restrained surfaces, clear primary actions |
| Theme/token consistency | 20 | Semantic tokens used across all major screens; no conflicting legacy palette |
| Typography and Thai readability | 15 | Legible type/line-height, no clipped Thai, clear technical metadata |
| Interaction and component states | 15 | Consistent hover/focus/pressed/disabled/loading/error states; no dead controls |
| Accessibility | 15 | WCAG AA contrast, keyboard focus/operation, reduced motion, non-color status |
| Responsive behavior | 15 | Desktop/tablet/mobile layouts, no overflow/clipping, usable touch targets |

Scoring rule: award points only for observed evidence. Missing screenshot, untested state, or unverifiable behavior is marked **NOT VERIFIED** and cannot be scored as a pass. Do not average away a category below 95%.

## 6. Screenshot matrix

Required deterministic screenshots from the PR's GitHub Actions artifact:

| Surface | Desktop | Mobile |
|---|---|---|
| Dashboard/Chat | Dark, Light | Dark, Light |
| Install / Setup List | Dark | Dark |
| Workflow Builder | Dark, Light | Dark |
| Diagnostics | Dark | Dark |
| Settings / Gemini settings | Dark, Light | Dark |
| Job Monitor / Uninstall | Dark | Dark |

Capture consistent synthetic data and stable viewport sizes. Screenshots must not include credentials, tokens, private machine inventory, or real installation data.

## 7. Sequencing and boundaries

- #246 freezes this specification and records the audit.
- #247 implements Dark-first / Light / System preference behavior.
- #248 closes cross-product token and component consistency gaps.
- #249 verifies accessibility and responsive behavior.
- #251 runs the UI quality gate, screenshot review, and category scoring.

Out of scope: backend/API/provider changes, Windows execution behavior, approval/TOTP/security-gate changes, new framework/dependency, and independent A4 security review.

No merge is authorized by this specification. Each code PR must pass applicable local checks and GitHub Actions on its exact HEAD and requires separate Product Owner merge approval.
