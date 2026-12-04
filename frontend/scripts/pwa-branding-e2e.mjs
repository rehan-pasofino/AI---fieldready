/** Verify the per-host PWA identity endpoints through the vite proxy.
 *
 * localhost is the apex (no tenant) → neutral "Workspace" manifest + navy
 * icons. Org-host behavior is covered by backend tests (a browser can't spoof
 * Host); to eyeball it manually:
 *   curl -H "Host: acme.app.aicgbuilds.com" http://127.0.0.1:8000/api/public/pwa/manifest.webmanifest
 */
const BASE = 'http://localhost:4381'

const manifest = await fetch(`${BASE}/api/public/pwa/manifest.webmanifest`)
console.log(manifest.status === 200 ? 'PASS manifest 200' : `FAIL manifest ${manifest.status}`)
const ct = manifest.headers.get('content-type') ?? ''
console.log(ct.includes('manifest+json') ? 'PASS manifest content-type' : `FAIL content-type ${ct}`)
const m = await manifest.json()
console.log(m.name === 'Workspace' ? 'PASS apex manifest is neutral' : `FAIL name ${m.name}`)
console.log(m.scope === '/' && m.start_url === '/' ? 'PASS scope + start_url are /' : 'FAIL scope/start_url')
console.log(m.icons?.length === 3 ? 'PASS 3 icons declared' : 'FAIL icons')

for (const name of ['icon-192.png', 'icon-512.png', 'maskable-512.png', 'apple-touch-icon.png', 'favicon.png']) {
  const res = await fetch(`${BASE}/api/public/pwa/${name}`)
  const ok = res.status === 200 && (res.headers.get('content-type') ?? '').includes('image/png')
  console.log(ok ? `PASS ${name}` : `FAIL ${name} (${res.status})`)
}

const evil = await fetch(`${BASE}/api/public/pwa/evil.png`)
console.log(evil.status === 404 ? 'PASS unknown icon 404s' : `FAIL evil.png ${evil.status}`)
