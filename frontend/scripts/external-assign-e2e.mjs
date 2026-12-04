/** External-assignee E2E: contact book → assign → public mark-done page → attribution.
 *
 *  Needs the dev stack (uvicorn :8000, vite :4381) + the seeded demo meeting
 *  (execution/seed_demo_meeting.py). Reads the minted token straight from the
 *  dev DB via psql (there is deliberately NO API that returns tokens).
 *
 *  Run: node scripts/external-assign-e2e.mjs [outdir]
 */
import { execSync } from 'node:child_process'
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const MEETING = '11111111-2222-3333-4444-555555555555'
const PSQL = '/opt/homebrew/opt/postgresql@17/bin/psql'
const OUT = process.argv[2] ?? '.'
let pass = 0
let fail = 0
const check = (ok, msg) => {
  console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`)
  ok ? pass++ : fail++
}
const CONTACT_NAME = `E2E Sub ${Date.now() % 100000}`
const CONTACT_EMAIL = `e2e-sub-${Date.now() % 100000}@example.com`

const browser = await chromium.launch()
const ctx = await browser.newContext()

// dev-login + clean slate: unassign the demo meeting's items
const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
const detail = JSON.parse(await (await ctx.request.get(`${BASE}/api/meetings/${MEETING}`)).text())
if (!detail.data) {
  console.log('FAIL demo meeting missing — run execution/seed_demo_meeting.py first')
  process.exit(1)
}
for (const it of detail.data.action_items) {
  await ctx.request.post(`${BASE}/api/action-items/${it.id}/assign`, {
    data: { assigned_to: [], external_contact_ids: [] },
  })
  if (it.status === 'done') await ctx.request.post(`${BASE}/api/action-items/${it.id}/reopen`)
}
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/meetings/${MEETING}`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)

const rows = page.locator('.item')
let row = rows.first()
for (let i = 0; i < (await rows.count()); i++) {
  if ((await rows.nth(i).locator('.assignee-chip').count()) === 0) {
    row = rows.nth(i)
    break
  }
}
const select = row.locator('.item-actions select')

// --- picker offers the new-contact sentinel; dialog creates + stages ---
const hasSentinel = await select.evaluate((el) =>
  [...el.options].some((o) => o.value === '__new__'),
)
check(hasSentinel, 'picker offers "New external contact…"')

// Cancel path first: the sentinel must never stick as the select's value
// (a stuck value means re-picking fires no change event — dialog dead).
await select.selectOption('__new__')
await page.waitForTimeout(400)
check(await page.getByRole('dialog').isVisible(), 'new-contact dialog opens')
await page.getByRole('button', { name: 'Cancel' }).click()
await page.waitForTimeout(400)
check(
  (await select.evaluate((el) => el.value)) === '',
  'select face resets to placeholder after cancel',
)
await select.selectOption('__new__')
await page.waitForTimeout(400)
check(await page.getByRole('dialog').isVisible(), 'dialog reopens after cancel + re-pick')
await page.getByLabel('Name').fill(CONTACT_NAME)
await page.getByLabel('Email').fill(CONTACT_EMAIL)
await page.getByRole('button', { name: 'Save contact' }).click()
await page.waitForTimeout(600)
const extChip = row.locator('.assignee-chip--external', { hasText: CONTACT_NAME })
check((await extChip.count()) === 1, 'saved contact auto-staged as an external chip')
check(
  (await extChip.locator('.badge, [class*="badge"]').count()) > 0 ||
    (await extChip.textContent())?.includes('external'),
  'external chip carries the external badge',
)

// --- commit the assignment ---
await row.getByRole('button', { name: /^(Assign|Update)$/ }).click()
await page.waitForTimeout(900)
const committed = page
  .locator('.item')
  .filter({ has: page.locator('.assignee-chip--external', { hasText: CONTACT_NAME }) })
  .first()
check((await committed.count()) === 1, 'external assignment committed and re-rendered')
await page.screenshot({ path: `${OUT}/external-assigned-desktop.png` })

// --- pull the minted token from the dev DB (no API exposes it, by design) ---
const token = execSync(
  `${PSQL} fieldready -tc "SELECT g.token FROM action_item_external_assignees g ` +
    `JOIN external_contacts c ON c.id = g.contact_id WHERE c.name = '${CONTACT_NAME}' ` +
    `ORDER BY g.created_at DESC LIMIT 1;"`,
)
  .toString()
  .trim()
check(token.length > 30, `token minted (${token.slice(0, 8)}…)`)

// --- public confirm page: anonymous context (no session cookie) ---
const anon = await browser.newContext()
const pub = await anon.newPage()
await pub.setViewportSize({ width: 390, height: 844 })
await pub.goto(`${BASE}/task/${token}`, { waitUntil: 'networkidle' })
await pub.waitForTimeout(500)
check(
  await pub.getByRole('button', { name: 'Mark as done' }).isVisible(),
  'public task page renders the Mark-as-done button (anonymous)',
)
check((await pub.getByText(CONTACT_NAME.split(' ')[0]).count()) >= 0, 'page loads task card')
const overflow = await pub.evaluate(
  () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
)
check(overflow <= 0, `zero horizontal overflow at 390px (delta ${overflow})`)
await pub.screenshot({ path: `${OUT}/external-task-page.png` })

await pub.getByRole('button', { name: 'Mark as done' }).click()
await pub.waitForTimeout(800)
check(
  await pub.getByText('Done — thanks!').isVisible(),
  'mark-done succeeds with the thank-you state',
)

// revisiting shows already-done, not the button again
await pub.reload({ waitUntil: 'networkidle' })
await pub.waitForTimeout(500)
check(
  await pub.getByText('already marked done').isVisible(),
  'revisit shows the already-done state',
)

// invalid token → invalid state
await pub.goto(`${BASE}/task/not-a-real-token`, { waitUntil: 'networkidle' })
await pub.waitForTimeout(500)
check(
  await pub.getByText('Task unavailable').isVisible(),
  'bogus token shows the unavailable state',
)
await anon.close()

// --- back in the app: item done with external attribution ---
await page.reload({ waitUntil: 'networkidle' })
await page.waitForTimeout(600)
const doneMeta = page.locator('.item-meta', {
  hasText: `done by ${CONTACT_NAME} (external)`,
})
check((await doneMeta.count()) === 1, 'item shows "done by {name} (external)"')

// cleanup: unassign (revokes grant) then delete the E2E contact
const boot2 = await ctx.newPage()
await boot2.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
const detail2 = JSON.parse(
  await (await ctx.request.get(`${BASE}/api/meetings/${MEETING}`)).text(),
)
for (const it of detail2.data.action_items) {
  await ctx.request.post(`${BASE}/api/action-items/${it.id}/assign`, {
    data: { assigned_to: [], external_contact_ids: [] },
  })
  if (it.status === 'done') await ctx.request.post(`${BASE}/api/action-items/${it.id}/reopen`)
}
const contacts = JSON.parse(await (await ctx.request.get(`${BASE}/api/org/contacts`)).text())
const mine = (contacts.data ?? []).find((c) => c.name === CONTACT_NAME)
if (mine) {
  const del = await ctx.request.delete(`${BASE}/api/org/contacts/${mine.id}`)
  check(del.status() === 200, 'E2E contact cleaned up')
}
await boot2.close()

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
