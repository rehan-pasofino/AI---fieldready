/* Promo video scene recorder — one Playwright video clip per scene.
 *
 * Prereqs (same stack as onboarding-shots.mjs):
 *   - backend :8000 (dev-login on), vite :4381
 *   - env staged: stage_guide_shoot.py --org-name "Meridian Builders"
 *                 --logo marketing/promo/assets/meridian-logo.png
 * Run: node scripts/promo-record.mjs [sceneName]   (default: all scenes)
 * Output: ../marketing/promo/clips/<scene>.webm  (+ wcr-v2.pdf / page PNG)
 *
 * Playwright videos render no OS cursor, so every context injects a fake
 * cursor dot that follows real mousemove events (click = pulse). Pacing is
 * deliberate — clips are trimmed in assembly, never stretched.
 */
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const HERE = dirname(fileURLToPath(import.meta.url))
const OUT = resolve(HERE, '../../marketing/promo/clips')
const FIXTURE = resolve(HERE, '../../backend/tests/fixtures/wcr/ve_example_schedule.xml')
mkdirSync(OUT, { recursive: true })

const MEMBER = 'user@example.com'
const ADMIN = 'user@example.com'
const DEMO_MEETING = '11111111-2222-3333-4444-555555555555'
const WCR_NAME = 'Meridian Ridge Medical Office'

const DESKTOP = { width: 1600, height: 900 }
const MOBILE = { width: 390, height: 844 }

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// ---------------------------------------------------------------- cursor
const CURSOR_INIT = `
  (() => {
    if (window.__promoCursor) return
    window.__promoCursor = true
    const mk = () => {
      const d = document.createElement('div')
      d.id = '__cursor'
      d.style.cssText = 'position:fixed;z-index:2147483647;width:22px;height:22px;' +
        'border-radius:50%;background:rgba(8,19,51,.85);border:2.5px solid #fff;' +
        'box-shadow:0 1px 6px rgba(0,0,0,.4);pointer-events:none;' +
        'transform:translate(-50%,-50%);left:-40px;top:-40px;' +
        'transition:width .12s,height .12s'
      document.body.appendChild(d)
      document.addEventListener('mousemove', (e) => {
        d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'
      }, true)
      document.addEventListener('mousedown', () => {
        d.style.width = '32px'; d.style.height = '32px'
      }, true)
      document.addEventListener('mouseup', () => {
        d.style.width = '22px'; d.style.height = '22px'
      }, true)
    }
    if (document.body) mk()
    else document.addEventListener('DOMContentLoaded', mk)
  })()
`

// Eased mouse glide to an element's center, then optional click
async function glideTo(page, locator, { click = false, settle = 350 } = {}) {
  await locator.scrollIntoViewIfNeeded()
  await sleep(250)
  const box = await locator.boundingBox()
  if (!box) throw new Error('glideTo: element has no box')
  const tx = box.x + box.width / 2
  const ty = box.y + box.height / 2
  const steps = 28
  await page.mouse.move(tx, ty, { steps })
  await sleep(settle)
  if (click) {
    await page.mouse.down()
    await sleep(90)
    await page.mouse.up()
  }
}

// ---------------------------------------------------------------- SSE fake
// In-page fetch patch: paced streaming for the SOP answer (status → deltas →
// done), deterministic and key-free. Content mirrors a real corpus answer.
const SOP_ANSWER = {
  answer:
    'The change order process starts when the **Project Manager identifies a potential change** and logs it on the PCO Log.\n\n1. **Notify subcontractors** — affected subs get 3–5 business days to confirm budget or schedule impact.\n2. **Proposed Change Order (PCO)** — full cost breakdown and schedule impact, reviewed and sent to the client with a response deadline.\n3. **Owner Change Order (OCO)** — on client approval, Accounting converts the PCO and routes it for signature.\n4. **Subcontract Change Orders (SCO)** — once executed, subs are authorized to proceed.\n\nThe PCO Log is updated throughout, so every change order’s status is visible at any time.',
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
          send('status', { stage: 'searching' })
          await sleep(850)
          send('status', { stage: 'reading', titles: ['CHANGE ORDERS'] })
          await sleep(900)
          const words = FULL.answer.split(' ')
          for (let i = 0; i < words.length; i += 3) {
            send('delta', { text: words.slice(i, i + 3).join(' ') + ' ' })
            await sleep(34)
          }
          send('done', FULL)
          c.close()
        },
      })
      return new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    }
  })()
`

// ---------------------------------------------------------------- plumbing
const browser = await chromium.launch()

async function newScene(name, { viewport = DESKTOP, login = MEMBER, ssePatch = false } = {}) {
  const ctx = await browser.newContext({
    viewport,
    recordVideo: { dir: OUT, size: viewport },
  })
  await ctx.addInitScript(CURSOR_INIT)
  if (ssePatch) await ctx.addInitScript(SSE_PATCH)
  const page = await ctx.newPage()
  if (login) await page.goto(`${BASE}/api/auth/dev-login?email=${login}`, { waitUntil: 'networkidle' })
  return {
    ctx,
    page,
    async finish() {
      const video = page.video()
      await ctx.close()
      await video.saveAs(`${OUT}/${name}.webm`)
      console.log(`clip: ${name}.webm`)
    },
  }
}

async function goHome(page, path) {
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' })
  await page.mouse.move(400, 300)
  await sleep(600)
}

// ---------------------------------------------------------------- WCR prep
// Not recorded: make sure the demo project exists, is synced with the 65-task
// fixture, gate-clean, and v1 pre-generated (warms MPXJ + WeasyPrint so the
// on-camera v2 generate is quick). Runs as the admin persona.
async function wcrPrep() {
  const ctx = await browser.newContext()
  const page = await ctx.newPage()
  await page.goto(`${BASE}/api/auth/dev-login?email=${ADMIN}`, { waitUntil: 'networkidle' })
  const req = ctx.request

  const list = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects`)).text()).data
  let proj = list.find((p) => p.name === WCR_NAME)
  if (!proj) {
    const res = JSON.parse(await (await req.post(`${BASE}/api/wcr/projects`, {
      data: {
        name: WCR_NAME, number: 'MB-26-041', initials: 'Meridian Ridge',
        clients: ['Dana Whitfield'],
        pm: { title: 'Project Manager', name: 'Alex Chen', phone: '832 555 0114', email: ADMIN },
        super: { title: 'Superintendent', name: 'James Otieno', phone: '832 555 0177', email: 'user@example.com' },
      },
    })).text())
    proj = { id: res.data.id }
    console.log('wcr prep: project created')
  }
  const pid = proj.id

  const detail = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects/${pid}`)).text()).data
  if (!detail.latest_sync) {
    const { readFileSync } = await import('node:fs')
    const sync = await req.post(`${BASE}/api/wcr/projects/${pid}/sync`, {
      multipart: {
        file: {
          name: 'meridian_ridge_schedule.xml', mimeType: 'application/xml',
          buffer: readFileSync(FIXTURE),
        },
      },
      timeout: 90000,
    })
    if (!sync.ok()) throw new Error(`wcr prep sync failed: ${await sync.text()}`)
    console.log('wcr prep: schedule synced')
  }

  if ((detail.milestone_tags ?? []).length === 0) {
    const tasks = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects/${pid}/tasks`)).text()).data
    const byId = new Map(tasks.map((t) => [t.id, t]))
    const tags = [
      { task_id: 28, label: byId.get(28)?.name ?? 'Drywall' },
      { task_id: 54, label: byId.get(54)?.name ?? 'Final Inspections' },
      { task_id: 59, label: 'Turnover' },
    ]
    await req.put(`${BASE}/api/wcr/projects/${pid}/milestones`, { data: { tags } })
    console.log('wcr prep: milestones tagged')
  }

  // Clear the gate: confirm actuals for past-complete milestones it flags
  const report = JSON.parse(await (await req.get(`${BASE}/api/wcr/projects/${pid}/report`)).text()).data
  const gate = JSON.parse(await (await req.get(`${BASE}/api/wcr/reports/${report.id}/gate`)).text()).data
  for (const check of gate.checks) {
    if (check.status === 'fail' && check.fix?.type === 'confirm_actual') {
      await req.post(`${BASE}/api/wcr/projects/${pid}/actuals`, {
        data: { task_id: check.fix.task_id, date: check.fix.date },
      })
    } else if (check.status === 'fail' && check.fix?.type === 'log_delay') {
      await req.post(`${BASE}/api/wcr/projects/${pid}/delays`, {
        data: { descr: `${check.fix.label} slip — revised sequencing`, dates: '', days: check.fix.days ?? 1, kind: 'other' },
      })
    }
  }
  // Warm the render pipeline with a quiet v1 generate (camera clicks v2)
  const gen = await req.post(`${BASE}/api/wcr/reports/${report.id}/generate`, {
    data: { renderer: 'v1' }, timeout: 120000,
  })
  if (!gen.ok()) console.log(`wcr prep: v1 warm generate -> ${gen.status()} ${await gen.text()}`)
  else console.log('wcr prep: pipeline warmed (v1 generated)')
  await ctx.close()
  return { pid, reportId: report.id }
}

// ---------------------------------------------------------------- scenes
const scenes = {
  // 1 — the hook: a finished meeting with AI summary + items; assign w/ suggestion
  async meeting() {
    const s = await newScene('meeting', { login: MEMBER })
    await goHome(s.page, `/meetings/${DEMO_MEETING}`)
    await s.page.waitForSelector('[role="tablist"]')
    await sleep(900)
    // glance at the Summary tab, then back to the items
    await glideTo(s.page, s.page.locator('[role="tab"]', { hasText: 'Summary' }), { click: true })
    await sleep(1800)
    await glideTo(s.page, s.page.locator('[role="tab"]', { hasText: 'Action items' }), { click: true })
    await sleep(1100)
    // the AI-suggested pending item: staged assignee chip pre-filled, not yet committed
    const suggested = s.page
      .locator('.item', { has: s.page.locator('.assignee-chip') })
      .filter({ has: s.page.locator('button', { hasText: 'Assign' }) })
      .first()
    await suggested.scrollIntoViewIfNeeded()
    await sleep(700)
    const assignBtn = suggested.locator('button', { hasText: 'Assign' }).first()
    await glideTo(s.page, assignBtn, { click: true })
    await s.page.waitForSelector('.toast', { timeout: 8000 }).catch(() => {})
    await sleep(1600)
    await s.finish()
  },

  // 2 — dashboard + notifications + tasks
  async tasks() {
    const s = await newScene('tasks', { login: MEMBER })
    await goHome(s.page, '/dashboard')
    await sleep(1200)
    await glideTo(s.page, s.page.locator('.notif-wrap .icon-button'), { click: true })
    await s.page.waitForSelector('.notif-panel')
    await sleep(1900)
    await s.page.keyboard.press('Escape')
    await sleep(400)
    await glideTo(s.page, s.page.locator('a[href="/tasks"]').first(), { click: true })
    await s.page.waitForSelector('.item', { timeout: 8000 })
    await sleep(1300)
    const done = s.page.locator('.item button', { hasText: 'Mark done' }).first()
    if (await done.isVisible().catch(() => false)) {
      await glideTo(s.page, done, { click: true })
      await sleep(1500)
    }
    await s.finish()
  },

  // 3 — SOP assistant with a paced streaming answer
  async sop() {
    const s = await newScene('sop', { login: MEMBER, ssePatch: true })
    await goHome(s.page, '/sop')
    await sleep(800)
    const box = s.page.locator('textarea')
    await glideTo(s.page, box, { click: true })
    await box.pressSequentially('What is our change order process?', { delay: 42 })
    await sleep(450)
    await s.page.keyboard.press('Enter')
    await s.page.waitForSelector('blockquote', { timeout: 20000 })
    await sleep(1200)
    const src = s.page.locator('blockquote').first()
    await src.scrollIntoViewIfNeeded()
    await sleep(1800)
    await s.finish()
  },

  // 4 — weekly client report: project → wizard → generate the redesigned PDF
  async wcr() {
    const { reportId } = await wcrPrep()
    const s = await newScene('wcr', { login: ADMIN })
    await goHome(s.page, '/reports')
    await sleep(1400)
    await glideTo(s.page, s.page.locator('.proj-card', { hasText: WCR_NAME }).first(), { click: true })
    // a generated week lands on step 5 — show the synced schedule first
    await s.page.waitForSelector('.stepper', { timeout: 15000 })
    await glideTo(s.page, s.page.locator('.step', { hasText: 'Sync schedule' }), { click: true })
    await s.page.waitForSelector('.sync-stats', { timeout: 15000 })
    await sleep(1900)
    // walk the stepper to Generate
    await glideTo(s.page, s.page.locator('.step', { hasText: 'Generate' }), { click: true })
    await s.page.waitForSelector('button:has-text("Redesigned")', { timeout: 10000 })
    await sleep(900)
    await glideTo(s.page, s.page.locator('button', { hasText: 'Redesigned' }).first(), { click: true })
    await s.page.waitForSelector('.okbox', { timeout: 120000 })
    await sleep(1800)
    await s.finish()
    // save the v2 PDF for the assembly zoom shot
    const ctx = await browser.newContext()
    const p = await ctx.newPage()
    await p.goto(`${BASE}/api/auth/dev-login?email=${ADMIN}`, { waitUntil: 'networkidle' })
    const pdf = await ctx.request.get(`${BASE}/api/wcr/reports/${reportId}/pdf/v2`)
    const { writeFileSync } = await import('node:fs')
    writeFileSync(resolve(OUT, '../assets/wcr-v2.pdf'), await pdf.body())
    await ctx.close()
    console.log('saved wcr-v2.pdf for the zoom shot')
  },

  // 5 — white-label beat: the client-branded shell (logo top-left, credit
  // bottom). Tenant-host login shots need the production-preview server
  // (VITE_APP_ORIGIN baked at build) — skipped here; the shell carries it.
  async whitelabel() {
    const s = await newScene('whitelabel', { login: MEMBER })
    await goHome(s.page, '/dashboard')
    await sleep(1400)
    await glideTo(s.page, s.page.locator('.user-trigger'))
    await s.page.locator('.user-trigger').click()
    await s.page.waitForSelector('#user-menu')
    await sleep(2200)
    await s.page.keyboard.press('Escape')
    await sleep(900)
    await s.finish()
  },

  // 6 — mobile beat (portrait clip, composited in assembly)
  async mobile() {
    const s = await newScene('mobile', { viewport: MOBILE, login: MEMBER })
    await goHome(s.page, '/dashboard')
    await sleep(1600)
    await s.page.mouse.wheel(0, 300)
    await sleep(1000)
    await goHome(s.page, '/tasks')
    await sleep(2000)
    await s.finish()
  },
}

const pick = process.argv[2]
// Non-mutating scenes first: meeting assigns an item and tasks completes one,
// which changes the counts every later scene would show on camera.
const ORDER = ['whitelabel', 'mobile', 'sop', 'meeting', 'tasks', 'wcr']
const names = pick ? [pick] : ORDER
for (const name of names) {
  if (!scenes[name]) { console.error(`unknown scene: ${name}`); process.exit(1) }
  console.log(`— recording ${name}`)
  await scenes[name]()
}
await browser.close()
console.log('done')
