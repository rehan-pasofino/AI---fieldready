/** Org-admin E2E: team (invite → revoke) + branding (save → persist), with shots. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const ctx = await browser.newContext()

const boot = await ctx.newPage()
await boot.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
await boot.close()

const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 1000 })

// --- Team: invite a member, confirm it lands in pending, then revoke ---
await page.goto(`${BASE}/admin/team`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
const membersVisible = await page.locator('.member-row').first().isVisible().catch(() => false)
console.log(membersVisible ? 'PASS members list rendered' : 'FAIL no members')

const email = `e2e-${Date.now()}@example.com`
await page.locator('.invite-form input[type="email"]').fill(email)
await page.getByRole('button', { name: 'Send invite' }).click()
await page.waitForTimeout(600)
// Scope to the pending list — the success toast also carries the email, and a
// multi-match getByText is a strict-mode violation (reads as invisible).
const inviteRow = page.locator('.invite-row', { hasText: email })
const inviteLanded = await inviteRow.isVisible().catch(() => false)
console.log(inviteLanded ? 'PASS invite appears in pending' : 'FAIL invite not shown')
await page.screenshot({ path: `${OUT}/admin-team-desktop.png`, fullPage: true })

await page.getByRole('button', { name: 'Revoke invite' }).last().click()
await page.waitForTimeout(600)
const inviteGone = !(await inviteRow.isVisible().catch(() => false))
console.log(inviteGone ? 'PASS invite revoked' : 'FAIL invite still present')

// --- Branding: save, reload, confirm persisted ---
await page.goto(`${BASE}/admin/branding`, { waitUntil: 'networkidle' })
await page.waitForTimeout(400)
const marker = `AICG E2E ${Date.now()}`
const nameInput = page.locator('.branding-form input').first()
await nameInput.fill(marker)
await page.locator('.branding-form input[type="url"]').first().fill('https://example.com/logo.png')
await page.getByRole('button', { name: 'Save branding' }).click()
await page.waitForTimeout(600)
// Confirmation is a toast now (inline badges were replaced app-wide 2026-07-08)
const savedToast = await page.getByText('Branding saved').isVisible().catch(() => false)
console.log(savedToast ? 'PASS branding saved' : 'FAIL no saved confirmation')
await page.screenshot({ path: `${OUT}/admin-branding-desktop.png`, fullPage: true })

await page.reload({ waitUntil: 'networkidle' })
await page.waitForTimeout(800)
const readback = await page.locator('.branding-form input').first().inputValue()
const persisted = readback === marker
console.log(
  persisted
    ? 'PASS branding persisted after reload'
    : `FAIL branding not persisted (read: "${readback}", expected: "${marker}")`,
)


// --- External contacts card (org contact book) ---
await page.setViewportSize({ width: 1440, height: 1000 })
await page.goto(`${BASE}/admin/team`, { waitUntil: 'networkidle' })
await page.waitForTimeout(600)
const contactName = `E2E Contact ${Date.now() % 100000}`
await page.getByRole('button', { name: 'Add contact' }).click()
await page.waitForTimeout(400)
await page.getByLabel('Name').fill(contactName)
await page.getByLabel('Email').fill(`e2e-${Date.now() % 100000}@x.com`)
await page.getByRole('button', { name: 'Add contact', exact: true }).last().click()
await page.waitForTimeout(700)
const contactRow = page.locator('.invite-row', { hasText: contactName })
console.log((await contactRow.count()) === 1 ? 'PASS contact created + listed' : 'FAIL contact row missing')

// edit: change the email later (future assignments use the new address)
await contactRow.getByRole('button', { name: 'Edit' }).click()
await page.waitForTimeout(400)
const newEmail = `e2e-new-${Date.now() % 100000}@x.com`
await page.getByLabel('Email').fill(newEmail.toUpperCase())
await page.getByRole('button', { name: 'Save changes' }).click()
await page.waitForTimeout(700)
const reachText = await page.locator('.invite-row', { hasText: contactName }).locator('.contact-reach').textContent()
console.log(reachText?.includes(newEmail) ? 'PASS email changed + normalized lowercase' : `FAIL email not shown (${reachText})`)

// delete cleans up
await page.locator('.invite-row', { hasText: contactName }).getByLabel('Delete contact').click()
await page.waitForTimeout(700)
console.log((await page.locator('.invite-row', { hasText: contactName }).count()) === 0 ? 'PASS contact deleted' : 'FAIL contact still listed')

// --- Mobile shots + overflow check ---
await page.setViewportSize({ width: 390, height: 844 })
for (const [path, name] of [['/admin/team', 'team'], ['/admin/branding', 'branding']]) {
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.waitForTimeout(400)
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  if (overflow > 0) console.log(`OVERFLOW admin-${name}@mobile: ${overflow}px`)
  await page.screenshot({ path: `${OUT}/admin-${name}-mobile.png` })
}

console.log('done')
await browser.close()
