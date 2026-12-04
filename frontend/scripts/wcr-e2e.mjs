/* WCR end-to-end: create project → sync schedule → tag milestones → wizard →
 * gate blocks → fixes → generate → PDF serves. Ports the prototype's checks
 * onto the production stack.
 *
 * Prereqs: dev stack running (backend :8000 w/ DEV_AUTH_ENABLED, vite :4381),
 * dev org has wcr_enabled=true, java + pango installed (real MPXJ + WeasyPrint).
 * Run: node scripts/wcr-e2e.mjs
 */
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const FIXTURE = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '../../backend/tests/fixtures/wcr/ve_example_schedule.xml',
)

let pass = 0
let fail = 0
const ok = (name, cond) => {
  cond ? pass++ : fail++
  console.log(`${cond ? 'PASS' : 'FAIL'} — ${name}`)
}

const browser = await chromium.launch()
// Explicit context so a second (mobile) page can share the dev-login cookie
const context = await browser.newContext({ viewport: { width: 1440, height: 950 } })
const page = await context.newPage()

await page.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })

// ---------------- projects page reachable via nav ----------------
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
ok('sidebar shows Client Reports (admin + wcr_enabled)',
  await page.locator('.sidebar-nav a[href="/reports"]').isVisible())

await page.goto(`${BASE}/reports`, { waitUntil: 'networkidle' })

// Clean slate note: re-runs create a fresh uniquely-named project each time.
const stamp = Date.now().toString().slice(-6)
const projName = `E2E Vista Endo ${stamp}`

// ---------------- create project ----------------
// One "Project number" field feeds name/number/initials; clients are
// structured name+email rows (email lands in the report email's To line)
await page.locator('button:has-text("New project")').first().click()
await page.getByLabel('Project number').fill(projName)
await page.locator('.client-row').first().getByLabel('Name').fill('Dr. Patel')
await page.locator('.client-row').first().getByLabel('Email').fill('user@example.com')
await page.locator('button:has-text("Add client")').click()
await page.locator('.client-row').nth(1).getByLabel('Name').fill('Sam Owner')
await page.locator('.client-row').nth(1).getByLabel('Email').fill('user@example.com')
await page.locator('.client-row--single').first().getByLabel('Email').fill('user@example.com')
await page.locator('.team-col').nth(1).getByLabel('Name').fill('Esteban Reyes')
await page.locator('.team-col').nth(1).getByLabel('Email').fill('user@example.com')
await page.locator('button:has-text("Create project")').click()
await page.waitForURL('**/reports/**')
ok('project created → lands on the wizard', true)

// ---------------- step 1: sync the fixture schedule ----------------
await page.locator('input[type="file"][accept*=".mpp"]').setInputFiles(FIXTURE)
await page.waitForSelector('.parse li', { timeout: 60000 }) // JVM cold start
const parseTxt = await page.locator('.parse').textContent()
ok('real MPXJ ingest: 65 tasks read', parseTxt.includes('65 tasks read'))
ok('stale rollup surfaced from the file', parseTxt.toLowerCase().includes('stale rollup'))

// ---------------- milestone tagging (first sync → orig freezes) ----------------
await page.waitForSelector('.ms-pick')
// Tag two tasks: #28 (1-Side Drywall — 100% complete on a past date in the
// fixture → trips gate rule 2 "no actual recorded") and #59
for (const id of [28, 59]) {
  await page.locator(`#mst-${id}`).check()
}
// Save WITHOUT a Turnover label first → the wizard must block at step 1
await page.locator('button:has-text("Save milestones")').click()
await page.waitForSelector('.turnover-warn', { timeout: 10000 })
ok('no-Turnover save shows the blocking warning', true)
ok('steps stay locked without a Turnover milestone',
  await page.locator('.step:has-text("Review computed")').isDisabled())

// Fix: relabel #59 as the Turnover milestone → save unlocks the wizard
await page.locator('.ms-row:has(#mst-59) .ms-label-input').fill('Turnover')
await page.locator('button:has-text("Save milestones")').click()
await page.waitForSelector('.ms-setup', { state: 'detached' })
ok('milestones tagged from the picker (Turnover set)', true)

// ---------------- flexible report dates (custom start + end) ----------------
const projUrlId = page.url().split('/reports/')[1].split('?')[0]
const repData = (await (await page.request.get(
  `${BASE}/api/wcr/projects/${projUrlId}/report`)).json()).data
const isoD = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const fmtD = (d) => `${d.getMonth() + 1}/${d.getDate()}/${d.getFullYear()}`
const endD = new Date(repData.week_ending + 'T00:00:00')
const newEnd = new Date(endD); newEnd.setDate(endD.getDate() - 1)    // Thursday
const newStart = new Date(endD); newStart.setDate(endD.getDate() - 10) // 10-day window

// A delay logged under the ORIGINAL week must follow the re-date
await page.request.post(
  `${BASE}/api/wcr/projects/${projUrlId}/delays?week_ending=${repData.week_ending}`,
  { data: { descr: 'E2E pre-redate delay', dates: '', days: 1, kind: 'other' } },
)

await page.locator('.dates-edit').click()
await page.waitForSelector('.dates-grid')
ok('Edit-dates dialog prefilled with the current window',
  (await page.locator('.dates-grid input').nth(1).inputValue()) === repData.week_ending)
await page.locator('.dates-grid input').first().fill(isoD(newStart))
await page.locator('.dates-grid input').nth(1).fill(isoD(newEnd))
await page.locator('.dialog-panel button:has-text("Save dates")').click()
await page.waitForSelector('.dates-grid', { state: 'detached' })
await page.waitForTimeout(300)
const weeklineTxt = await page.locator('.weekline').textContent()
ok('weekline shows the custom window',
  weeklineTxt.includes(fmtD(newStart)) && weeklineTxt.includes(fmtD(newEnd)))

const redated = (await (await page.request.get(
  `${BASE}/api/wcr/projects/${projUrlId}/report`)).json()).data
ok('re-date kept the SAME report row (no fresh Friday draft)',
  redated.id === repData.id && redated.week_ending === isoD(newEnd))
ok('delay entry followed the report to the new end date',
  redated.delay_log.find((d) => d.desc === 'E2E pre-redate delay')?.week_ending
    === isoD(newEnd))

// ---------------- step 2: review + provenance ----------------
await page.locator('button:has-text("Review what changed")').click()
await page.waitForSelector('.ms-table')
ok('milestone table shows pointer chips',
  (await page.locator('.ms-table .taskref').count()) === 2)

const addInput = page.getByLabel('Add to Current week tasks')
await addInput.fill('Touch up paint at reception')
await addInput.press('Enter')
await page.waitForTimeout(400)
ok('user line carries "added by you" provenance',
  (await page.locator('.line-detail--user').count()) >= 1)

// ---------------- step 4: the gate must block ----------------
await page.locator('#tab-4, button:has-text("Inspection gate")').last().click()
await page.waitForSelector('.gitem', { timeout: 10000 })
const gateTxt = await page.locator('.gate-card').textContent()
ok('gate fails on past-complete milestone without actual',
  gateTxt.includes('no actual'))
const genBtn = page.locator('button:has-text("Resolve")')
ok('generate is blocked while unresolved', await genBtn.isVisible())

// Fix: confirm the actual → gate goes green
await page.locator('button:has-text("Confirm actual")').first().click()
await page.waitForSelector('button:has-text("Generate the report")', { timeout: 10000 })
ok('gate green after confirming the actual', true)
// Custom dates show as a WARNING only — generation stayed reachable above
ok('gate warns about the non-Friday end without blocking',
  (await page.locator('.gate-card').textContent()).includes('not the usual Friday'))

// ---------------- step 5: generate both renderers ----------------
await page.locator('button:has-text("Generate the report")').click()
await page.waitForSelector('button:has-text("Generate — Classic format")')
await page.locator('button:has-text("Generate — Classic format")').click()
await page.waitForSelector('.okbox', { timeout: 60000 })
const okTxt = await page.locator('.ok-file').textContent()
ok('v1 PDF generated + filed line shows filename',
  okTxt.includes(`${projName} - WCR`) && okTxt.includes('.pdf'))
ok('filename carries the custom (Thursday) end date',
  okTxt.includes(`${newEnd.getMonth() + 1}-${newEnd.getDate()}-${newEnd.getFullYear()}`))
const emailTxt = await page.locator('.email').textContent()
ok('email draft puts BOTH client emails in To:',
  emailTxt.includes('user@example.com') && emailTxt.includes('user@example.com'))
ok('distribution-list email joins the To line', emailTxt.includes('user@example.com'))
ok('email draft Ccs the PM by email', emailTxt.includes('user@example.com'))
const mailHref = await page
  .locator('a.pdf-link:has-text("Open email draft")').getAttribute('href')
ok('mailto link carries cc= (names-only Cc bug fixed)',
  mailHref.startsWith('mailto:') && mailHref.includes('cc=esteban%40jag.com'))

// The served PDF is a real PDF
const pdfHref = await page.locator('a.pdf-link').first().getAttribute('href')
const pdfRes = await page.request.get(`${BASE}${pdfHref}`)
const body = await pdfRes.body()
ok('served PDF starts with %PDF-', body.subarray(0, 5).toString() === '%PDF-')

await page.locator('button:has-text("Generate — Redesigned")').click()
await page.waitForSelector('.okbox:has-text("redesigned")', { timeout: 60000 })
ok('v2 PDF generated', true)

// Outlook .eml draft: rfc822 download with the v2 PDF attached + X-Unsent
const emlHref = await page
  .locator('a.pdf-link:has-text("Download Outlook draft")').getAttribute('href')
const emlRes = await page.request.get(`${BASE}${emlHref}`)
const emlBody = (await emlRes.body()).toString()
ok('.eml draft serves as message/rfc822',
  emlRes.status() === 200 && (emlRes.headers()['content-type'] ?? '').includes('message/rfc822'))
ok('.eml draft is an unsent draft with the PDF attached',
  emlBody.includes('X-Unsent: 1') && emlBody.includes('application/pdf')
  && emlBody.includes('user@example.com'))

// ---------------- overflow checks ----------------
const overD = await page.evaluate(
  () => document.documentElement.scrollWidth > document.documentElement.clientWidth)
ok('no horizontal overflow at 1440', !overD)

// Same context (keeps the dev-login cookie); viewport via setViewportSize —
// context.newPage({viewport}) is silently ignored (known Playwright gotcha).
const m = await context.newPage()
await m.setViewportSize({ width: 390, height: 844 })
await m.goto(`${BASE}/reports`, { waitUntil: 'networkidle' })
ok('mobile bottom nav shows Reports tab',
  await m.locator('.bottom-nav a[href="/reports"]').isVisible())
await m.goto(`${BASE}/reports/${page.url().split('/reports/')[1].split('?')[0]}?step=2`,
  { waitUntil: 'networkidle' })
await m.waitForSelector('.ms-table', { timeout: 10000 })
const overM = await m.evaluate(
  () => document.documentElement.scrollWidth > document.documentElement.clientWidth)
ok('no horizontal overflow at 390', !overM)

// ---------------- exec band + org-wide archive on /reports ----------------
await page.goto(`${BASE}/reports`, { waitUntil: 'networkidle' })
const heroVal = (await page.locator('.hero-value').textContent()) ?? ''
ok('exec band hero renders a number', /^\d+$/.test(heroVal.trim()))
ok('exec band caption carries the week ending',
  ((await page.locator('.hero-caption').textContent()) ?? '').includes('week ending'))
// Project search filters the cards (client-side, ?q= URL state)
await page.locator('.proj-search input').fill(stamp)
await page.waitForTimeout(300)
ok('project search filters to the new project',
  (await page.locator('.proj-card:not(.proj-card--done)').count()) === 1
  && page.url().includes(`q=${stamp}`))
await page.locator('.search-clear').click()
await page.waitForTimeout(300)

const archRow = page.locator('.archive-card .row', { hasText: projName }).first()
ok('org archive lists the new project', await archRow.isVisible())
const archHref = await archRow.locator('a.chip:has-text("Classic")').getAttribute('href')
const archPdf = await page.request.get(`${BASE}${archHref}`)
ok('archive Classic chip serves a PDF',
  (await archPdf.body()).subarray(0, 5).toString() === '%PDF-')
const overA = await page.evaluate(
  () => document.documentElement.scrollWidth > document.documentElement.clientWidth)
ok('no horizontal overflow with band + archive', !overA)

// ---------------- edit-everything + per-card delay days ----------------
// Log a delay via the API (cookie shared), then the card must carry the number
const projCard = page.locator('.proj-card', { hasText: projName }).first()
await projCard.click()
await page.waitForURL('**/reports/**')
const projId = page.url().split('/reports/')[1].split('?')[0]
const delayRes = await page.request.post(
  `${BASE}/api/wcr/projects/${projId}/delays`,
  { data: { descr: 'E2E rain day', dates: '9/1', days: 3, kind: 'weather' } },
)
ok('delay logged via API', delayRes.status() === 201)

// Edit project: dialog opens seeded, rename saves + audits (admin also sees access)
await page.locator('button:has-text("Edit project")').click()
await page.waitForSelector('.access-title')
ok('project settings shows the admin access section', true)
const nameField = page.locator('.dialog-panel').getByLabel('Project number')
ok('edit dialog is seeded with current values',
  (await nameField.inputValue()) === projName)
const clientRows = page.locator('.dialog-panel .client-row:not(.client-row--single)')
ok('edit dialog seeds the structured client rows',
  (await clientRows.count()) === 2 &&
  (await clientRows.first().getByLabel('Email').inputValue()) === 'user@example.com')
ok('edit dialog seeds the distribution list',
  (await page.locator('.dialog-panel .client-row--single').first()
    .getByLabel('Email').inputValue()) === 'user@example.com')

// Baseline schedule: the first weekly sync stands in; a dedicated upload
// replaces it (real MPXJ ingest — re-freezes Orig. Sched dates)
ok('settings dialog shows the Baseline schedule section',
  await page.locator('.baseline-title').isVisible())
ok('implicit baseline = the first weekly upload',
  ((await page.locator('.baseline-name').textContent()) ?? '')
    .includes('ve_example_schedule.xml'))
await page.locator('.baseline-row input[type="file"]').setInputFiles(FIXTURE)
await page.waitForSelector('.toast:has-text("Baseline saved")')
ok('dedicated baseline upload saves (re-freeze toast)', true)
await nameField.fill(`${projName} Renamed`)
await page.locator('.dialog-panel button:has-text("Save changes")').click()
await page.waitForSelector('.dialog-panel', { state: 'detached' })
ok('project rename saved from the settings dialog', true)

await page.goto(`${BASE}/reports?q=${stamp}`, { waitUntil: 'networkidle' })
const renamed = page.locator('.proj-card', { hasText: `${projName} Renamed` }).first()
ok('project card shows the edited name', await renamed.isVisible())
ok('project card carries its own delay days',
  // 3 from the rain day + 1 from the pre-redate delay above
  ((await renamed.locator('.proj-meta-item--delay').textContent()) ?? '')
    .includes('4 delay days'))
ok('org-wide delay MetricCard is gone',
  (await page.locator('.bento-side .metric').count()) === 1)

// ---------------- start next report (generated week is locked) ----------------
await renamed.click()
await page.waitForURL('**/reports/**')
await page.waitForSelector('.weekline')
ok('generated report offers Start next report (dates locked)',
  await page.locator('.dates-edit:has-text("Start next report")').isVisible())
await page.locator('.dates-edit').click()
await page.waitForSelector('.dates-grid')
const dayAfter = new Date(newEnd); dayAfter.setDate(newEnd.getDate() + 1)
ok('next report defaults to the day after the generated end',
  (await page.locator('.dates-grid input').first().inputValue()) === isoD(dayAfter))
await page.locator('.dialog-panel button:has-text("Start report")').click()
await page.waitForSelector('.dates-grid', { state: 'detached' })
await page.waitForTimeout(300)
ok('new draft loads at step 1 with editable dates',
  (await page.locator('.step--now:has-text("Sync schedule")').isVisible())
  && (await page.locator('.dates-edit:has-text("Edit dates")').isVisible()))

// ---------------- remove + re-upload the schedule file ----------------
// Two syncs exist here: the dedicated baseline (oldest) + the weekly upload
const removeBtn = page.locator('.stat-v--file .stat-edit')
ok('step 1 offers Remove on the schedule file', await removeBtn.isVisible())
await removeBtn.click()
ok('schedule remove is two-click (flips to confirm)',
  ((await removeBtn.textContent()) ?? '').includes('Confirm'))
await removeBtn.click()
await page.waitForSelector('.toast:has-text("previous sync")')
ok('removing the weekly upload falls back to the previous sync (baseline)',
  await page.locator('.sync-stats').isVisible())
// The baseline is now the only sync — removing it too → needs-setup
await removeBtn.click()
await removeBtn.click()
await page.waitForSelector('.drop-big', { state: 'visible' })
ok('only sync removed → back to needs-setup (big drop zone)',
  ((await page.locator('.drop-big').textContent()) ?? '').includes('Pull schedule'))
ok('sync stats cleared after removal',
  (await page.locator('.sync-stats').count()) === 0)
// Re-upload the corrected file — becomes the baseline again, wizard unlocks
await page.locator('input[type="file"][accept*=".mpp"]').setInputFiles(FIXTURE)
await page.waitForSelector('.sync-stats')
ok('re-upload restores the synced state (baseline snapshot stored)',
  await page.locator('.stat:has-text("Baseline")').isVisible())

// ---------------- complete the project → Completed section → reactivate ----------------
await page.locator('button:has-text("Edit project")').click()
await page.waitForSelector('.complete-title')
const completeBtn = page.locator('.dialog-panel .complete-btn')
ok('settings dialog offers Mark project complete', await completeBtn.isVisible())
await completeBtn.click()
ok('complete is two-click (button flips to confirm)',
  ((await completeBtn.textContent()) ?? '').includes('Confirm'))
await completeBtn.click()
await page.waitForURL(`${BASE}/reports`)
await page.waitForSelector('.done-section')
const doneName = `${projName} Renamed`
const doneCard = page
  .locator('.done-section .proj-card--done', { hasText: doneName })
  .first()
ok('completed project shows in the Completed section', await doneCard.isVisible())
ok('completed card wears the Completed badge',
  await doneCard.locator('.badge:has-text("Completed")').isVisible())
ok('completed project is off the active grid',
  (await page
    .locator('.proj-card:not(.proj-card--done)', { hasText: doneName })
    .count()) === 0)
// Past reports stay downloadable in the org archive
ok('completed project reports remain in the org archive',
  await page.locator('.archive-card .row', { hasText: doneName }).first().isVisible())

await doneCard.locator('button:has-text("Reactivate")').click()
await page.waitForTimeout(600)
ok('reactivated project returns to the active grid',
  await page
    .locator('.proj-card:not(.proj-card--done)', { hasText: doneName })
    .first()
    .isVisible())
ok('reactivated project leaves the Completed section',
  (await page
    .locator('.done-section .proj-card--done', { hasText: doneName })
    .count()) === 0)

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
