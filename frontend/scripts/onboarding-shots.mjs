/** Screenshot shoot for the onboarding guides (docs/onboarding/).
 *
 * Two in-app passes — ADMIN (alex.chen) for admin-guide.html and MEMBER
 * (maria.delgado) for member-guide.html — so each guide shows its own
 * audience's UI, plus shared no-session tenant shots (login, invite landing)
 * and the rendered invite email. Fireflies UI shots are external and are NOT
 * produced here.
 *
 * Prereqs: backend :8000 with dev-login on; vite preview :4381; environment
 * staged via `execution/stage_guide_shoot.py` (JAG dressing, personas, demo
 * meeting, notifications, pending invite, email html). Args:
 *   node scripts/onboarding-shots.mjs <outdir> <invitePath> <emailHtmlPath>
 */
import { chromium } from 'playwright'

const OUT = process.argv[2] ?? '.'
const INVITE_PATH = process.argv[3] ?? '/invite/unknown'
const EMAIL_HTML = process.argv[4] ?? null
const BASE = 'http://localhost:4381'

const ADMIN_EMAIL = 'user@example.com'
const MEMBER_EMAIL = 'user@example.com'
const DEMO_MEETING = '11111111-2222-3333-4444-555555555555'

// The SOP answer is mocked at the network layer: the dev org's Anthropic key
// isn't live, and a doc illustration must not depend on (or spend) API credits.
// Content mirrors a real answer from the actual CHANGE ORDERS SOP corpus.
const SOP_ANSWER = {
  answer:
    'The change order process starts when the **Project Manager identifies a potential change** — from a client request, unforeseen conditions, or a design modification — and logs it on the PCO Log.\n\n1. **Notify subcontractors.** The PM emails all affected subs with the change details and gives them 3–5 business days to confirm any budget or schedule impact.\n2. **Proposed Change Order (PCO).** The PM fills out the PCO form with the full cost breakdown and schedule impact, compiles it into a single PDF, and after Sr. PM review sends it to the client with a response deadline.\n3. **Owner Change Order (OCO).** Once the client approves, Accounting converts the PCO into an OCO and sends it for signature in AdobeSign, then adds the amounts to the contract budget.\n4. **Subcontract Change Orders (SCO).** After the OCO is executed, the PM issues SCOs to the affected subcontractors authorizing them to proceed.\n\nThe PCO Log is updated continuously throughout, so every change order’s status is visible at any time.',
  sources: [
    {
      document_id: '00000000-0000-0000-0000-000000000001',
      source_filename: 'CHANGE ORDERS.pdf',
      title: 'CHANGE ORDERS',
      section: 'Overview',
      quote:
        'The change order procedure ensures that any modifications to the original scope, schedule, or cost of a construction project are properly managed, documented, and approved.',
    },
    {
      document_id: '00000000-0000-0000-0000-000000000001',
      source_filename: 'CHANGE ORDERS.pdf',
      title: 'CHANGE ORDERS',
      section: 'Notify Subcontractors',
      quote:
        'The PM gives the subcontractors 3-5 business days to confirm if their budget or schedule will be impacted by this change.',
    },
    {
      document_id: '00000000-0000-0000-0000-000000000001',
      source_filename: 'CHANGE ORDERS.pdf',
      title: 'CHANGE ORDERS',
      section: 'Owner Change Orders (OCO)',
      quote:
        'Once the client has approved the PCO, the PM notifies Accounting to convert the approved PCO to an OCO.',
    },
  ],
}
const SOP_SSE = `event: done\ndata: ${JSON.stringify(SOP_ANSWER)}\n\n`

// Ask-your-meetings answer, mocked for the same reasons as the SOP one.
// Content mirrors a real answer from the seeded demo transcript.
const ASK_ANSWER = {
  answer:
    'The Friday pour was set up by a **one-week steel delivery slip** — pouring on the original Wednesday would have meant working around open connections. The one remaining open item to unblock the Friday pour is **confirming with the batch plant and booking the city inspector**.',
  sources: [
    {
      meeting_id: DEMO_MEETING,
      meeting_title: 'Riverside Commons — Weekly OAC Meeting',
      meeting_date: 'Tuesday, Aug 4, 2026',
      speaker: 'Maria Delgado',
      quote: "Steel is confirmed one week out. If we hold the Wednesday pour we'd be pouring around open connections.",
    },
    {
      meeting_id: DEMO_MEETING,
      meeting_title: 'Riverside Commons — Weekly OAC Meeting',
      meeting_date: 'Tuesday, Aug 4, 2026',
      speaker: 'James Otieno',
      quote: "Friday works. I'll confirm the batch plant and get the inspector booked — that's the one open item.",
    },
  ],
}
const ASK_SSE = `event: done\ndata: ${JSON.stringify(ASK_ANSWER)}\n\n`

const browser = await chromium.launch()
const ctx = await browser.newContext()
const page = await ctx.newPage()

const settle = async () => {
  // Park the cursor + dismiss any toasts so hover states/toasts never pollute shots
  await page.mouse.move(5, 400)
  const toasts = page.locator('.toast [aria-label="Dismiss"], .toast-close, .toast button')
  for (let i = (await toasts.count()) - 1; i >= 0; i--) await toasts.nth(i).click().catch(() => {})
}
const shot = async (name, opts = {}) => {
  await settle()
  await page.waitForTimeout(600)
  await page.screenshot({ path: `${OUT}/${name}.png`, ...opts })
  console.log('shot', name)
}
const login = async (email) => {
  await page.goto(`${BASE}/api/auth/dev-login?email=${encodeURIComponent(email)}`, {
    waitUntil: 'networkidle',
  })
}
const goto = async (path, opts = {}) => {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' })
  if (opts.scrollTo) {
    await page.locator(opts.scrollTo).first().scrollIntoViewIfNeeded().catch(() => {})
  }
}

/** The screens both audiences use, shot per pass with a name prefix.
 * Meeting shots are viewport, NOT fullPage — the docked chat bar is
 * position:fixed on desktop and fullPage capture would paint it detached. */
async function appPass(prefix) {
  // Desktop
  await page.setViewportSize({ width: 1280, height: 800 })
  await goto('/dashboard')
  await shot(`${prefix}-dashboard`)
  await goto('/settings', { scrollTo: 'input[type="password"], .settings-card' })
  await shot(`${prefix}-settings`)
  await page.setViewportSize({ width: 1280, height: 900 })
  await goto(`/meetings/${DEMO_MEETING}`)
  await page.waitForSelector('[role="tablist"]')
  await shot(`${prefix}-meeting-detail`)
  await page.setViewportSize({ width: 1280, height: 800 })
  await goto('/tasks')
  await shot(`${prefix}-tasks`)
  await goto('/dashboard')
  await page.locator('.notif-wrap .icon-button').click()
  await shot(`${prefix}-notifications`)
  await page.keyboard.press('Escape')
  // SOP page is viewport-locked (100dvh shell) — NEVER fullPage here: full-page
  // capture collapses the dvh layout and paints only background (bug found
  // 2026-08-11: blank guide images). Taller viewport instead.
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.route('**/api/sop/ask/stream', (route) =>
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: SOP_SSE }),
  )
  await goto('/sop')
  await page.locator('textarea').fill('What is the change order process?')
  await page.keyboard.press('Enter')
  await page
    .waitForSelector('blockquote', { timeout: 15000 })
    .catch(() => console.error(`WARN: ${prefix} SOP answer never rendered — shot will lack the reply`))
  await shot(`${prefix}-sop-chat`)
  await page.unroute('**/api/sop/ask/stream')

  // Ask your meetings (cross-meeting chat), mocked like the SOP answer
  await page.route('**/api/meetings/ask/stream', (route) =>
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: ASK_SSE }),
  )
  await goto('/ask')
  await page.locator('textarea').fill('What is blocking the Friday concrete pour?')
  await page.keyboard.press('Enter')
  await page
    .waitForSelector('.msources-label', { timeout: 15000 })
    .catch(() => console.error(`WARN: ${prefix} ask answer never rendered`))
  await shot(`${prefix}-ask-chat`)
  await page.unroute('**/api/meetings/ask/stream')

  // Bulk assign: select two items, open the dialog, stage two people.
  // Staging is client-side only — Escape closes without assigning anything.
  await page.setViewportSize({ width: 1280, height: 900 })
  await goto(`/meetings/${DEMO_MEETING}`)
  await page.waitForSelector('.item-check')
  await page.locator('.item-check').nth(0).check()
  await page.locator('.item-check').nth(1).check()
  await page.getByRole('button', { name: 'Assign selected' }).click()
  await page.waitForTimeout(400)
  const bulkSelect = page.getByRole('dialog').locator('select')
  const options = await bulkSelect.locator('option').evaluateAll((os) =>
    os.map((o) => ({ value: o.value, label: o.textContent })).filter((o) => o.value && o.value !== '__new__'),
  )
  for (const o of options.slice(0, 2)) await bulkSelect.selectOption(o.value)
  await shot(`${prefix}-bulk-assign`)
  await page.keyboard.press('Escape')

  // Mobile variants
  await page.setViewportSize({ width: 390, height: 844 })
  await goto('/dashboard')
  await shot(`${prefix}-dashboard-mobile`)
  await goto('/settings', { scrollTo: 'input[type="password"], .settings-card' })
  await shot(`${prefix}-settings-mobile`)
  await goto(`/meetings/${DEMO_MEETING}`)
  await page.waitForSelector('[role="tablist"]')
  await shot(`${prefix}-meeting-detail-mobile`)
  await goto('/tasks')
  await shot(`${prefix}-tasks-mobile`)
  await goto('/dashboard')
  await page.locator('.notif-wrap .icon-button').click()
  await shot(`${prefix}-notifications-mobile`)
  await page.keyboard.press('Escape')
  // Viewport shot only — see the desktop SOP note above (dvh-locked page)
  await page.route('**/api/sop/ask/stream', (route) =>
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: SOP_SSE }),
  )
  await goto('/sop')
  await page.locator('textarea').fill('What is the change order process?')
  await page.keyboard.press('Enter')
  await page
    .waitForSelector('blockquote', { timeout: 15000 })
    .catch(() => console.error(`WARN: ${prefix} mobile SOP answer never rendered — shot will lack the reply`))
  await shot(`${prefix}-sop-chat-mobile`)
  await page.unroute('**/api/sop/ask/stream')
}

// ---- ADMIN pass (admin-guide.html) ----
await login(ADMIN_EMAIL)
await page.setViewportSize({ width: 1280, height: 800 })
await goto('/admin/team')
// Fill the invite form so the screenshot shows a real example
await page
  .locator('.invite-form input[type="email"], form input[type="email"]')
  .first()
  .fill('user@example.com')
await shot('admin-team')
await goto('/documents')
await shot('admin-documents')
await page.setViewportSize({ width: 390, height: 844 })
await goto('/admin/team')
await shot('admin-team-mobile')
await goto('/documents')
await shot('admin-documents-mobile')
await page.setViewportSize({ width: 1280, height: 800 })
await goto('/admin/team', { scrollTo: '.invite-row, h2:has-text("External contacts")' })
await page.getByText('External contacts').first().scrollIntoViewIfNeeded().catch(() => {})
await shot('admin-contacts')
// Client Reports (WCR) — list + wizard step 1 (dev org has the demo project)
await goto('/reports')
await shot('admin-reports')
await page.locator('.proj-card, [role="link"], article').first().click()
await page.waitForURL('**/reports/**', { timeout: 10000 })
await page.waitForTimeout(900)
await shot('admin-wcr-wizard')
await appPass('admin')

// ---- MEMBER pass (member-guide.html) ----
await login(MEMBER_EMAIL)
await appPass('member')

// ---- Invite email (rendered file; admin guide) ----
if (EMAIL_HTML) {
  const email = await ctx.newPage()
  await email.setViewportSize({ width: 720, height: 900 })
  await email.goto(`file://${EMAIL_HTML}`, { waitUntil: 'load' })
  await email.waitForTimeout(300)
  await email.screenshot({ path: `${OUT}/invite-email.png`, fullPage: true })
  await email.close()
  console.log('shot invite-email')
}

// ---- No-session tenant-host shots (both guides) ----
// The login page white-labels by SUBDOMAIN, so we navigate to the real tenant
// URL and fulfill every request from the local preview server — no DNS or TLS.
const TENANT = 'https://aicg.app.aicgbuilds.com'
const tenantContext = async () => {
  const c = await ctx.browser().newContext({ ignoreHTTPSErrors: true })
  await c.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (!url.hostname.endsWith('aicgbuilds.com')) return route.continue()
    // Plain fetch against the preview server — no Host override (vite's
    // allowedHosts would block it; the page only reads window.location.host,
    // which stays the tenant URL in the browser).
    const local = `${BASE}${url.pathname}${url.search}`
    const res = await c.request.fetch(local, {
      method: route.request().method(),
      data: route.request().postData() ?? undefined,
    })
    await route.fulfill({ status: res.status(), headers: res.headers(), body: await res.body() })
  })
  return c
}

for (const [width, height, suffix] of [
  [1280, 800, ''],
  [390, 844, '-mobile'],
]) {
  const anon = await tenantContext()
  const apage = await anon.newPage()
  await apage.setViewportSize({ width, height })
  for (const [path, name] of [
    [INVITE_PATH, `invite-landing${suffix}`],
    ['/login', `login${suffix}`],
  ]) {
    await apage.goto(`${TENANT}${path}`, { waitUntil: 'networkidle' })
    await apage.waitForTimeout(900)
    const toasts = apage.locator('.toast button, .toast [aria-label="Dismiss"]')
    for (let i = (await toasts.count()) - 1; i >= 0; i--) await toasts.nth(i).click().catch(() => {})
    await apage.waitForTimeout(300)
    await apage.screenshot({ path: `${OUT}/${name}.png` })
    console.log('shot', name)
  }
  await anon.close()
}

await browser.close()
console.log('done')
