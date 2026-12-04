/** Dev-login E2E: guard redirects, session hydration, logout. Needs both servers up. */
import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2] ?? '.'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })

// 1. Unauthenticated /dashboard must land on /login
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
console.log(page.url().includes('/login') ? 'PASS guard redirect' : `FAIL guard: ${page.url()}`)

// 2. Dev-login sets the session cookie and lands on /dashboard
await page.goto(`${BASE}/api/auth/dev-login`, { waitUntil: 'networkidle' })
console.log(page.url().endsWith('/dashboard') ? 'PASS dev-login redirect' : `FAIL dev-login: ${page.url()}`)

// 3. Shell shows the real session — the org name lives in the user menu now
//    (the white-label sidebar shows the logo/monogram only)
await page.waitForTimeout(300)
await page.locator('.user-trigger').click()
await page.waitForTimeout(200)
const orgVisible = await page.getByText('AICG Builds').first().isVisible().catch(() => false)
console.log(orgVisible ? 'PASS session in shell (user menu)' : 'FAIL org name not rendered')
await page.keyboard.press('Escape')
await page.screenshot({ path: `${OUT}/authed-dashboard.png` })

// 4. Authenticated /login bounces back to /dashboard
await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
console.log(page.url().endsWith('/dashboard') ? 'PASS login bounce' : `FAIL login bounce: ${page.url()}`)

// 5. Logout returns to /login and the guard locks /dashboard again.
//    Sign out lives inside the avatar menu, so open it first.
await page.locator('.user-trigger').click()
await page.getByRole('button', { name: 'Sign out' }).click()
await page.waitForURL('**/login', { timeout: 5000 })
await page.goto(`${BASE}/dashboard`, { waitUntil: 'networkidle' })
console.log(page.url().includes('/login') ? 'PASS logout + re-guard' : `FAIL re-guard: ${page.url()}`)

await browser.close()
