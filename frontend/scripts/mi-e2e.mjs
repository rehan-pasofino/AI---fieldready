/** Meeting Intelligence completeness E2E: notifications panel + dashboard search. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const ctx = await browser.newContext()

const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })

// Identify self + the seeded meeting, then assign an item to self to guarantee a notification
const me = JSON.parse(await (await ctx.request.get(`${BASE}/api/auth/me`)).text())
const selfId = me.data?.id
const meetings = JSON.parse(await (await ctx.request.get(`${BASE}/api/meetings`)).text())
const meetingId = meetings.data?.[0]?.id
let meetingTitle = meetings.data?.[0]?.title ?? ''
if (meetingId) {
  const detail = JSON.parse(await (await ctx.request.get(`${BASE}/api/meetings/${meetingId}`)).text())
  const item = detail.data?.action_items?.[0]
  if (item && selfId) {
    await ctx.request.post(`${BASE}/api/action-items/${item.id}/assign`, {
      data: { assigned_to: selfId },
    })
  }
}
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)

// --- Notifications ---
const badgeBefore = await page.locator('.notif-badge').isVisible().catch(() => false)
console.log(badgeBefore ? 'PASS unread badge visible' : 'INFO no unread badge (no notifications)')

await page.locator('.notif-wrap .icon-button').click()
await page.waitForTimeout(400)
const panelVisible = await page.locator('.notif-panel').isVisible().catch(() => false)
console.log(panelVisible ? 'PASS notification panel opens' : 'FAIL panel did not open')
const notifCount = await page.locator('.notif-item').count()
console.log(notifCount > 0 ? `PASS ${notifCount} notifications listed` : 'INFO panel empty')
await page.screenshot({ path: `${OUT}/mi-notifications-desktop.png` })

if (await page.locator('.notif-mark-all').isVisible().catch(() => false)) {
  await page.locator('.notif-mark-all').click()
  await page.waitForTimeout(400)
  const badgeAfter = await page.locator('.notif-badge').isVisible().catch(() => false)
  console.log(!badgeAfter ? 'PASS mark-all cleared the badge' : 'FAIL badge still shows')
}

// --- Dashboard search ---
await page.keyboard.press('Escape')
const term = (meetingTitle.split(' ')[0] || 'a').slice(0, 4)
await page.locator('.meeting-search input').fill(term)
await page.locator('.meeting-search input').press('Enter')
await page.waitForTimeout(500)
const afterSearch = await page.locator('.meeting-row').count()
console.log(afterSearch > 0 ? `PASS search "${term}" shows ${afterSearch} meeting(s)` : 'FAIL search filtered everything out')

await page.locator('.meeting-search input').fill('zzz-no-such-meeting')
await page.locator('.meeting-search input').press('Enter')
await page.waitForTimeout(500)
const noMatch = await page.getByText('No meetings match', { exact: false }).isVisible().catch(() => false)
console.log(noMatch ? 'PASS empty-search state shows' : 'FAIL no empty-search state')

// --- Mobile overflow ---
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.setViewportSize({ width: 390, height: 844 })
await page.waitForTimeout(300)
await page.locator('.notif-wrap .icon-button').click()
await page.waitForTimeout(300)
const overflow = await page.evaluate(
  () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
)
if (overflow > 0) console.log(`OVERFLOW dashboard@mobile: ${overflow}px`)
await page.screenshot({ path: `${OUT}/mi-notifications-mobile.png` })

console.log('done')
await browser.close()
