/**
 * Begin the OAuth login round-trip on the canonical app host.
 *
 * The `redirect_uri` that Google/Microsoft receive is derived server-side from
 * the Host the browser is on when it hits `/api/auth/login/{provider}`. Routing
 * every login through the single app origin (`VITE_APP_ORIGIN`, e.g.
 * https://app.aicgbuilds.com) means exactly one redirect URI per provider is
 * ever registered — org subdomains never need their own. Falls back to the
 * current origin when the var is unset, so local dev is unchanged.
 */
export function startLogin(provider: 'microsoft' | 'google', invite?: string | null): void {
  const origin = import.meta.env.VITE_APP_ORIGIN || window.location.origin
  const url = new URL(`/api/auth/login/${provider}`, origin)
  if (invite) url.searchParams.set('invite', invite)
  window.location.assign(url.toString())
}
