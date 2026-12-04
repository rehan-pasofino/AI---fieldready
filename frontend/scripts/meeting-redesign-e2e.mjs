/**
 * Meeting detail redesign checks (2026-08-05): tabbed sections + docked chat.
 *
 * Needs the dev stack (uvicorn :8000 + vite :5173) and a dev meeting with an
 * analyzed summary. Streaming is mocked at the network layer — rendering the
 * incremental answer is covered separately by live checks.
 *
 * Run: node scripts/meeting-redesign-e2e.mjs
 */
import { chromium } from 'playwright'

const BASE = 'http://localhost:5173'
let failures = 0
const check = (name, ok) => {
  console.log(`${ok ? 'PASS' : 'FAIL'} — ${name}`)
  if (!ok) failures++
}

const SSE = [
  'event: status\ndata: {"stage":"reading","meetings":["Dev Meeting"]}\n\n',
  'event: delta\ndata: {"text":"The pour "}\n\n',
  'event: delta\ndata: {"text":"moves to Friday."}\n\n',
  'event: done\ndata: {"answer":"The pour moves to Friday.","sources":[]}\n\n',
].join('')

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
await page.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })

// Find an analyzed meeting via the dashboard list
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
await page.locator('.meeting-row, [class*="meeting"] a, a[href^="/meetings/"]').first().click()
await page.waitForSelector('[role="tablist"]', { timeout: 10000 })

// ---- Tabs ----
const activeTab = await page.locator('[role="tab"][aria-selected="true"]').innerText()
check('default tab is Action items', activeTab.includes('Action items'))
check('no ?tab in URL by default', !page.url().includes('tab='))
check('items panel visible', await page.locator('#meeting-panel-items').isVisible())
check('summary panel hidden', !(await page.locator('#meeting-panel-summary').isVisible()))

await page.locator('[role="tab"]', { hasText: 'Summary' }).click()
await page.waitForTimeout(200)
check('?tab=summary in URL', page.url().includes('tab=summary'))
check('summary panel visible after click', await page.locator('#meeting-panel-summary').isVisible())
check('items panel hidden after click', !(await page.locator('#meeting-panel-items').isVisible()))

const meetingUrl = page.url().split('?')[0]
await page.goto(`${meetingUrl}?tab=bogus`, { waitUntil: 'networkidle' })
await page.waitForSelector('[role="tablist"]')
check('bogus ?tab falls back to items', await page.locator('#meeting-panel-items').isVisible())

// ---- Docked chat: single ask-string, geometry ----
// The ONLY ask-affordance string is the composer placeholder (an attribute);
// no visible text repeats it (the old card heading + welcome line are gone).
const askStrings = await page.evaluate(() => ({
  visible: document.body.innerText.match(/Ask (about|anything about) this meeting/g)?.length ?? 0,
  placeholders: document.querySelectorAll('[placeholder*="Ask about this meeting"]').length,
}))
check('no visible "Ask about this meeting" text', askStrings.visible === 0)
check('composer placeholder carries the single ask string', askStrings.placeholders === 1)

const desktopGeom = await page.evaluate(() => {
  const dock = document.querySelector('.dock')?.getBoundingClientRect()
  const innerEl = document.querySelector('.dock-inner')
  const inner = innerEl?.getBoundingClientRect()
  const card = document.querySelector('.app-content-inner')?.getBoundingClientRect()
  if (!dock || !inner || !card) return null
  // Compare CONTENT edges: dock-inner carries its own padding-inline.
  const innerContentLeft = inner.left + parseFloat(getComputedStyle(innerEl).paddingLeft)
  return { dockBottom: dock.bottom, vh: innerHeight, alignDiff: Math.abs(innerContentLeft - card.left) }
})
check('desktop dock pinned to bottom', !!desktopGeom && Math.abs(desktopGeom.dockBottom - desktopGeom.vh) < 2)
check('desktop dock aligns with content column', !!desktopGeom && desktopGeom.alignDiff <= 1)

// ---- Ask → auto-expand → minimize → restore (mocked stream) ----
await page.route('**/api/meetings/ask/stream', (r) =>
  r.fulfill({ status: 200, contentType: 'text/event-stream', body: SSE }),
)
await page.locator('.dock textarea').fill('When is the pour?')
await page.keyboard.press('Enter')
await page.waitForSelector('.dock--expanded', { timeout: 5000 })
check('panel auto-expands on ask', true)
await page.waitForSelector('.dock .mbubble--assistant .prose', { timeout: 5000 })
const answer = await page.locator('.dock .mbubble--assistant .prose').innerText()
check('answer renders in expanded panel', answer.includes('pour moves to Friday'))

await page.locator('.dock [aria-label="Minimize chat"]').click()
await page.waitForTimeout(200)
check('minimize hides the thread', !(await page.locator('.dock .mchat-thread').isVisible()))
check('composer still visible when minimized', await page.locator('.dock textarea').isVisible())

await page.locator('.dock [aria-label="Show conversation"]').click()
await page.waitForTimeout(200)
const bubbles = await page.locator('.dock .mbubble').count()
check('re-expand restores thread (both bubbles)', bubbles >= 2)

// ---- Mobile geometry ----
await page.setViewportSize({ width: 390, height: 844 })
await page.waitForTimeout(300)
// Dock + nav are one in-flow sticky stack: the dock renders INSIDE the stack
// directly above the nav (flow order), so contiguity replaces offset math.
const mob = await page.evaluate(() => {
  const dockEl = document.querySelector('.dock')
  const dock = dockEl?.getBoundingClientRect()
  const card = document.querySelector('.dock-inner')?.getBoundingClientRect()
  const nav = document.querySelector('.app-bottomnav')?.getBoundingClientRect()
  const topbar = document.querySelector('.topbar')?.getBoundingClientRect()
  const stack = document.querySelector('.app-bottom-stack')
  return dock && card && nav && topbar && stack
    ? {
        dockInStack: stack.contains(dockEl),
        dockAboveNav: dock.bottom <= nav.top + 1,
        contiguous: nav.top - dock.bottom < 2,
        navVisible: nav.bottom <= innerHeight + 1,
        cardClearsTopbar: card.top >= topbar.bottom - 1,
        overflow: document.documentElement.scrollWidth > innerWidth,
      }
    : null
})
check('mobile dock renders inside the bottom stack', !!mob && mob.dockInStack)
check('mobile dock sits flush above bottom nav (one unit)', !!mob && mob.dockAboveNav && mob.contiguous)
check('bottom nav fully visible', !!mob && mob.navVisible)
check('expanded card never reaches the topbar', !!mob && mob.cardClearsTopbar)
check('no horizontal overflow at 390px', !!mob && !mob.overflow)

// Credit clear of the bar (minimize first so the panel doesn't cover the page)
await page.locator('.dock [aria-label="Minimize chat"]').click()
await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
await page.waitForTimeout(300)
const creditClear = await page.evaluate(() => {
  const credit = document.querySelector('.app-credit')?.getBoundingClientRect()
  const dock = document.querySelector('.dock')?.getBoundingClientRect()
  return credit && dock ? credit.bottom <= dock.top + 1 : null
})
check('PoweredBy credit scrolls clear of the dock', creditClear === true)

if (process.env.SCRATCH) {
  await page.screenshot({ path: `${process.env.SCRATCH}/redesign-mobile-items.png` })
  await page.locator('.dock [aria-label="Show conversation"]').click()
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${process.env.SCRATCH}/redesign-mobile-expanded.png` })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${process.env.SCRATCH}/redesign-desktop-expanded.png` })
}

await browser.close()
console.log(failures === 0 ? 'ALL PASS' : `${failures} FAILURES`)
process.exit(failures === 0 ? 0 : 1)
