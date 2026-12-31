# Accessibility review skill

Use when reviewing UI changes or adding accessibility tests.

## Standard

Target WCAG 2.2 AA behaviour for user-facing pages, with automated axe-core
checks as a floor and manual review for interactions.

## Checklist

1. **Semantics** — Landmarks (`header`, `nav`, `main`, `footer`), heading
   hierarchy, lists, buttons vs links, form labels and table semantics.
2. **Keyboard** — All interactive controls focusable and operable; visible focus
   rings; logical tab order; no keyboard traps; dialogs/sheets manage focus and
   Escape.
3. **Names and state** — Accessible names for icon buttons and inputs;
   `aria-pressed`, `aria-expanded`, `aria-current`, `aria-busy` and live regions
   used correctly; status changes announced.
4. **Contrast and visuals** — Text/UI contrast, non-color cues, reduced motion,
   zoom/reflow.
5. **Images and media** — Meaningful `alt`, decorative images hidden, captions
   where applicable.
6. **Forms and errors** — Programmatic label association, error identification
   and suggestions, no reliance on placeholder alone.
7. **Testing** — Automated axe-core tests under `frontend/client/src/test/a11y/`
   plus targeted unit tests for ARIA/state. Do not disable rules to pass; fix
   issues or record approved exceptions.

## Output

List violations by impact (critical/serious/moderate/minor) with element,
selector, WCAG criterion and remediation. Note what was verified automatically
vs manually.
