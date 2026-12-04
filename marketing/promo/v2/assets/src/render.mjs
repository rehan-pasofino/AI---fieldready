// Screenshot every [data-asset] in assets.html → ../<name>.png (alpha kept).
import { chromium } from 'playwright'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
const HERE = dirname(fileURLToPath(import.meta.url))
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 3900, height: 2300 }, deviceScaleFactor: 1 })
await page.goto('file://' + resolve(HERE, 'assets.html'))
await page.evaluate(() => document.fonts.ready)
await page.waitForTimeout(300)
for (const el of await page.locator('[data-asset]').all()) {
  const name = await el.getAttribute('data-asset')
  await el.screenshot({ path: resolve(HERE, '..', `${name}.png`), omitBackground: true })
  console.log('rendered', name)
}
await browser.close()
