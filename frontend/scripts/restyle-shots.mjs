/** Responsive screenshots of the restyled app at desktop + mobile. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()

// Authenticated context (dev-login)
const ctx = await browser.newContext()
const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await boot.close()

// meeting id for the detail page
const api = await ctx.newPage()
await api.goto(`${BASE}/api/meetings`, { waitUntil: 'networkidle' })
const meetings = JSON.parse(await api.locator('pre').innerText().catch(async () => await api.evaluate(() => document.body.innerText)))
const meetingId = meetings.data?.[0]?.id
await api.close()

const authed = [
  { path: '/dashboard', name: 'dashboard' },
  { path: `/meetings/${meetingId}`, name: 'meeting-detail' },
  { path: '/tasks', name: 'tasks' },
  { path: '/settings', name: 'settings' },
  { path: '/integrations', name: 'integrations' },
  { path: '/documents', name: 'documents' },
  { path: '/admin/team', name: 'admin-team' },
  { path: '/admin/branding', name: 'admin-branding' },
  { path: '/reports', name: 'reports' },
  { path: '/superadmin', name: 'superadmin' },
]
const sizes = [
  { w: 1440, h: 1000, tag: 'desktop' },
  { w: 390, h: 844, tag: 'mobile' },
]

for (const { w, h, tag } of sizes) {
  for (const { path, name } of authed) {
    const page = await ctx.newPage()
    await page.setViewportSize({ width: w, height: h })
    await page.goto(BASE + path, { waitUntil: 'networkidle' })
    await page.waitForTimeout(400)
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    if (overflow > 0) console.log(`OVERFLOW ${name}@${tag}: ${overflow}px`)
    await page.screenshot({ path: `${OUT}/rs-${name}-${tag}.png`, fullPage: name === 'meeting-detail' })
    await page.close()
  }
}

// Unauthenticated login at both sizes
const anon = await browser.newContext()
for (const { w, h, tag } of sizes) {
  const page = await anon.newPage()
  await page.setViewportSize({ width: w, height: h })
  await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(400)
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  if (overflow > 0) console.log(`OVERFLOW login@${tag}: ${overflow}px`)
  await page.screenshot({ path: `${OUT}/rs-login-${tag}.png` })
  await page.close()
}

console.log('done', meetingId ? `(meeting ${meetingId})` : '(no meeting)')
await browser.close()
