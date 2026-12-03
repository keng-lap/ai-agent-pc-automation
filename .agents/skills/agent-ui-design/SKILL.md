---
name: agent-ui-design
description: Design and implement polished, coherent UI for this local Windows AI agent. Use when creating or revising Angular screens, workflows, navigation, forms, status views, diagnostics, install/uninstall experiences, or design tokens.
---

# Agent UI Design Skill

## Goal

Build a trustworthy, premium-feeling desktop control surface for a local Windows AI agent. The interface should feel deliberate, calm, fast, and operational—not like a generic admin template or a marketing landing page.

## Project constraints

- Frontend: existing Angular + TypeScript application in `src/frontend`.
- Preserve the current application architecture, routing, authentication, API contracts, and existing user workflows.
- Inspect the existing components, styles, and design tokens before changing anything. Extend established patterns where they are sound.
- Do not add a UI framework, icon package, animation package, or other dependency unless the task explicitly requires it and the trade-off is justified.
- Keep business logic in TypeScript; templates should remain declarative.
- Keep user-facing copy concise. Support Thai and English where the surrounding feature already does.
- Do not invent backend states, security guarantees, or successful outcomes.

## Visual direction

Use a restrained, high-quality desktop product aesthetic:

- Clear hierarchy: one page title, one short explanatory line, then a focused primary task.
- Neutral surfaces, subtle borders, restrained shadows, and a small semantic accent palette.
- Use spacing consistently; prefer alignment and whitespace over boxes around everything.
- Use typography with distinct roles for page titles, section headings, body copy, metadata, and monospace technical identifiers.
- Keep content widths readable. Avoid stretching forms and long diagnostic text across the entire screen.
- Use icons only when they improve recognition; pair unfamiliar icons with labels.
- Avoid gratuitous gradients, glassmorphism, oversized rounded cards, excessive badges, decorative charts, and unnecessary animation.
- Avoid nested cards. Group related controls with spacing and section headings before adding another container.

## Interaction design

- Every screen must make the next safe action obvious.
- Distinguish primary, secondary, destructive, and disabled actions.
- Destructive actions must show the exact target and consequences before confirmation.
- For install/uninstall flows, show the package identity, version, source, scope/evidence, approval state, and job state without hiding critical details.
- Use progressive disclosure for advanced details; keep the default path simple.
- Provide clear loading, empty, success, warning, error, and unknown states. Never represent an unknown result as success.
- Disable duplicate submissions while a request is in flight and preserve entered data when safe.
- Use inline validation close to the affected field. Explain how to recover from errors.
- Poll only while a relevant job is active; stop polling on terminal states and handle transient API errors without creating request storms.
- Make keyboard focus visible and maintain logical tab order.

## Accessibility and responsive behavior

- Use semantic HTML and native form controls where practical.
- Associate labels and error text with their controls.
- Ensure keyboard operation, visible focus, adequate contrast, and non-color status cues.
- Respect reduced-motion preferences.
- Design for the existing desktop-first shell, but prevent overflow and preserve usable layouts at narrower widths.
- Do not communicate status by color alone.

## Implementation workflow

1. Inspect the target Angular component, its template, styles, shared shell, and nearby screens.
2. Identify existing tokens and interaction patterns; reuse them instead of creating a parallel design system.
3. State the screen's primary task and information hierarchy before changing markup.
4. Implement the smallest cohesive change. Keep styles scoped and avoid unrelated refactors.
5. Verify TypeScript/template compilation, relevant frontend tests, lint, and production build using the repository's documented commands.
6. Review the rendered screen at desktop and narrow widths when browser tooling is available. Check focus, loading, empty, error, and destructive-confirmation states.
7. Report changed files, verification results, and any unverified visual behavior. Do not claim a visual check that was not performed.

## Quality checklist

- [ ] The primary task is obvious within a few seconds.
- [ ] Visual hierarchy comes from spacing, alignment, and typography—not a pile of cards.
- [ ] Primary and destructive actions are unmistakable.
- [ ] Empty, loading, error, warning, success, and unknown states are handled.
- [ ] Critical security and package details remain visible before confirmation.
- [ ] Thai and English labels fit without clipping.
- [ ] Keyboard, focus, contrast, and narrow-screen behavior are usable.
- [ ] No unnecessary dependencies or unrelated changes were introduced.
- [ ] Relevant frontend checks pass.
