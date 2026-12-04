/** SOP Generator E2E: per-org gating, nav placement, form flow, extraction,
 *  and the generate error path (dev org key is dead/absent — the wiring is
 *  what's under test; real generation needs a live key and stays out of CI).
 *
 *  Run with the dev stack up:  node scripts/sop-generator-e2e.mjs [outdir]
 */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
let pass = 0
let fail = 0
const check = (ok, msg) => {
  console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`)
  ok ? pass++ : fail++
}

const browser = await chromium.launch()
const ctx = await browser.newContext()

// dev-login (superadmin in the aicg org) + find own org id
const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
const orgs = JSON.parse(
  await (await ctx.request.get(`${BASE}/api/superadmin/orgs?q=aicg`)).text(),
)
const org = orgs.data?.find((o) => o.slug === 'aicg')
if (!org) {
  console.log('FAIL could not find the dev org — is the dev stack seeded?')
  process.exit(1)
}
const setFlag = (enabled) =>
  ctx.request.patch(`${BASE}/api/superadmin/orgs/${org.id}/sop-generator`, {
    data: { enabled },
  })
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })

// --- flag OFF: route bounces, no nav item ---
await setFlag(false)
await page.goto(`${BASE}/sop-generator`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
check(!page.url().includes('/sop-generator'), 'flag off → /sop-generator bounces away')
check(
  (await page.locator('.sidebar-nav a', { hasText: 'SOP Generator' }).count()) === 0,
  'flag off → no sidebar item',
)

// --- flag ON: nav + page render ---
await setFlag(true)
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
const navItem = page.locator('.sidebar a', { hasText: 'SOP Generator' })
check((await navItem.count()) > 0, 'flag on → sidebar shows SOP Generator')
await navItem.first().click()
await page.waitForTimeout(500)
check(page.url().includes('/sop-generator'), 'nav item routes to /sop-generator')
check(
  await page.getByPlaceholder('Paste the meeting transcript here…').isVisible(),
  'transcript composer renders',
)
const genBtn = page.getByRole('button', { name: 'Generate SOP' })
check(await genBtn.isDisabled(), 'Generate disabled while transcript empty')
await page.screenshot({ path: `${OUT}/sopgen-desktop.png` })

// --- transcript file extraction fills the composer ---
await page
  .locator('input[type="file"]')
  .setInputFiles({ name: 'call.txt', mimeType: 'text/plain', buffer: Buffer.from('We discussed the submittal process in detail.') })
await page.waitForTimeout(600)
const boxValue = await page
  .getByPlaceholder('Paste the meeting transcript here…')
  .inputValue()
check(boxValue.includes('submittal process'), 'uploaded .txt fills the transcript box')
check(await genBtn.isEnabled(), 'Generate enabled once transcript present')

// --- generate concludes cleanly whatever the key state ---
// Dead/absent SOP key → error banner. Working key → Claude actually replies
// (this tiny transcript classifies as a clarify) — either terminal state
// proves the SSE wiring; the run must never hang in the busy state.
await genBtn.click()
await page
  .waitForSelector('.banner-error, .clarify-card, .result-actions', { timeout: 90000 })
  .catch(() => {})
const outcome = (await page.locator('.banner-error').isVisible().catch(() => false))
  ? 'error'
  : (await page.locator('.clarify-card').isVisible().catch(() => false))
    ? 'clarify'
    : (await page.locator('.result-actions').isVisible().catch(() => false))
      ? 'sop'
      : 'none'
check(outcome !== 'none', `generate reaches a terminal state (got: ${outcome})`)
check(
  (await page.locator('.sop-md--streaming').count()) === 0,
  'busy/streaming state cleared after the run',
)

// --- superadmin panel: Gen badge + toggle row ---
await page.goto(`${BASE}/superadmin`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)
const searchBox = page.locator('input[placeholder*="Search"]').first()
if (await searchBox.isVisible().catch(() => false)) {
  await searchBox.fill('aicg')
  await page.waitForTimeout(600)
}
const orgRow = page.locator('.org-row, .org-item, li', { hasText: 'AICG' }).first()
await orgRow.click().catch(() => {})
await page.waitForTimeout(400)
check(
  (await page.getByText('SOP Generator', { exact: true }).count()) > 0,
  'superadmin panel shows the SOP Generator toggle row',
)

// --- mobile: tab before Settings, zero horizontal overflow ---
await page.setViewportSize({ width: 390, height: 844 })
await page.goto(`${BASE}/sop-generator`, { waitUntil: 'networkidle' })
await page.waitForTimeout(500)
const tabs = await page.locator('.bottom-nav a').allTextContents()
const genIdx = tabs.findIndex((t) => t.includes('Generate'))
const settingsIdx = tabs.findIndex((t) => t.includes('Settings'))
check(genIdx !== -1, 'mobile bottom nav shows the Generate tab')
check(settingsIdx === tabs.length - 1, 'Settings stays the last tab')
check(genIdx < settingsIdx, 'Generate tab sits before Settings')
const overflow = await page.evaluate(
  () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
)
check(overflow <= 0, `zero horizontal overflow at 390px (delta ${overflow})`)
await page.screenshot({ path: `${OUT}/sopgen-mobile.png` })

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
