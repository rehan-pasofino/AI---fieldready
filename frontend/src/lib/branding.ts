/** White-label branding helpers.
 *
 * The app carries the ORG's identity everywhere (only the "Powered by AICG"
 * credit remains). `initials` has a Python twin in
 * `backend/app/services/icon_gen.py` (PWA icon monograms) — keep them in sync.
 */

export const DEFAULT_TITLE = 'Workspace'

const STOPWORDS = new Set(['the', 'of', 'and', 'a', 'an', '&', 'for'])

// "J.A." / "U.S.A." — letters separated by dots expand to each letter
const DOTTED_INITIALISM = /^(?:\p{L}\.)+\p{L}?\.?$/u

function wordLetters(word: string): string[] {
  if (DOTTED_INITIALISM.test(word)) return [...word].filter((ch) => ch !== '.')
  return [[...word][0]]
}

/** 1–3 uppercase initials from an org name.
 * "J.A. Greene Construction" → "JAG" · "Acme Construction" → "AC" ·
 * "U.S.A. Concrete" → "USA" · "Skanska" → "S". */
export function initials(name: string): string {
  const words = (name ?? '').trim().split(/\s+/).filter(Boolean)
  let significant = words.filter((w) => !STOPWORDS.has(w.toLowerCase()))
  if (significant.length === 0) significant = words
  const letters = significant.slice(0, 2).flatMap(wordLetters)
  return letters
    .slice(0, 3)
    .map((ch) => ch.toLocaleUpperCase())
    .join('')
}

/** The document title is the org's name (also what iOS offers at Add-to-Home-Screen). */
export function setAppTitle(name?: string | null): void {
  document.title = name || DEFAULT_TITLE
}
