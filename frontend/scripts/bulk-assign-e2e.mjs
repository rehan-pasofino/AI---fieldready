/** Bulk-assign E2E: select items → dialog → assign member + external to all.
 *
 *  Needs the dev stack (uvicorn :8000, vite :4381) + the seeded demo meeting
 *  (execution/seed_demo_meeting.py).
 *
 *  Run: node scripts/bulk-assign-e2e.mjs [outdir]
 */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const MEETING = '11111111-2222-3333-4444-555555555555'
const OUT = process.argv[2] ?? '.'
let pass = 0
let fail = 0
const check = (ok, msg) => {
  console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`)
  ok ? pass++ : fail++
}
const CONTACT_NAME = `E2E Bulk Sub ${Date.now() % 100000}`
const CONTACT_EMAIL = `e2e-bulk-${Date.now() % 100000}@example.com`

const browser = await chromium.launch()
const ctx = await browser.newContext()

// dev-login + clean slate: unassign/reopen the demo meeting's items
const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
const detail = JSON.parse(await (await ctx.request.get(`${BASE}/api/meetings/${MEETING}`)).text())
if (!detail.data) {
  console.log('FAIL demo meeting missing — run execution/seed_demo_meeting.py first')
  process.exit(1)
}
for (const it of detail.data.action_items) {
  if (it.status === 'done') await ctx.request.post(`${BASE}/api/action-items/${it.id}/reopen`)
  await ctx.request.post(`${BASE}/api/action-items/${it.id}/assign`, {
    data: { assigned_to: [], external_contact_ids: [] },
  })
}
const members = JSON.parse(await (await ctx.request.get(`${BASE}/api/org/members`)).text())
const member = (members.data ?? [])[0]
if (!member) {
  console.log('FAIL no org members in dev org')
  process.exit(1)
}
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/meetings/${MEETING}`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)

// --- selection: checkboxes on open items, bar reacts ---
const checks = page.locator('.item-check')
const openCount = await checks.count()
check(openCount >= 2, `open items have checkboxes (${openCount})`)
check((await page.locator('.bulk-bar').count()) === 0, 'no bar before any selection')

await checks.nth(0).check()
await checks.nth(1).check()
await page.waitForTimeout(300)
check(
  (await page.locator('.bulk-count').textContent())?.trim() === '2 selected',
  'bar shows "2 selected"',
)

// select-all + clear round trip
await page.locator('.bulk-link').click()
await page.waitForTimeout(300)
check(
  (await page.locator('.bulk-count').textContent())?.trim() === `${openCount} selected`,
  `"Select all open" selects every open item (${openCount})`,
)
check((await page.locator('.bulk-link').count()) === 0, 'select-all link hides once all selected')
await page.getByRole('button', { name: 'Clear' }).click()
await page.waitForTimeout(300)
check((await page.locator('.bulk-bar').count()) === 0, 'Clear empties the selection')

// re-select two and remember their task texts
await checks.nth(0).check()
await checks.nth(1).check()
const taskA = (await page.locator('.item').nth(0).locator('.item-task').textContent())?.trim()
const taskB = (await page.locator('.item').nth(1).locator('.item-task').textContent())?.trim()

// --- bulk dialog: stage a member ---
await page.getByRole('button', { name: 'Assign selected' }).click()
await page.waitForTimeout(400)
const dialog = page.getByRole('dialog')
check(await dialog.getByText('Assign 2 items').isVisible(), 'dialog opens titled "Assign 2 items"')
check(
  await dialog.getByText('no one is removed').isVisible(),
  'dialog explains ADD semantics',
)
const commitBtn = dialog.getByRole('button', { name: /^Assign to 2 items$/ })
check(await commitBtn.isDisabled(), 'commit disabled before anyone is staged')

const bulkSelect = dialog.locator('select')
await bulkSelect.selectOption(member.id)
await page.waitForTimeout(300)
check(
  (await dialog.locator('.assignee-chip', { hasText: member.name }).count()) === 1,
  `picked member staged as a chip (${member.name})`,
)
check(
  (await bulkSelect.evaluate((el) => el.value)) === '',
  'select face resets to placeholder after pick',
)

// --- NEW_CONTACT sentinel: dialogs swap (bulk closes → contact → bulk reopens) ---
await bulkSelect.selectOption('__new__')
await page.waitForTimeout(400)
check(
  await page.getByRole('dialog').getByText('New external contact').isVisible(),
  'contact dialog opens (bulk dialog swapped out)',
)
await page.getByLabel('Name').fill(CONTACT_NAME)
await page.getByLabel('Email').fill(CONTACT_EMAIL)
await page.getByRole('button', { name: 'Save contact' }).click()
await page.waitForTimeout(600)
check(
  await page.getByRole('dialog').getByText('Assign 2 items').isVisible(),
  'bulk dialog reopens after saving the contact',
)
check(
  (await page.getByRole('dialog').locator('.assignee-chip', { hasText: member.name }).count()) === 1,
  'member chip survived the dialog swap',
)
check(
  (await page
    .getByRole('dialog')
    .locator('.assignee-chip--external', { hasText: CONTACT_NAME })
    .count()) === 1,
  'new contact staged as an external chip',
)

// --- commit ---
await page.getByRole('dialog').getByRole('button', { name: /^Assign to 2 items$/ }).click()
await page.waitForTimeout(1200)
check((await page.getByRole('dialog').count()) === 0, 'dialog closes after commit')
check((await page.locator('.bulk-bar').count()) === 0, 'selection cleared after commit')

for (const task of [taskA, taskB]) {
  const row = page.locator('.item').filter({ hasText: task }).first()
  check(
    (await row.locator('.assignee-chip', { hasText: member.name }).count()) === 1,
    `"${task?.slice(0, 24)}…" shows ${member.name}`,
  )
  check(
    (await row.locator('.assignee-chip--external', { hasText: CONTACT_NAME }).count()) === 1,
    `"${task?.slice(0, 24)}…" shows the external contact`,
  )
}
await page.screenshot({ path: `${OUT}/bulk-assigned-desktop.png` })

// --- mobile: no horizontal overflow with checkboxes present ---
await page.setViewportSize({ width: 390, height: 844 })
await page.waitForTimeout(500)
const overflow = await page.evaluate(
  () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
)
check(overflow <= 0, `zero horizontal overflow at 390px (delta ${overflow})`)
await page.screenshot({ path: `${OUT}/bulk-assigned-mobile.png` })

// --- cleanup: unassign everything, delete the E2E contact ---
const boot2 = await ctx.newPage()
await boot2.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
const detail2 = JSON.parse(
  await (await ctx.request.get(`${BASE}/api/meetings/${MEETING}`)).text(),
)
for (const it of detail2.data.action_items) {
  await ctx.request.post(`${BASE}/api/action-items/${it.id}/assign`, {
    data: { assigned_to: [], external_contact_ids: [] },
  })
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
