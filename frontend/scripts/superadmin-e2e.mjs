/** Superadmin org-creation + invite landing E2E. Needs both servers up. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })

// Sign in as the seeded dev superadmin
await page.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })

// Superadmin panel loads (guard allows superadmin role)
await page.goto(`${BASE}/superadmin`, { waitUntil: 'networkidle' })
console.log(page.url().endsWith('/superadmin') ? 'PASS superadmin route' : `FAIL route: ${page.url()}`)

// Create an org — unique slug per run via timestamp-free counter in the name.
// Per-feature keys (2026-07-21) mean two sk-ant inputs — target by label.
const slug = 'acme' + Math.floor(performance.now())
await page.getByPlaceholder('Acme Construction').fill('Acme Construction')
await page.getByPlaceholder('acme', { exact: true }).fill(slug)
await page.getByPlaceholder('user@example.com').fill('user@example.com')
await page.getByRole('textbox', { name: 'SOP Assistant Anthropic key' }).fill('sk-ant-test-key')
await page.getByRole('button', { name: 'Create organization' }).click()

// Invite link appears
await page.waitForSelector('.invite-link', { timeout: 5000 })
const inviteUrl = await page.locator('.invite-link').textContent()
console.log(inviteUrl?.startsWith('/invite/') ? 'PASS invite link shown' : `FAIL invite link: ${inviteUrl}`)

// Org shows in the list (search first — the new org may be beyond page 1) with
// the SOP success badge in the collapsed summary strip (key was provided).
await page.locator('.org-search input').fill(slug)
await page.waitForTimeout(600) // debounced server-side search
const orgRow = page.locator('.org-row', { hasText: slug }).first()
const listed = await orgRow.isVisible().catch(() => false)
console.log(listed ? 'PASS org in list' : 'FAIL org not listed')
const aiEnabled = await orgRow.locator('.badge--success').first().isVisible().catch(() => false)
console.log(aiEnabled ? 'PASS AI-enabled pill' : 'FAIL AI pill')
// Expanded panel exposes the per-feature key controls
await orgRow.locator('.org-head').click()
const panelShows = await orgRow.getByText('Meeting Intelligence').isVisible().catch(() => false)
console.log(panelShows ? 'PASS row expands to controls' : 'FAIL row did not expand')
await page.screenshot({ path: `${OUT}/superadmin.png` })

// Invite landing page renders for the generated token
await page.goto(`${BASE}${inviteUrl}`, { waitUntil: 'networkidle' })
await page.waitForTimeout(300)
const joinVisible = await page.getByText('Join Acme Construction').isVisible().catch(() => false)
console.log(joinVisible ? 'PASS invite landing' : 'FAIL invite landing')
const roleVisible = await page.getByText('admin', { exact: false }).first().isVisible().catch(() => false)
console.log(roleVisible ? 'PASS role shown' : 'FAIL role')
await page.screenshot({ path: `${OUT}/invite-landing.png` })

await browser.close()
