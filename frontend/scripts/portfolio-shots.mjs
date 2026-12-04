/** Portfolio screenshots — dev stack, demo data, real AI answers.
 *  Run from frontend/: node <this file> <outdir>
 */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const MEETING = '11111111-2222-3333-4444-555555555555'
const OUT = process.argv[2]
const AI_TIMEOUT = 90_000

const browser = await chromium.launch()
const ctx = await browser.newContext({ deviceScaleFactor: 2 })
const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 940 })

// ---- 1. SOP Assistant with cited sources (cover) ----
await page.goto(`${BASE}/sop`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)
await page.getByPlaceholder('Ask a question about your SOPs…')
  .fill('What is our process for submitting a change order?')
await page.getByRole('button', { name: /ask|send/i }).click()
await page.locator('.sources-label').waitFor({ timeout: AI_TIMEOUT })
await page.waitForTimeout(800)
// scroll so the answer + sources are both in frame
await page.locator('.source').first().scrollIntoViewIfNeeded()
await page.waitForTimeout(300)
await page.screenshot({ path: `${OUT}/01-sop-assistant-cited-answer.png` })
console.log('1 sop ok')

// ---- 2. Meeting chat (cross-meeting) ----
await page.goto(`${BASE}/ask`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)
await page.getByPlaceholder('Ask across your meetings…')
  .fill('What is blocking the Friday concrete pour?')
await page.getByRole('button', { name: /ask|send/i }).click()
await page.locator('.msources-label').waitFor({ timeout: AI_TIMEOUT })
await page.waitForTimeout(800)
await page.screenshot({ path: `${OUT}/02-meeting-chat-answer.png` })
console.log('2 ask ok')

// ---- 3. Meeting detail, action items with suggestions ----
await page.goto(`${BASE}/meetings/${MEETING}`, { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.locator('.item').first().scrollIntoViewIfNeeded()
await page.waitForTimeout(300)
await page.screenshot({ path: `${OUT}/03-action-items-suggested-assignees.png` })
console.log('3 items ok')

// ---- 4. White-label branding admin ----
await page.goto(`${BASE}/admin/branding`, { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.screenshot({ path: `${OUT}/04-branding-white-label.png` })
console.log('4 branding ok')

// ---- 5. Mobile: meeting summary ----
await page.setViewportSize({ width: 390, height: 844 })
await page.goto(`${BASE}/meetings/${MEETING}?tab=summary`, { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.screenshot({ path: `${OUT}/05-mobile-meeting-summary.png` })
console.log('5 mobile summary ok')

// ---- 6. Mobile: SOP chat (reuses the earlier conversation? fresh page = empty;
//         re-ask so the mobile shot also shows a real answer) ----
await page.goto(`${BASE}/sop`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)
await page.getByPlaceholder('Ask a question about your SOPs…')
  .fill('What is our process for submitting a change order?')
await page.getByRole('button', { name: /ask|send/i }).click()
await page.locator('.sources-label').waitFor({ timeout: AI_TIMEOUT })
await page.waitForTimeout(800)
await page.screenshot({ path: `${OUT}/06-mobile-sop-chat.png` })
console.log('6 mobile sop ok')

await browser.close()
console.log('all shots done')
