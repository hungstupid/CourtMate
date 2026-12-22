const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const site = 'https://courtmate-court-mate.vercel.app'
const api = 'https://courtmate-api-cs7b.onrender.com'

async function run() {
  const version = await fetch(site + '/version.json')
  console.log('Vercel', version.status, (await version.json()).commit)
  for (const path of ['/ready', '/health']) {
    const start = Date.now()
    const result = await fetch(api + path, { headers: { Origin: site }, signal: AbortSignal.timeout(100000) })
    console.log(path, result.status, Date.now() - start, 'ms', result.headers.get('x-courtmate-commit'), result.headers.get('cf-mitigated'))
    assert.equal(result.status, 200)
    assert.equal(result.headers.get('access-control-allow-origin'), site)
    if (path === '/ready') assert.equal((await result.json()).database, 'ok')
  }
  const browser = await chromium.launch()
  try {
    for (const width of [375, 768, 1280]) {
      const page = await browser.newPage({ baseURL: site, viewport: {width, height: 850} })
      const errors = []
      page.on('pageerror', () => errors.push('pageerror'))
      page.on('console', m => { if (m.type() === 'error') errors.push('console') })
      page.on('requestfailed', r => {
        if (r.failure().errorText !== 'net::ERR_ABORTED') errors.push('network')
      })
      page.on('response', r => {
        if (r.status() >= 400) errors.push(r.status())
      })
      const inspect = async (path, label, selector) => {
        const options = { waitUntil: 'networkidle', timeout: 85000 }
        const result = path ? await page.goto(path, options) : await page.reload(options)
        assert.equal(result.status(), 200)
        await page.locator(selector).first().waitFor({timeout: 12000})
        assert.equal(await page.locator('[role=alert]').count(), 0)
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width)
        console.log(width, label, result.status(), 'matches', await page.locator(selector).count(), 'errors', errors)
      }
      await inspect('/', 'home', '.court-card')
      const href = await page.locator('.court-card a').first().getAttribute('href')
      assert.match(href, /^\/courts\/[a-zA-Z0-9-]+$/)
      await inspect('/?q=' + encodeURIComponent('Chảo Lửa'), 'search', '.court-card')
      assert.match(await page.locator('.court-card h3').first().innerText(), /Chảo Lửa/)
      await inspect(href, 'detail', 'a[href$="/slots"]')
      await inspect(null, 'reload', 'a[href$="/slots"]')
      await inspect(href + '/slots', 'schedule', 'input[type=date]')
      await inspect('/rooms', 'rooms', '.record-list article, .empty')
      await inspect('/deals', 'deals', '.record-list article, .empty')
      await inspect('/login', 'login', 'input[type=password]')
      await page.close()
      assert.deepEqual(errors, [])
    }
  } finally {
    await browser.close()
  }
}
run().catch(error => {
  console.error(error.name, error.code, 'at', error.stack.split('\n').filter(s => s.includes('smoke.cjs')).slice(-2))
  process.exitCode = 1
})
