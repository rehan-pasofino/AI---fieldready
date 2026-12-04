/** Verify the two mobile fixes: notification panel on-screen + admin back link. */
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

// 1. Notification panel fully on-screen
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(500)
await page.locator('.notif-wrap .icon-button').click()
await page.waitForTimeout(300)
const box = await page.locator('.notif-panel').boundingBox()
if (box) {
  const onScreen = box.x >= 0 && box.x + box.width <= 390
  console.log(onScreen ? `PASS panel on-screen (x=${box.x.toFixed(0)}, w=${box.width.toFixed(0)})` : `FAIL panel off-screen (x=${box.x.toFixed(0)}, w=${box.width.toFixed(0)})`)
} else {
  console.log('FAIL panel not found')
}
await page.screenshot({ path: `${OUT}/fix-notif-mobile.png` })

// 2. Admin back link present on mobile
await page.keyboard.press('Escape')
await page.goto(`${BASE}/admin/team`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
const backVisible = await page.locator('.back-link').isVisible().catch(() => false)
console.log(backVisible ? 'PASS admin back link visible on mobile' : 'FAIL no back link')
await page.screenshot({ path: `${OUT}/fix-admin-back-mobile.png` })
await page.locator('.back-link').click()
await page.waitForURL('**/settings')
console.log('PASS back link returns to Settings')

// 3. Back link hidden on desktop (sidebar handles nav)
await page.setViewportSize({ width: 1440, height: 900 })
await page.goto(`${BASE}/admin/team`, { waitUntil: 'networkidle' })
await page.waitForTimeout(300)
const backHidden = !(await page.locator('.back-link').isVisible().catch(() => false))
console.log(backHidden ? 'PASS back link hidden on desktop' : 'INFO back link shows on desktop')

console.log('done')
await browser.close()
