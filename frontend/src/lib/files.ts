/** Formats a browser tab can render natively via the inline download route —
 * anything else (e.g. .docx) would download from a "View" link too, so callers
 * only offer Download for those. */
const VIEWABLE_EXTENSIONS = ['pdf', 'txt', 'md']

export function isBrowserViewable(filename: string): boolean {
  const ext = filename.slice(filename.lastIndexOf('.') + 1).toLowerCase()
  return VIEWABLE_EXTENSIONS.includes(ext)
}

/** True when running as an installed home-screen app (standalone display mode).
 *
 * In standalone mode a `target="_blank"` same-origin link opens a browsing
 * context with NO history — closing it (X / swipe back) can tear down or exit
 * the whole app instead of returning (iOS especially; seen on Android too).
 * Callers should drop `target="_blank"` when this is true: a same-window
 * navigation keeps history, so back/swipe returns into the app. */
export function isStandaloneDisplay(): boolean {
  if (typeof window === 'undefined') return false
  return (
    window.matchMedia?.('(display-mode: standalone)').matches === true ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  )
}

/** `target` value for document "View" links: new tab in a regular browser,
 * same-window (undefined → attribute omitted) in an installed app. */
export function viewLinkTarget(): string | undefined {
  return isStandaloneDisplay() ? undefined : '_blank'
}
