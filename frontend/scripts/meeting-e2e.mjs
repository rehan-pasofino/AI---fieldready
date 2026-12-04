/** Meeting Intelligence E2E: dashboard → detail → assign → complete → /assigned. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })

await page.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)

// Real meeting shows on the dashboard
const hasMeeting = await page.getByText('AICG', { exact: false }).first().isVisible().catch(() => false)
console.log(hasMeeting ? 'PASS meeting on dashboard' : 'FAIL no meeting')
await page.screenshot({ path: `${OUT}/mi-dashboard.png` })

// Open detail — real summary (in its tab since the 2026-08 redesign) + action items
await page.locator('.meeting-row').first().click()
await page.waitForURL('**/meetings/**')
await page.waitForTimeout(400)
await page.locator('[role="tab"]', { hasText: 'Summary' }).click()
await page.waitForTimeout(200)
const hasSummary = await page.locator('.summary-prose').isVisible().catch(() => false)
console.log(hasSummary ? 'PASS summary rendered' : 'FAIL no summary')
await page.screenshot({ path: `${OUT}/mi-detail.png`, fullPage: true })
await page.locator('[role="tab"]', { hasText: 'Action items' }).click()
await page.waitForTimeout(200)
const itemCount = await page.locator('.item').count()
console.log(itemCount > 0 ? `PASS ${itemCount} action items` : 'FAIL no items')

// Assign the first assignable item (stage in the dropdown, then CONFIRM with
// the Assign/Reassign button — selecting alone stages, it never assigns), then
// mark it done from within the same item row.
const firstItem = page.locator('.item').filter({ has: page.locator('.select-control select') }).first()
const firstSelect = firstItem.locator('.select-control select')
const optionValues = await firstSelect.locator('option').evaluateAll((opts) =>
  opts.map((o) => o.value).filter(Boolean),
)
if (optionValues.length) {
  await firstSelect.selectOption(optionValues[0])
  await firstItem.getByRole('button', { name: /^(Assign|Update)$/ }).click()
  await page.waitForTimeout(500)
  const markDone = firstItem.getByRole('button', { name: 'Mark done' })
  const canComplete = await markDone.isVisible().catch(() => false)
  console.log(canComplete ? 'PASS assigned (mark-done appeared)' : 'FAIL assign')
  if (canComplete) {
    await markDone.click()
    await page.waitForTimeout(500)
    const donePill = await page.getByText('Done', { exact: true }).first().isVisible().catch(() => false)
    console.log(donePill ? 'PASS marked done' : 'FAIL complete')
  }
} else {
  console.log('SKIP assign — no members in dropdown')
}

// /tasks reflects it (formerly /assigned)
await page.goto(`${BASE}/tasks`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
const onAssigned = await page.locator('.item').count()
console.log(onAssigned > 0 ? 'PASS item in /tasks' : 'INFO /tasks empty')
await page.screenshot({ path: `${OUT}/mi-assigned.png` })

await browser.close()
