import { chromium } from 'playwright'

const BASE = 'http://localhost:4381'
const OUT = process.argv[2]
const widths = [320, 768, 1024, 1440]
const pages = [
  { path: '/login', name: 'login' },
  { path: '/dashboard', name: 'dashboard' },
]

const browser = await chromium.launch()
for (const { path, name } of pages) {
  for (const width of widths) {
    const page = await browser.newPage({ viewport: { width, height: 900 } })
    await page.goto(BASE + path, { waitUntil: 'networkidle' })
    await page.waitForTimeout(300) // fonts settle
    // horizontal-overflow check
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    if (overflow > 0) console.log(`OVERFLOW ${name}@${width}: ${overflow}px`)
    await page.screenshot({ path: `${OUT}/${name}-${width}.png`, fullPage: false })
    await page.close()
  }
}
// drawer state: open the mobile sidebar on dashboard @375
const page = await browser.newPage({ viewport: { width: 375, height: 800 } })
await page.goto(BASE + '/dashboard', { waitUntil: 'networkidle' })
await page.getByLabel('Open navigation').click()
await page.waitForTimeout(400)
await page.screenshot({ path: `${OUT}/dashboard-drawer-375.png` })
await browser.close()
console.log('done')
