# UI Review Rubric (100 points)

Score only evidence visible in the submitted screenshots. Use whole points and explain deductions. If an item cannot be assessed from a screenshot, mark it **not verifiable** rather than guessing; reallocate no points silently.

| Category | Points | What to assess |
|---|---:|---|
| Visual hierarchy and composition | 20 | Clear page purpose, title and primary task; alignment; whitespace; balanced density; readable content widths |
| Design consistency and craft | 15 | Consistent typography, spacing, iconography, surfaces, borders, radii, semantic colors, and component treatment |
| Task clarity and information architecture | 20 | Obvious next safe action; concise Thai copy; meaningful grouping; discoverable status and supporting details; no ambiguous controls |
| Accessibility visible in screenshots | 15 | Text/control contrast, non-color status cues, readable type sizes, Thai glyph integrity, visible focus where captured, understandable labels |
| Responsive layout and text resilience | 15 | Intentional narrow layout, no clipped/overlapping content, readable Thai/English mixtures, usable navigation and content density |
| Operational trust and feedback | 15 | Clear loading/empty/error/success/unknown distinctions where shown; safe/destructive actions clearly differentiated; no false success or misleading security claims |

## Score interpretation

- **90–100:** Strong visual quality; only small refinements remain.
- **80–89:** Good foundation; address high-impact usability and consistency findings.
- **70–79:** Noticeable design/UX debt; revise before treating the UI as release-ready.
- **Below 70:** Major redesign or workflow clarification is needed.

These bands are advisory. The score is not a merge gate by itself.

## Critical blockers (override the numerical score)

Any of the following must be reported as **Critical**:
- Visible secret, credential, personal data, or unredacted real diagnostics content.
- UI falsely represents an unknown, failed, pending, or unverified operation as successful.
- A destructive or machine-changing action appears executable without an understandable scope and approval boundary.
- Essential content or controls are clipped, inaccessible, or unusable at a tested viewport.
- A screenshot implies real execution where the screen is explicitly a prototype or simulation.
- Materially misleading security or verification claims.

## Finding severity

- **Critical:** Privacy/safety/trust violation or a core task cannot be completed safely.
- **High:** Primary task is unclear, key information is hidden, serious layout/accessibility defect.
- **Medium:** Inconsistent design, avoidable friction, dense or confusing secondary information.
- **Low:** Cosmetic refinement with limited user impact.

## Evidence standard

Every finding must include:
1. Screenshot filename.
2. Exact visible evidence (element, text, position, clipping, contrast, overlap, or hierarchy).
3. User impact.
4. Specific, bounded recommendation.
5. Severity and confidence.

Do not infer interaction behavior or WCAG compliance from static screenshots.
