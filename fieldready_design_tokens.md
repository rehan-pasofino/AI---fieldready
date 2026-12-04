# AICG — Design Token System

> The complete visual foundation. Every component derives from these tokens — no hardcoded values.
> Built on the locked AICG brand (5-color palette, Geist + Nunito Sans).
> Source: AICG Brand Guidelines (Boto Agency, 2026).

---

## 1. Color

### Brand palette (locked — 5 colors)
```css
:root {
  --color-white:    #F2F3F7;   /* app background, card surfaces */
  --color-silver:   #D0D5E3;   /* borders, subtle fills, dividers */
  --color-slate:    #8D93A0;   /* secondary text, meta, placeholders */
  --color-orange:   #E74715;   /* primary accent — CTAs, active states, links */
  --color-midnight: #081333;   /* primary text, sidebar, dark surfaces */
}
```
> `#0A2E49` (dark blue from the original brand book) is intentionally excluded.

### Semantic tokens
Map raw palette to roles so components never reference raw hex:
```css
:root {
  /* Surfaces */
  --surface-app:        var(--color-white);
  --surface-card:       #FFFFFF;              /* pure white lifts cards off the #F2F3F7 app bg */
  --surface-sidebar:    var(--color-midnight);
  --surface-inverse:    var(--color-midnight);
  --surface-hover:      rgba(8, 19, 51, 0.04);
  --surface-active:     rgba(231, 71, 21, 0.08);

  /* Text */
  --text-primary:       var(--color-midnight);
  --text-secondary:     var(--color-slate);
  --text-on-dark:       var(--color-white);
  --text-on-orange:     #FFFFFF;
  --text-accent:        var(--color-orange);
  --text-disabled:      rgba(8, 19, 51, 0.35);

  /* Borders */
  --border-default:     var(--color-silver);
  --border-hairline:    rgba(8, 19, 51, 0.10);
  --border-strong:      var(--color-midnight);
  --border-focus:       var(--color-orange);

  /* Accent */
  --accent:             var(--color-orange);
  --accent-hover:       #CF3D0F;              /* orange darkened ~8% for hover */
  --accent-pressed:     #B8360D;              /* orange darkened ~15% for active */
  --accent-subtle:      rgba(231, 71, 21, 0.10);
}
```

### Status colors
The brand has no dedicated success/warning/error hues. Derive them so they coexist with orange without clashing (orange owns "primary action," so error must be visually distinct — shift warmer-red and desaturate):
```css
:root {
  --status-success:     #1F9D6B;   /* green — done, completed */
  --status-success-bg:  rgba(31, 157, 107, 0.10);
  --status-warning:     #C98A1B;   /* amber — pending, due soon */
  --status-warning-bg:  rgba(201, 138, 27, 0.10);
  --status-error:       #C0392B;   /* deep red — distinct from brand orange */
  --status-error-bg:    rgba(192, 57, 43, 0.10);
  --status-info:        var(--color-midnight);
  --status-info-bg:     rgba(8, 19, 51, 0.06);
}
```
> Action item statuses map here: `pending` → warning, `assigned` → info/orange, `done` → success.

---

## 2. Typography

### Families
```css
:root {
  --font-display: 'Geist', -apple-system, BlinkMacSystemFont, sans-serif;
  --font-body:    'Nunito Sans', -apple-system, BlinkMacSystemFont, sans-serif;
  --font-mono:    'Geist Mono', ui-monospace, 'SF Mono', monospace;  /* optional, for code/data */
}
```
- **Geist** — display: headings, nav, buttons, labels, numbers. 9 weights available.
- **Nunito Sans** — body: paragraphs, descriptions, table cells, form values.

### Weight scale
```css
:root {
  --weight-regular:  400;
  --weight-medium:   500;
  --weight-semibold: 600;
  --weight-bold:     700;
}
```
Geist headings use 600–700. Nunito Sans body uses 400, with 600 for emphasis.

### Type scale (1.250 — major third)
Base 16px. Rendered in rem.

| Token | Size | Line height | Weight | Font | Use |
|---|---|---|---|---|---|
| `--text-display` | 40px / 2.5rem | 1.1 | 700 | Geist | Page hero titles |
| `--text-h1` | 32px / 2rem | 1.15 | 700 | Geist | Page titles |
| `--text-h2` | 26px / 1.625rem | 1.2 | 600 | Geist | Section headers |
| `--text-h3` | 20px / 1.25rem | 1.3 | 600 | Geist | Card titles, subsections |
| `--text-h4` | 17px / 1.0625rem | 1.35 | 600 | Geist | Small headers, labels |
| `--text-body-lg` | 17px / 1.0625rem | 1.6 | 400 | Nunito Sans | Lead paragraphs |
| `--text-body` | 15px / 0.9375rem | 1.6 | 400 | Nunito Sans | Default body |
| `--text-body-sm` | 13px / 0.8125rem | 1.5 | 400 | Nunito Sans | Secondary text, meta |
| `--text-caption` | 12px / 0.75rem | 1.4 | 400 | Nunito Sans | Timestamps, captions |
| `--text-label` | 12px / 0.75rem | 1.2 | 600 | Geist | Uppercase eyebrow labels |

### Label treatment (brand signature)
The brand uses uppercase, letter-spaced labels (e.g. `INTELLIGENT CONSTRUCTION`). Reserve for eyebrows, table headers, section kickers:
```css
.label {
  font-family: var(--font-display);
  font-size: var(--text-label);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--text-secondary);
}
```

---

## 3. Spacing

8px base grid. 4px allowed for tight internal spacing.
```css
:root {
  --space-0:   0;
  --space-1:   4px;
  --space-2:   8px;
  --space-3:   12px;
  --space-4:   16px;
  --space-5:   20px;
  --space-6:   24px;
  --space-8:   32px;
  --space-10:  40px;
  --space-12:  48px;
  --space-16:  64px;
  --space-20:  80px;
  --space-24:  96px;
}
```

### Application
- Card padding: `--space-6` (24px)
- Section gap: `--space-8` to `--space-12`
- Form field gap: `--space-4`
- Inline element gap (icon+label): `--space-2`
- Page gutter (desktop): `--space-8`; (mobile): `--space-4`

---

## 4. Border radius

Brand leans geometric/angular — radius stays restrained. Structural elements are sharp; interactive surfaces get subtle softening.
```css
:root {
  --radius-none: 0;
  --radius-sm:   4px;    /* inputs, buttons, badges */
  --radius-md:   8px;    /* cards, dropdowns, modals */
  --radius-lg:   12px;   /* large panels, sheets */
  --radius-full: 9999px; /* avatars, pills, status dots */
}
```
> Sidebar, dividers, and structural blocks use `--radius-none`. Cards use `--radius-md`. Never exceed `--radius-lg` — keeps the angular brand feel.

---

## 5. Elevation (shadows)

Subtle, cool-tinted shadows (based on midnight, not neutral black) so they sit in the brand world.
```css
:root {
  --shadow-none: none;
  --shadow-sm:   0 1px 2px rgba(8, 19, 51, 0.06);
  --shadow-md:   0 2px 8px rgba(8, 19, 51, 0.08);
  --shadow-lg:   0 8px 24px rgba(8, 19, 51, 0.12);
  --shadow-xl:   0 16px 48px rgba(8, 19, 51, 0.16);
}
```
### Application
- Card (resting): `--shadow-sm` or hairline border only
- Card (hover): `--shadow-md`
- Dropdown / popover: `--shadow-lg`
- Modal / dialog: `--shadow-xl`

---

## 6. Motion

Quick, purposeful. Nothing floaty — matches the "strong, future-focused" brand voice.
```css
:root {
  --duration-instant: 80ms;
  --duration-fast:    150ms;
  --duration-base:    220ms;
  --duration-slow:    320ms;

  --ease-standard: cubic-bezier(0.2, 0, 0, 1);      /* most transitions */
  --ease-out:      cubic-bezier(0.16, 1, 0.3, 1);   /* entrances */
  --ease-in:       cubic-bezier(0.4, 0, 1, 1);      /* exits */
}
```
### Application
- Hover/focus color shifts: `--duration-fast --ease-standard`
- Dropdown/modal open: `--duration-base --ease-out`
- Page/route transitions: `--duration-base`
- Always respect `@media (prefers-reduced-motion: reduce)` → set durations to near-0.

---

## 7. Layout

```css
:root {
  --sidebar-width:        248px;
  --sidebar-width-collapsed: 64px;
  --topbar-height:        64px;
  --content-max-width:    1200px;
  --readable-max-width:   680px;   /* long-form text, proposal editor */
}
```

### Breakpoints
```css
/* Mobile-first. */
--bp-sm:  640px;   /* large phone / small tablet */
--bp-md:  768px;   /* tablet */
--bp-lg:  1024px;  /* laptop — sidebar becomes persistent */
--bp-xl:  1280px;  /* desktop */
```
> Below `--bp-lg`, sidebar collapses to a drawer (hamburger). At/above, it's persistent.

---

## 8. Z-index scale

```css
:root {
  --z-base:      0;
  --z-dropdown:  1000;
  --z-sticky:    1100;
  --z-drawer:    1200;
  --z-modal:     1300;
  --z-toast:     1400;
  --z-tooltip:   1500;
}
```

---

## 9. Focus & accessibility floor

Non-negotiable baseline for every interactive element:
```css
:focus-visible {
  outline: 2px solid var(--border-focus);
  outline-offset: 2px;
}
```
- All interactive elements keyboard-reachable, visible focus ring (orange).
- Color contrast: body text (midnight on white) = 16.8:1 ✓. Slate on white = 3.8:1 — use slate only for ≥14px or non-essential meta, never for small critical text.
- Orange on white = 3.6:1 — passes for large text/UI, but orange buttons use **white text on orange** (4.5:1+), never orange text on white for body.
- Respect `prefers-reduced-motion`.
- Min touch target 44×44px on mobile.

---

## 10. Component token mapping (quick reference)

How the primitives compose into the core components. Full component specs come in the component library doc; this is the token contract.

### Button — primary
```
bg: --accent · text: --text-on-orange · font: Geist 600 · radius: --radius-sm
padding: --space-3 --space-5 · hover: --accent-hover · active: --accent-pressed
focus: orange ring · disabled: --text-disabled bg
```

### Button — secondary
```
bg: transparent · text: --text-primary · border: --border-default
hover bg: --surface-hover · same geometry as primary
```

### Button — ghost
```
bg: transparent · text: --text-primary · no border
hover bg: --surface-hover
```

### Card
```
bg: --surface-card · border: --border-hairline · radius: --radius-md
padding: --space-6 · resting shadow: --shadow-sm · hover: --shadow-md
```

### Input
```
bg: --surface-card · border: --border-default · radius: --radius-sm
padding: --space-3 --space-4 · font: Nunito Sans 15px
placeholder: --text-secondary · focus: --border-focus + orange ring
error: --status-error border
```

### Sidebar
```
bg: --surface-sidebar (midnight) · text: --text-on-dark
item hover: rgba(255,255,255,0.06) · item active: orange left-bar + --surface-active bg
radius: --radius-none · width: --sidebar-width
```

### Badge / status pill
```
radius: --radius-full · font: Geist 600 12px · padding: --space-1 --space-3
pending: --status-warning on --status-warning-bg
assigned: --accent on --accent-subtle
done: --status-success on --status-success-bg
```

### Chat bubble (SOP Assistant)
```
user:      bg --color-midnight · text --text-on-dark · radius --radius-md (tail corner sharp)
assistant: bg --surface-card · border --border-hairline · text --text-primary
source-ref chip: --accent-subtle bg · --accent text · --radius-sm
```

### Table
```
header: Geist uppercase --text-label · --text-secondary · border-bottom --border-default
row: Nunito Sans --text-body · row border --border-hairline
row hover: --surface-hover
```

---

## 11. Implementation notes (for Claude Code / Vue)

- Put all tokens in `frontend/src/assets/styles/tokens.css`, imported once globally.
- Use CSS custom properties directly (not Sass variables) so runtime theming/white-label is possible later.
- Font loading: self-host Geist + Nunito Sans as `woff2` (files in the AICG Branding Drive folder → Typography). Use `font-display: swap`.
- Never hardcode a hex or px value in a component — reference a token. The `design:design-system audit` skill can catch violations.
- Dark surfaces (sidebar) already use midnight; if a full dark mode is wanted later, tokens are the swap point — but dark mode is NOT in v1 scope.
- When UI/UX Pro Max (Claude Code skill) is used, constrain it to THESE tokens — it should generate component structure and states within this palette/type system, not invent new colors or fonts.
```
