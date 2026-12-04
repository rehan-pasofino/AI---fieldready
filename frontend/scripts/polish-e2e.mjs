/** Frontend quality pass E2E: toasts, notification a11y, skip link, visual depth. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const ctx = await browser.newContext()

const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(700)

// --- Visual depth: bento hero, sparkline, avatar stack ---
console.log((await page.locator('.hero').isVisible().catch(() => false)) ? 'PASS bento hero renders' : 'FAIL no hero')
console.log((await page.locator('.metric-spark').count()) > 0 ? 'PASS sparkline renders' : 'INFO no sparkline (needs recent meetings)')
console.log((await page.locator('.avatar-stack').count()) > 0 ? 'PASS participant avatars render' : 'INFO no avatar stack')
await page.screenshot({ path: `${OUT}/polish-dashboard-desktop.png` })

// --- Skip link: first Tab from top focuses it ---
await page.evaluate(() => document.activeElement?.blur())
await page.keyboard.press('Tab')
const skipFocused = await page.evaluate(() => document.activeElement?.classList.contains('skip-link'))
console.log(skipFocused ? 'PASS skip-link is first focusable' : 'FAIL skip-link not first in tab order')

// --- Notification panel a11y: Escape closes + restores focus to bell ---
await page.locator('.notif-wrap .icon-button').click()
await page.waitForTimeout(300)
const opened = await page.locator('.notif-panel').isVisible().catch(() => false)
await page.keyboard.press('Escape')
await page.waitForTimeout(200)
const closed = !(await page.locator('.notif-panel').isVisible().catch(() => false))
const bellFocused = await page.evaluate(() =>
  document.activeElement?.getAttribute('aria-controls') === 'notif-panel',
)
console.log(opened && closed ? 'PASS notification panel Escape-closes' : 'FAIL panel escape')
console.log(bellFocused ? 'PASS focus restored to bell' : 'FAIL focus not restored')

// --- Toast on a real mutation (branding save) ---
await page.goto(`${BASE}/admin/branding`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
await page.locator('.branding-form input').first().fill(`Polish ${Date.now()}`)
await page.getByRole('button', { name: 'Save branding' }).click()
await page.waitForTimeout(500)
const toast = await page.locator('.toast--success').isVisible().catch(() => false)
console.log(toast ? 'PASS success toast on save' : 'FAIL no toast')
await page.screenshot({ path: `${OUT}/polish-toast.png` })

// --- Meeting detail hierarchy ---
const meetings = JSON.parse(await (await ctx.request.get(`${BASE}/api/meetings`)).text())
const meetingId = meetings.data?.[0]?.id
if (meetingId) {
  await page.goto(`${BASE}/meetings/${meetingId}`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(500)
  await page.screenshot({ path: `${OUT}/polish-meeting-detail.png`, fullPage: true })
}

// --- Mobile: dashboard + overflow ---
await page.setViewportSize({ width: 390, height: 844 })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(500)
const overflow = await page.evaluate(
  () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
)
if (overflow > 0) console.log(`OVERFLOW dashboard@mobile: ${overflow}px`)
await page.screenshot({ path: `${OUT}/polish-dashboard-mobile.png` })

console.log('done')
await browser.close()
