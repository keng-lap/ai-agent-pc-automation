# P6-614 — Accessible Dark Theme

## Scope
Frontend-only Angular theme implementation. Preserve the existing application layout, Thai-first content, forest-green brand identity, routes, backend contracts, and all approval/execution controls.

## Theme behavior
- The default preference is `system`; the root app reads `prefers-color-scheme` and follows changes while no explicit choice exists.
- The header switch changes between light and dark and persists explicit choices under `ai-agent-pc-automation.theme` in localStorage.
- Storage failures are non-fatal: the theme remains usable for the current session.
- The resolved theme is exposed as `html[data-theme="light|dark"]`; component styles consume shared semantic tokens.

## Dark semantic tokens
| Token | Value |
|---|---|
| `--bg-app` | `#0D1210` |
| `--bg-surface` | `#161E1B` |
| `--bg-surface-elevated` | `#1D2723` |
| `--bg-input` | `#0B0F0E` |
| `--bg-sidebar` | `#11221C` |
| `--border-subtle` | `#24322C` |
| `--border-strong` | `#354940` |
| `--text-primary` | `#EDF2EF` |
| `--text-secondary` | `#9EB0A8` |
| `--text-muted` | `#91A39A` |
| `--action-primary` | `#236B53` |
| `--action-primary-hover` | `#2B8265` |
| `--status-success` | `#34D399` |
| `--status-warning` | `#FBBF24` |
| `--focus-ring` | `#34D399` |

The requested `#5E7068` muted text color is too low-contrast for normal-sized text on the specified charcoal surfaces. It is therefore reserved for decorative/non-essential use; `#91A39A` is used for informational muted text to preserve WCAG AA contrast. The dark primary button uses white text, with a measured contrast ratio above 4.5:1.

## Workflow canvas
- Canvas `#0E1412`, dot grid `#222E29`.
- Node `#17201C`, border `#2B3B34`, selected border `#34D399`.
- Library/properties panels `#131A17`; library items `#1B2521`.
- Default edge `#4B6359`; selected/preview edge `#5EEAD4`.

## Test impact map
- App root: system default, system preference changes, explicit preference persistence across reload.
- Header: semantic switch role, accessible name, keyboard focus indicator.
- Theme tokens: WCAG AA contrast for primary, secondary, muted text on app/surface/elevated surfaces and white text on primary action.
- Screenshots: desktop light/dark dashboard and workflow builder, mobile dark dashboard.
- Existing chat, Setup List, Gemini settings, Job Monitor, uninstall, and workflow behavior remains unchanged.

## Limitations
- Browser-side localStorage is a presentation preference only; it stores no credentials or conversation content.
- A CSS theme does not change backend policy or grant capabilities.
- Visual contrast tests cover shared semantic text tokens; they do not replace a full manual screen-reader and physical-device audit.
