/* Promo v2 scene recorder — 2× device-pixel clips + camera "focus" keyframes.
 *
 * Differences from promo-record.mjs (v1):
 *   - 1440×810 CSS viewport recorded at deviceScaleFactor 2 → 2880×1620 clips,
 *     so the assembly can push the camera into a region and stay sharp.
 *   - Every beat logs a focus keyframe ({ t, box } in CSS px, box=null = full
 *     frame) to clips/v2/<scene>.json. marketing/promo/v2/assemble.py turns
 *     those into eased crop animations (the "camera").
 *   - New beats per v2-storyboard.md: assign-with-chips, Overdue chip, SOP
 *     source card, WCR synced stats → generate, sidebar logo tile.
 *
 * Prereqs (same stack as v1): backend :8000 (dev-login on), vite :4381,
 * env staged: stage_guide_shoot.py --org-name "Meridian Builders"
 *             --logo ../marketing/promo/assets/meridian-logo.png
 * Run from frontend/:  node scripts/promo-record-v2.mjs [scene]
 * Output: ../marketing/promo/v2/clips/<scene>.webm + <scene>.json
 */
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const HERE = dirname(fileURLToPath(import.meta.url))
const OUT = resolve(HERE, '../../marketing/promo/v2/clips')
const ASSETS = resolve(HERE, '../../marketing/promo/v2/assets')
const FIXTURE = resolve(HERE, '../../backend/tests/fixtures/wcr/ve_example_schedule.xml')
mkdirSync(OUT, { recursive: true })
mkdirSync(ASSETS, { recursive: true })

const MEMBER = 'user@example.com'
const ADMIN = 'user@example.com'
const DEMO_MEETING = '11111111-2222-3333-4444-555555555555'
const WCR_NAME = 'Meridian Ridge Medical Office'

// Playwright records video at CSS pixels whatever deviceScaleFactor says, so
// 2× detail comes from a doubled viewport + CSS zoom 2 (real 2× layout).
const ZOOM = 2
const DESKTOP = { width: 1440 * ZOOM, height: 810 * ZOOM }
const MOBILE = { width: 390, height: 844 }   // native — CSS zoom breaks the phone layout (word-per-line wraps)

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// ---------------------------------------------------------------- cursor
const ZOOM_INIT = `
  (() => {
    const zoomIn = () => { if (document.documentElement) document.documentElement.style.zoom = '${ZOOM}' }
    zoomIn(); document.addEventListener('DOMContentLoaded', zoomIn)
  })()
`
const CURSOR_INIT = `
  (() => {
    if (window.__promoCursor) return
    window.__promoCursor = true
    const mk = () => {
      const d = document.createElement('div')
      d.id = '__cursor'
      d.style.cssText = 'position:fixed;z-index:2147483647;width:34px;height:34px;' +
        'border-radius:50%;background:rgba(8,19,51,.85);border:4px solid #fff;' +
        'box-shadow:0 1px 5px rgba(0,0,0,.35);pointer-events:none;' +
        'transform:translate(-50%,-50%);left:-40px;top:-40px;' +
        'transition:width .12s,height .12s'
      document.body.appendChild(d)
      document.addEventListener('mousemove', (e) => {
        d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'
      }, true)
      document.addEventListener('mousedown', () => { d.style.width = '48px'; d.style.height = '48px' }, true)
      document.addEventListener('mouseup', () => { d.style.width = '34px'; d.style.height = '34px' }, true)
    }
    if (document.body) mk(); else document.addEventListener('DOMContentLoaded', mk)
  })()
`

// boundingBox() under CSS zoom: newer Chromium returns zoomed (video-px) values,
// older returns layout px. Measure <html> once and scale boxes into video px.
async function zoomScale(page) {
  if (page.__zoomScale) return page.__zoomScale
  const w = await page.evaluate(() => document.documentElement.getBoundingClientRect().width)
  const vw = page.viewportSize().width
  page.__zoomScale = Math.abs(w - vw) < 4 ? 1 : vw / w
  return page.__zoomScale
}
async function vbox(page, locator) {
  const b = await locator.boundingBox()
  if (!b) return null
  const k = await zoomScale(page)
  return { x: b.x * k, y: b.y * k, width: b.width * k, height: b.height * k }
}

async function glideTo(page, locator, { click = false, settle = 350 } = {}) {
  await locator.scrollIntoViewIfNeeded()
  await sleep(250)
  const box = await vbox(page, locator)
  if (!box) throw new Error('glideTo: element has no box')
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 28 })
  await sleep(settle)
  if (click) { await page.mouse.down(); await sleep(90); await page.mouse.up() }
}

// ---------------------------------------------------------------- SSE fake (as v1)
const SOP_ANSWER = {
  answer:
    'The change order process starts when the **Project Manager identifies a potential change** and logs it on the PCO Log.\n\n1. **Notify subcontractors** — affected subs get 3–5 business days to confirm budget or schedule impact.\n2. **Proposed Change Order (PCO)** — full cost breakdown and schedule impact, reviewed and sent to the client with a response deadline.\n3. **Owner Change Order (OCO)** — on client approval, Accounting converts the PCO and routes it for signature.\n4. **Subcontract Change Orders (SCO)** — once executed, subs are authorized to proceed.\n\nThe PCO Log is updated throughout, so every change order’s status is visible at any time.',
  sources: [
    { document_id: '00000000-0000-0000-0000-000000000001', source_filename: 'CHANGE ORDERS.pdf', title: 'CHANGE ORDERS', section: 'Overview',
      quote: 'The change order procedure ensures that any modifications to the original scope, schedule, or cost of a construction project are properly managed, documented, and approved.' },
    { document_id: '00000000-0000-0000-0000-000000000001', source_filename: 'CHANGE ORDERS.pdf', title: 'CHANGE ORDERS', section: 'Notify Subcontractors',
      quote: 'The PM gives the subcontractors 3-5 business days to confirm if their budget or schedule will be impacted by this change.' },
  ],
}
const SSE_PATCH = `
  (() => {
    const FULL = ${JSON.stringify(SOP_ANSWER)}
    const orig = window.fetch.bind(window)
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
    window.fetch = async (input, init) => {
      const url = typeof input === 'string' ? input : input.url
      if (!url.includes('/api/sop/ask/stream')) return orig(input, init)
      const enc = new TextEncoder()
      const stream = new ReadableStream({
        async start(c) {
          const send = (event, data) =>
            c.enqueue(enc.encode('event: ' + event + '\\ndata: ' + JSON.stringify(data) + '\\n\\n'))
          send('status', { stage: 'searching' }); await sleep(850)
          send('status', { stage: 'reading', titles: ['CHANGE ORDERS'] }); await sleep(900)
          const words = FULL.answer.split(' ')
          for (let i = 0; i < words.length; i += 3) { send('delta', { text: words.slice(i, i + 3).join(' ') + ' ' }); await sleep(30) }
          send('done', FULL); c.close()
        },
      })
      return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
    }
  })()
`

// ---------------------------------------------------------------- plumbing
const browser = await chromium.launch()

async function newScene(name, { viewport = DESKTOP, login = MEMBER, ssePatch = false } = {}) {
  const mobile = viewport === MOBILE
  const ctx = await browser.newContext({ viewport, recordVideo: { dir: OUT, size: viewport }, ...(mobile ? { hasTouch: true, isMobile: true } : {}) })
  if (!mobile) { await ctx.addInitScript(ZOOM_INIT); await ctx.addInitScript(CURSOR_INIT) }
  if (ssePatch) await ctx.addInitScript(SSE_PATCH)
  const page = await ctx.newPage()
  const t0 = Date.now() // video starts with the page
  const focus = []
  if (login) await page.goto(`${BASE}/api/auth/dev-login?email=${login}`, { waitUntil: 'networkidle' })
  return {
    ctx, page,
    // Log a camera keyframe: box = element in VIDEO px (pad in video px) or null = full frame.
    async focus(locator, { pad = 24, label = '' } = {}) {
      let box = null
      if (locator) {
        await locator.scrollIntoViewIfNeeded().catch(() => {})
        const b = await vbox(page, locator)
        pad *= ZOOM
        if (b) box = { x: b.x - pad, y: b.y - pad, w: b.width + 2 * pad, h: b.height + 2 * pad }
      }
      focus.push({ t: (Date.now() - t0) / 1000, box, label })
    },
    async finish() {
      const end = (Date.now() - t0) / 1000
      const video = page.video()
      await ctx.close()
      await video.saveAs(`${OUT}/${name}.webm`)
      writeFileSync(`${OUT}/${name}.json`, JSON.stringify({ scene: name, viewport, dpr: 1, zoom: mobile ? 1 : ZOOM, duration: end, focus }, null, 2))
      console.log(`clip: ${name}.webm  (${end.toFixed(1)}s, ${focus.length} keyframes)`)
    },
  }
}

async function goHome(page, path) {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' })
  await page.mouse.move(800, 600)
  await sleep(600)
}

// ---------------------------------------------------------------- WCR prep (as v1)
async function wcrPrep() {
  const ctx = await browser.newContext()
  const page = await ctx.newPage()
  await page.goto(`${BASE}/api/auth/dev-login?email=${ADMIN}`, { waitUntil: 'networkidle' })
  const req = ctx.request
  const list = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects`)).text()).data
  let proj = list.find((p) => p.name === WCR_NAME)
  if (!proj) {
    const res = JSON.parse(await (await req.post(`${BASE}/api/wcr/projects`, { data: {
      name: WCR_NAME, number: 'MB-26-041', initials: 'Meridian Ridge', clients: ['Dana Whitfield'],
      pm: { title: 'Project Manager', name: 'Alex Chen', phone: '832 555 0114', email: ADMIN },
      super: { title: 'Superintendent', name: 'James Otieno', phone: '832 555 0177', email: 'user@example.com' },
    } })).text())
    proj = { id: res.data.id }
    console.log('wcr prep: project created')
  }
  const pid = proj.id
  const detail = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects/${pid}`)).text()).data
  if (!detail.latest_sync) {
    const sync = await req.post(`${BASE}/api/wcr/projects/${pid}/sync`, {
      multipart: { file: { name: 'meridian_ridge_schedule.xml', mimeType: 'application/xml', buffer: readFileSync(FIXTURE) } },
      timeout: 90000,
    })
    if (!sync.ok()) throw new Error(`wcr prep sync failed: ${await sync.text()}`)
    console.log('wcr prep: schedule synced')
  }
  if ((detail.milestone_tags ?? []).length === 0) {
    const tasks = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects/${pid}/tasks`)).text()).data
    const byId = new Map(tasks.map((t) => [t.id, t]))
    await req.put(`${BASE}/api/wcr/projects/${pid}/milestones`, { data: { tags: [
      { task_id: 28, label: byId.get(28)?.name ?? 'Drywall' },
      { task_id: 54, label: byId.get(54)?.name ?? 'Final Inspections' },
      { task_id: 59, label: 'Turnover' },
    ] } })
    console.log('wcr prep: milestones tagged')
  }
  const report = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects/${pid}/report`)).text()).data
  const gate = JSON.parse(await (await req.get(`${BASE}/api/wcr/reports/${report.id}/gate`)).text()).data
  for (const check of gate.checks) {
    if (check.status === 'fail' && check.fix?.type === 'confirm_actual') {
      await req.post(`${BASE}/api/wcr/projects/${pid}/actuals`, { data: { task_id: check.fix.task_id, date: check.fix.date } })
    } else if (check.status === 'fail' && check.fix?.type === 'log_delay') {
      await req.post(`${BASE}/api/wcr/projects/${pid}/delays`, { data: { descr: `${check.fix.label} slip — revised sequencing`, dates: '', days: check.fix.days ?? 1, kind: 'other' } })
    }
  }
  const gen = await req.post(`${BASE}/api/wcr/reports/${report.id}/generate`, { data: { renderer: 'v1' }, timeout: 120000 })
  if (!gen.ok()) console.log(`wcr prep: v1 warm generate -> ${gen.status()} ${await gen.text()}`)
  else console.log('wcr prep: pipeline warmed (v1 generated)')
  await ctx.close()
  return { pid, reportId: report.id }
}

// ---------------------------------------------------------------- scenes
const scenes = {
  // 3 — meeting: summary push-in → action items → assign James via chips
  async meeting() {
    const s = await newScene('meeting', { login: MEMBER })
    await goHome(s.page, `/meetings/${DEMO_MEETING}`)
    await s.page.waitForSelector('[role="tablist"]')
    await s.focus(null, { label: 'full' })
    await sleep(700)
    await glideTo(s.page, s.page.locator('[role="tab"]', { hasText: 'Summary' }), { click: true })
    await sleep(500)
    await s.focus(s.page.locator('#meeting-panel-summary'), { pad: 16, label: 'summary' })
    await sleep(2600)
    await glideTo(s.page, s.page.locator('[role="tab"]', { hasText: 'Action items' }), { click: true })
    await sleep(500)
    const list = s.page.locator('ul.items').first()
    await s.focus(list, { pad: 12, label: 'items' })
    await sleep(1400)
    // the unassigned "stair nosing" item: pick James, commit
    const item = s.page.locator('.item', { hasText: 'stair nosing' }).first()
    await item.scrollIntoViewIfNeeded()
    await s.focus(item, { pad: 20, label: 'assign' })
    await sleep(500)
    // The AI suggestion usually pre-stages James as a chip; only pick him
    // from the dropdown when he isn't staged yet.
    const staged = await item.locator('.assignee-chip', { hasText: 'James' }).count()
    if (staged === 0) {
      const sel = item.locator('select').first()
      await glideTo(s.page, sel, { click: false })
      const label = await sel.locator('option', { hasText: 'James' }).first().textContent()
      await sel.selectOption({ label: label.trim() })
      await sleep(900)
    } else {
      await glideTo(s.page, item.locator('.assignee-chip').first())
      await sleep(700)
    }
    await glideTo(s.page, item.locator('button', { hasText: /Assign|Update/ }).first(), { click: true })
    await s.page.waitForSelector('.toast', { timeout: 8000 }).catch(() => {})
    await sleep(900)
    await s.focus(item, { pad: 20, label: 'assigned' })
    await sleep(1500)
    await s.finish()
  },

  // 4 — tasks: To me → Overdue chip → overdue row → bell
  async tasks() {
    const s = await newScene('tasks', { login: MEMBER })
    await goHome(s.page, '/tasks')
    await s.page.waitForSelector('.item', { timeout: 8000 })
    await s.focus(null, { label: 'full' })
    await sleep(1200)
    const overdueChip = s.page.locator('.filter-chip', { hasText: 'Overdue' }).first()
    await glideTo(s.page, overdueChip, { click: true })
    await sleep(500)
    await s.focus(s.page.locator('.items-card').first(), { pad: 16, label: 'overdue-list' })
    await sleep(1800)
    const row = s.page.locator('.item--overdue').first()
    if (await row.isVisible().catch(() => false)) {
      await s.focus(row, { pad: 20, label: 'overdue-row' })
      await sleep(1600)
    }
    await s.focus(null, { label: 'full' })
    await sleep(400)
    await glideTo(s.page, s.page.locator('.notif-wrap .icon-button'), { click: true })
    await s.page.waitForSelector('.notif-panel')
    await sleep(300)
    await s.focus(s.page.locator('.notif-panel'), { pad: 24, label: 'notifications' })
    await sleep(2200)
    await s.page.keyboard.press('Escape')
    await sleep(500)
    await s.finish()
  },

  // 5 — SOP: ask → streamed answer → cited source
  async sop() {
    const s = await newScene('sop', { login: MEMBER, ssePatch: true })
    await goHome(s.page, '/sop')
    await s.focus(null, { label: 'full' })
    await sleep(700)
    const box = s.page.locator('textarea')
    await glideTo(s.page, box, { click: true })
    await s.focus(box, { pad: 40, label: 'ask' })
    await box.pressSequentially('What is our change order approval process?', { delay: 40 })
    await sleep(400)
    await s.page.keyboard.press('Enter')
    await sleep(300)
    await s.focus(null, { label: 'full' })
    await s.page.waitForSelector('.sources', { timeout: 20000 })
    await sleep(900)
    const src = s.page.locator('.source').first()
    await src.scrollIntoViewIfNeeded()
    await sleep(300)
    await s.focus(s.page.locator('.sources').first(), { pad: 24, label: 'sources' })
    await glideTo(s.page, src.locator('.source-link', { hasText: 'View' }).first())
    await sleep(2200)
    await s.finish()
  },

  // 6 — WCR: project → synced schedule stats → generate the redesigned PDF
  async wcr() {
    const { reportId } = await wcrPrep()
    const s = await newScene('wcr', { login: ADMIN })
    await goHome(s.page, '/reports')
    await s.focus(null, { label: 'full' })
    await sleep(1200)
    await glideTo(s.page, s.page.locator('.proj-card', { hasText: WCR_NAME }).first(), { click: true })
    await s.page.waitForSelector('.stepper', { timeout: 15000 })
    await glideTo(s.page, s.page.locator('.step', { hasText: 'Sync schedule' }), { click: true })
    await s.page.waitForSelector('.sync-stats', { timeout: 15000 })
    await sleep(300)
    await s.focus(s.page.locator('.sync-stats').first(), { pad: 28, label: 'sync-stats' })
    await sleep(2200)
    await s.focus(null, { label: 'full' })
    await glideTo(s.page, s.page.locator('.step', { hasText: 'Generate' }), { click: true })
    await s.page.waitForSelector('button:has-text("Redesigned")', { timeout: 10000 })
    await sleep(600)
    const genBtn = s.page.locator('button', { hasText: 'Redesigned' }).first()
    await s.focus(genBtn, { pad: 120, label: 'generate' })
    await glideTo(s.page, genBtn, { click: true })
    await s.page.waitForSelector('.okbox', { timeout: 120000 })
    await sleep(300)
    await s.focus(s.page.locator('.okbox').first(), { pad: 32, label: 'generated' })
    await sleep(2000)
    await s.finish()
    // v2 PDF for the rise shot
    const ctx = await browser.newContext()
    const p = await ctx.newPage()
    await p.goto(`${BASE}/api/auth/dev-login?email=${ADMIN}`, { waitUntil: 'networkidle' })
    const pdf = await ctx.request.get(`${BASE}/api/wcr/reports/${reportId}/pdf/v2`)
    writeFileSync(resolve(ASSETS, 'wcr-v2.pdf'), await pdf.body())
    await ctx.close()
    console.log('saved v2/assets/wcr-v2.pdf')
  },

  // 8a — white-label: dashboard with the Meridian tile; push into the sidebar header
  async whitelabel() {
    const s = await newScene('whitelabel', { login: MEMBER })
    await goHome(s.page, '/dashboard')
    await s.focus(null, { label: 'full' })
    await sleep(1200)
    await s.focus(s.page.locator('.sidebar-header').first(), { pad: 40, label: 'logo' })
    await sleep(2400)
    await s.focus(null, { label: 'full' })
    await sleep(1200)
    await s.finish()
  },

  // 5b — SOP on a phone (portrait; composited beside AI jobsite footage in assembly)
  async sopmobile() {
    const s = await newScene('sopmobile', { viewport: MOBILE, login: MEMBER, ssePatch: true })
    await goHome(s.page, '/sop')
    await sleep(600)
    const box = s.page.locator('textarea')
    await glideTo(s.page, box, { click: true })
    await box.pressSequentially('What is our change order approval process?', { delay: 38 })
    await sleep(300)
    await s.page.keyboard.press('Enter')
    await s.page.waitForSelector('.sources', { timeout: 20000 })
    await sleep(600)
    await s.page.locator('.sources').first().scrollIntoViewIfNeeded().catch(() => {})
    await sleep(1800)
    await s.finish()
  },

  // 8b — mobile (portrait, phone-framed in assembly; no camera moves)
  async mobile() {
    const s = await newScene('mobile', { viewport: MOBILE, login: MEMBER })
    await s.page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
    await sleep(1800)
    await s.page.mouse.wheel(0, 220)
    await sleep(900)
    const tasksTab = s.page.locator('a[href="/tasks"]:visible').first()
    if (await tasksTab.isVisible({ timeout: 3000 }).catch(() => false)) await tasksTab.click()
    else await s.page.goto(`${BASE}/tasks`, { waitUntil: 'networkidle' })
    await s.page.waitForSelector('.item', { timeout: 8000 }).catch(() => {})
    await sleep(2400)
    await s.finish()
  },
}

const pick = process.argv[2]
// Non-mutating scenes first (meeting assigns an item; tasks touches nothing
// now, but keep the v1 order for safety; wcr generates a report).
const ORDER = ['whitelabel', 'mobile', 'sopmobile', 'sop', 'tasks', 'meeting', 'wcr']
const names = pick ? [pick] : ORDER
for (const name of names) {
  if (!scenes[name]) { console.error(`unknown scene: ${name}`); process.exit(1) }
  console.log(`— recording ${name}`)
  await scenes[name]()
}
await browser.close()
console.log('done')
