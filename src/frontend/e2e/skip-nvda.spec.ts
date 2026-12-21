import { test, expect } from '@playwright/test'
import { nvda } from '@guidepup/guidepup'
import { appendFileSync } from 'node:fs'

test('NVDA reads the first Tab stop and Chromium follows the skip link', async ({ browser }) => {
  await nvda.start({ capture: true })
  try {
    for (const width of [375, 768, 1280]) {
      const page = await browser.newPage({
        baseURL: 'http://localhost:5173',
        viewport: { width, height: 900 },
      })
      try {
        await page.goto('/', { waitUntil: 'networkidle' })
        await page.bringToFront()
        const capture = await nvda.capture(async () => {
          await page.keyboard.press('Tab')
          await page.waitForTimeout(500)
        }, { capture: true })
        const skipLink = page.getByRole('link', { name: 'Chuyển đến nội dung', exact: true })
        await expect(skipLink).toBeFocused()
        const speech = capture.spokenPhrase
        appendFileSync('skip-link-speech.jsonl', JSON.stringify({width, chrome: browser.version(), speech}) + '\n')
        expect(speech).toContain('Chuyển đến nội dung')
        await page.keyboard.press('Enter')
        await expect(page.getByRole('main')).toBeFocused()
        console.log(width, speech)
      } finally {
        await page.close()
      }
    }
  } finally {
    await nvda.stop()
  }
})
