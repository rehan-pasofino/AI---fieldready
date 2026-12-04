# Brand documents

Shared look for **customer- and team-facing documents** — walkthrough emails,
one-pagers, memos, feature explainers. So everything we send looks like one family.

## Files

- **`branded-doc-template.html`** — copy-and-fill skeleton. Inline light+dark
  token block + component styles (masthead, eyebrow beats, framed screenshots,
  accent callout). First built for the SOP Assistant walkthrough email.

## How to make a new one

1. Copy `branded-doc-template.html`, keep the `<style>` block, replace the
   sample content.
2. Embed every image as a **base64 data URI** — Artifacts run under a strict CSP
   (no external images/fonts/CDN). A one-liner does it:
   `const b64 = f => \`data:image/png;base64,${'$'}{fs.readFileSync(f).toString('base64')}\``
3. Publish with the **Artifact** tool (favicon 📋, kept stable), or open the HTML
   directly in a browser.

## Guardrails (keep the resemblance)

- **Type:** system-sans stack only. Never link a webfont CDN (CSP blocks it →
  silent fallback). Inline a `@font-face` data URI if real Geist/Nunito is needed.
- **Theme:** always ship light **and** dark; style through the tokens, never
  hard-code a hex in a component rule.
- **Copy:** plain language from the reader's side of the screen — no `model`,
  `API`, `context window`, or other internals. One idea per beat.
- **Eyebrows describe meaning**, not decorative `01 / 02 / 03` numbers (use
  numbers only when the content is a genuine sequence).

## Relationship to the brand

Colors and type *values* come from the **`aicg-design` skill** (the visual source
of truth for the AICG app). This folder only owns the **document layout +
self-contained delivery format** — it never redefines the brand.
