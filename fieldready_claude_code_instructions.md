# AICG — Claude Code Build Instructions

## Design system is LOCKED — do not generate a new one

This project has an existing, approved design system derived from the AICG brand book.
The UI/UX Pro Max skill is installed for its component patterns, UX guidelines, accessibility
checks, and Vue stack guidance ONLY — NOT for generating colors, fonts, or a new design system.

**Source of truth:** `fieldready_design_tokens.md` and `fieldready_spec.md` (§10 Design System).

## Hard rules for all UI work

1. **Colors** — use ONLY these 5 brand tokens (+ their opacity/status derivatives defined in the tokens doc). Never introduce new hex values.
   - `--color-white: #F2F3F7`
   - `--color-silver: #D0D5E3`
   - `--color-slate: #8D93A0`
   - `--color-orange: #E74715` (the ONLY accent — CTAs, active states)
   - `--color-midnight: #081333` (text, sidebar, dark surfaces)
   - `#0A2E49` is explicitly EXCLUDED.

2. **Fonts** — Geist (display/headings/nav/buttons) + Nunito Sans (body). Both self-hosted from `frontend/public/fonts/`. Do not substitute or add fonts.

3. **Tokens first** — define all CSS custom properties in `frontend/src/assets/styles/tokens.css` from the tokens doc, then reference them everywhere. NEVER write a raw hex or px value in a component.

4. **Logo** — orange glyph only (`frontend/public/logo-glyph.svg`), paired with "AICG" in Geist Bold, org name label below. No "AiCG" wordmark.

5. **Stack** — Vue 3 (Composition API) + Vite + Pinia + Vue Router + vite-plugin-pwa. Pro Max should output Vue, not HTML/Tailwind defaults.

## How to use UI/UX Pro Max here

- ✅ Use it for: component structure, states (hover/focus/loading/error/empty), accessibility (contrast, focus rings, ARIA, touch targets), responsive breakpoints, UX anti-pattern checks, Vue patterns.
- ❌ Do NOT use it for: choosing colors, fonts, or generating a design system. Those are already decided.
- When it suggests a palette or font, IGNORE that part and map to the AICG tokens instead.

## Layout reference (already designed — match these)

See `fieldready_spec.md` §10 "Layout patterns" for sidebar (216px midnight), top bar (60px), metric cards, list rows, status pills (pending=amber / assigned=orange / done=green), action items, avatars, and the login screen (desktop 50/50 split, mobile stacked).

## Accessibility floor (non-negotiable)

- Visible orange focus ring on all interactive elements.
- White text on orange buttons (never orange text on white for body).
- Slate only for ≥14px or non-critical meta text.
- Respect `prefers-reduced-motion`. Min touch target 44×44px on mobile.
