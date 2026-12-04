/** Verify "Powered by AICG" white-label placements: page-foot credit on every
 * page (except the viewport-locked SOP chat), user-menu footer, sidebar.
 * The credit is ALWAYS on (sole AICG attribution) — no dev-org logo needed. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const ctx = await browser.newContext()

const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 390, height: 844 })

// --- 1. Page-foot credit on regular pages (mobile) ---
for (const [path, label] of [['/dashboard', 'dashboard'], ['/tasks', 'tasks'], ['/settings', 'settings']]) {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(500)
  const credit = page.locator('.app-credit .powered-by')
  await credit.scrollIntoViewIfNeeded().catch(() => {})
  console.log((await credit.isVisible().catch(() => false)) ? `PASS page credit on ${label}` : `FAIL page credit missing on ${label}`)
  const overflowX = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  console.log(!overflowX ? `PASS no horizontal overflow (${label})` : `FAIL horizontal overflow (${label})`)
}
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
await page.locator('.app-credit .powered-by').scrollIntoViewIfNeeded().catch(() => {})
await page.screenshot({ path: `${OUT}/credit-dashboard-mobile.png` })

// --- 2. SOP chat: excluded (viewport-locked layout must not scroll) ---
await page.goto(`${BASE}/sop`, { waitUntil: 'networkidle' })
await page.waitForTimeout(500)
console.log((await page.locator('.app-credit').count()) === 0 ? 'PASS SOP page has no foot credit (viewport-locked)' : 'FAIL SOP page grew a foot credit')

// --- 3. User menu: credit footer ---
await page.locator('.user-trigger').click()
await page.waitForTimeout(300)
console.log((await page.locator('.user-menu-credit .powered-by').isVisible().catch(() => false)) ? 'PASS user-menu credit visible' : 'FAIL user-menu credit missing')
await page.screenshot({ path: `${OUT}/credit-usermenu-mobile.png` })
await page.keyboard.press('Escape')

// --- 4. Topbar: org mark (logo OR monogram), no credit inside the bar ---
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
// The mobile bar carries no org mark (removed 2026-07-31 — the app icon /
// tab title / user menu carry the identity); guard against it creeping back.
const topbarMark =
  (await page.locator('.topbar-logo').count()) + (await page.locator('.topbar-monogram').count())
console.log(topbarMark === 0 ? 'PASS topbar has no org mark (mobile)' : 'FAIL org mark back in the topbar')
console.log((await page.locator('.topbar .powered-by').count()) === 0 ? 'PASS no credit inside the topbar' : 'FAIL credit still in topbar')

// --- 5. Desktop: sidebar credit + page-foot credit coexist ---
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(500)
console.log((await page.locator('.sidebar-credit .powered-by').isVisible().catch(() => false)) ? 'PASS sidebar credit renders (desktop)' : 'FAIL sidebar credit missing')
const desktopCredit = page.locator('.app-credit .powered-by')
await desktopCredit.scrollIntoViewIfNeeded().catch(() => {})
console.log((await desktopCredit.isVisible().catch(() => false)) ? 'PASS page credit renders on desktop too' : 'FAIL page credit missing on desktop')

await browser.close()
