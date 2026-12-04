/**
 * Design-system depth E2E: disclosure-composable regression, Dialog (focus trap
 * + scroll lock + focus restore), Tooltip hover/focus, SOP Textarea auto-grow.
 * Needs both servers up (backend :8000, preview :4381). Usage: node design-system-e2e.mjs [OUT]
 */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const log = (ok, msg) => console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`)

const browser = await chromium.launch()
const ctx = await browser.newContext()

const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.waitForTimeout(500)

// --- 1. Disclosure regression: bell opens, Escape closes + restores focus ---
await page.locator('.notif-wrap .icon-button').click()
await page.waitForTimeout(250)
const bellOpened = await page.locator('.notif-panel').isVisible().catch(() => false)
await page.keyboard.press('Escape')
await page.waitForTimeout(200)
const bellClosed = !(await page.locator('.notif-panel').isVisible().catch(() => false))
const bellRestored = await page.evaluate(
  () => document.activeElement?.getAttribute('aria-controls') === 'notif-panel',
)
log(bellOpened && bellClosed, 'notification panel opens + Escape-closes (composable)')
log(bellRestored, 'focus restored to bell after Escape')

// Outside-click closes the panel (composable contains() path)
await page.locator('.notif-wrap .icon-button').click()
await page.waitForTimeout(200)
await page.mouse.click(700, 500)
await page.waitForTimeout(200)
log(!(await page.locator('.notif-panel').isVisible().catch(() => false)), 'outside-click closes panel')

// --- 2. Tooltip: hidden at rest, visible on hover AND keyboard focus ---
const tipOpacity = () =>
  page.evaluate(() => {
    const el = document.querySelector('.notif-wrap .tt-label')
    return el ? Number(getComputedStyle(el).opacity) : -1
  })
await page.mouse.move(10, 10)
await page.waitForTimeout(150)
const tipRest = await tipOpacity()
await page.locator('.notif-wrap .icon-button').hover()
await page.waitForTimeout(250)
const tipHover = await tipOpacity()
log(tipRest < 0.5 && tipHover > 0.5, `tooltip hidden at rest (${tipRest}) + shown on hover (${tipHover})`)
// Real keyboard focus (Tab) — the tooltip reveals on :focus-visible only, so
// programmatic .focus() (and mobile taps) deliberately do NOT show it.
await page.mouse.move(10, 10)
await page.evaluate(() => (document.activeElement instanceof HTMLElement) && document.activeElement.blur())
let bellFocused = false
for (let i = 0; i < 25 && !bellFocused; i++) {
  await page.keyboard.press('Tab')
  bellFocused = await page.evaluate(() => document.activeElement?.closest('.notif-wrap') !== null)
}
await page.waitForTimeout(250)
log(bellFocused && (await tipOpacity()) > 0.5, 'tooltip shown on keyboard focus (focus-visible)')
await page.keyboard.press('Escape')

// --- 3. Dialog: create + suspend an org, then exercise the delete-confirm modal ---
const slug = 'dstest' + Math.floor(performance.now())
const created = await ctx.request.post(`${BASE}/api/superadmin/orgs`, {
  data: { name: 'DS Test Org', slug, admin_email: 'user@example.com', anthropic_api_key: null },
})
const createdBody = JSON.parse(await created.text())
const orgId = createdBody.data?.org?.id
await ctx.request.post(`${BASE}/api/superadmin/orgs/${orgId}/deactivate`)

await page.goto(`${BASE}/superadmin`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
// Filter by the unique slug only — the rendered tenant suffix is config-derived
// (VITE_APP_ORIGIN in prod, current host in dev), not a fixed domain.
const row = page.locator('.org-row', { hasText: slug })
// Rows are accordions now — lifecycle actions live in the expanded panel
await row.locator('.org-head').click()
await row.getByRole('button', { name: 'Delete permanently' }).click()
await page.waitForTimeout(300)

const dlgVisible = await page.locator('[role="dialog"][aria-modal="true"]').isVisible().catch(() => false)
log(dlgVisible, 'delete Dialog opens (role=dialog, aria-modal)')
const scrollLocked = await page.evaluate(() => getComputedStyle(document.body).overflow === 'hidden')
log(scrollLocked, 'body scroll locked while Dialog open')

// Focus trap: tabbing stays inside the panel
await page.keyboard.press('Tab')
await page.keyboard.press('Tab')
await page.keyboard.press('Tab')
const trapped = await page.evaluate(
  () => !!document.querySelector('.dialog-panel')?.contains(document.activeElement),
)
log(trapped, 'focus trapped inside Dialog on Tab')

// Escape closes + restores focus to the trigger
await page.keyboard.press('Escape')
await page.waitForTimeout(250)
const dlgClosed = !(await page.locator('[role="dialog"]').isVisible().catch(() => false))
const trigRestored = await page.evaluate(() =>
  (document.activeElement?.textContent ?? '').includes('Delete permanently'),
)
log(dlgClosed, 'Escape closes Dialog')
log(trigRestored, 'focus restored to trigger after Escape')
const unlocked = await page.evaluate(() => getComputedStyle(document.body).overflow !== 'hidden')
log(unlocked, 'body scroll unlocked after close')

// Scrim click closes
await row.getByRole('button', { name: 'Delete permanently' }).click()
await page.waitForTimeout(250)
await page.locator('.dialog-scrim').click({ position: { x: 6, y: 6 } })
await page.waitForTimeout(250)
log(!(await page.locator('[role="dialog"]').isVisible().catch(() => false)), 'scrim click closes Dialog')

// Confirm the delete (also cleans up the test org)
await row.getByRole('button', { name: 'Delete permanently' }).click()
await page.waitForTimeout(250)
await page.locator('[role="dialog"]').getByRole('button', { name: 'Erase all data' }).click()
await page.waitForTimeout(600)
const gone = !(await page.getByText(`${slug}.fieldready.com`).first().isVisible().catch(() => false))
log(gone, 'confirm button deletes the org (row removed)')
await page.screenshot({ path: `${OUT}/ds-superadmin.png` })

// --- 4. SOP Textarea: auto-grow, Shift+Enter newline (no send), Enter sends ---
await page.goto(`${BASE}/sop`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
const ta = page.locator('.composer textarea')
await ta.focus()
const h0 = await ta.evaluate((el) => el.clientHeight)
await ta.type('line one')
await page.keyboard.down('Shift')
await page.keyboard.press('Enter')
await page.keyboard.up('Shift')
await ta.type('line two')
await page.keyboard.down('Shift')
await page.keyboard.press('Enter')
await page.keyboard.up('Shift')
await ta.type('line three')
await page.waitForTimeout(200)
const h1 = await ta.evaluate((el) => el.clientHeight)
const hasNewline = (await ta.inputValue()).includes('\n')
const userTurnsBefore = await page.locator('.bubble--user').count()
log(h1 > h0, `textarea auto-grows on multiline (${h0}px -> ${h1}px)`)
log(hasNewline && userTurnsBefore === 0, 'Shift+Enter inserts newline without sending')
await page.screenshot({ path: `${OUT}/ds-sop-grown.png` })

await page.keyboard.press('Enter')
await page.waitForTimeout(400)
const userTurnsAfter = await page.locator('.bubble--user').count()
const cleared = (await ta.inputValue()) === ''
const h2 = await ta.evaluate((el) => el.clientHeight)
log(userTurnsAfter === 1, 'Enter submits (user turn added)')
log(cleared && h2 <= h1, `textarea shrinks after send (${h1}px -> ${h2}px)`)

// --- 5. Zero horizontal overflow at both viewports on touched surfaces ---
const overflowAt = async (path) => {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(300)
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
}
for (const [w, h] of [[1440, 1000], [390, 844]]) {
  await page.setViewportSize({ width: w, height: h })
  for (const path of ['/dashboard', '/superadmin', '/sop']) {
    const ov = await overflowAt(path)
    log(ov <= 0, `no horizontal overflow ${path} @ ${w} (${ov}px)`)
  }
}

console.log('done')
await browser.close()
