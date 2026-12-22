import { test, expect, type Page, type Locator } from '@playwright/test'
import { nvda } from '@guidepup/guidepup'
import { appendFileSync, readFileSync } from 'node:fs'
import { actor, court, day, slot } from './review-fixtures'

test('NVDA and Chrome on isolated CourtMate', async ({ browser }) => {
  const owner = (await actor(browser, 'owner', true)).page
  const player = (await actor(browser, 'player')).page
  const member = (await actor(browser, 'member')).page
  const cases = []
  for (const width of [375, 768, 1280]) {
    const v = await court(owner, 'Tennis' + width)
    for (const hour of [10, 11, 12])
      await slot(owner, v.id, hour, day, { blocked: hour === 12 })
    cases.push({ width, id: v.id })
  }
  await nvda.start({ capture: true })
  try {
    for (const { width, id } of cases) {
      let p = player
      const button = (name: string | RegExp) =>
        p.getByRole('button', { name, exact: typeof name === 'string' })
      const key = (s: string) =>
        nvda.capture(
          async () => {
            await p.keyboard.press(s)
            await p.waitForTimeout(600)
          },
          { capture: true },
        )
      const visit = async (actor: Page, url: string) => {
        p = actor
        await p.setViewportSize({ width, height: 900 })
        await p.bringToFront()
        await p.goto(url, { waitUntil: 'networkidle' })
      }
      async function log(task: string) {
        await p.waitForTimeout(1300)
        const speech = [...(await nvda.spokenPhraseLog())]
        await nvda.perform(nvda.keyboardCommands.reportCurrentFocus, {
          capture: true,
        })
        const prompted = await nvda.lastSpokenPhrase()
        const focus = await p.evaluate(() => {
          const e = document.activeElement as HTMLInputElement
          return {
            tag: e.tagName,
            label:
              e.getAttribute('aria-label') ||
              e.labels?.[0]?.innerText ||
              e.innerText?.slice(0, 75),
            dialog: document.querySelector('dialog[open] h2')?.textContent,
            viewport: innerWidth,
          }
        })
        const record = JSON.stringify({
          time: new Date().toISOString(),
          commit: process.env.GITHUB_SHA,
          chrome: browser.version(),
          width,
          role: p === owner ? 'Owner' : p === member ? 'Member' : 'Player',
          task,
          focus,
          speech,
          prompted,
        })
        appendFileSync('speech.jsonl', record + '\n')
        console.log(width, task, speech.length)
        await nvda.clearSpokenPhraseLog()
      }
      async function tabTo(l: Locator) {
        await nvda.capture(
          async () => {
            await reach(l)
            await p.waitForTimeout(650)
          },
          { capture: true },
        )
      }
      async function reach(l: Locator) {
        await expect(l).toBeVisible()
        for (let i = 0; i < 85; i++) {
          if (await l.evaluate((e) => e === document.activeElement)) return
          await p.keyboard.press('Tab')
        }
        throw new Error('Tab failed ' + l.toString())
      }
      async function press(l: Locator, task: string) {
        await tabTo(l)
        await p.waitForTimeout(350)
        await key('Enter')
        await log(task)
      }
      await visit(player, '/')
      await p.waitForTimeout(1000)
      await nvda.clearSpokenPhraseLog()
      await key('Tab')
      await log('First Tab')
      if (await button('Menu').isVisible()) {
        await press(button('Menu'), 'Mobile menu')
        await key('Escape')
        await expect(button('Menu')).toBeFocused()
        await log('Menu focus restored')
      }
      const search = p.getByLabel('Tên sân', { exact: true })
      await tabTo(search)
      await p.keyboard.type('Tennis' + width)
      await key('Enter')
      await expect(
        p
          .locator('article')
          .filter({ hasText: 'Tennis' + width })
          .first(),
      ).toBeVisible()
      await log('Search')
      await visit(player, '/?q=notfoundxyz')
      await expect(p.getByText('Không có sân phù hợp').first()).toBeVisible()
      await press(button('Xóa tất cả').first(), 'Clear empty search')
      await visit(player, '/?start=malformed')
      await tabTo(p.getByLabel('Bắt đầu · tùy chọn', { exact: true }))
      await log('Invalid date')
      const cal = '/courts/' + id + '/slots?date=' + day
      await visit(player, cal)
      await expect(button(/12:00–13:00/)).toBeDisabled()
      await press(button(/10:00–11:00/), 'Choose first slot')
      await press(button(/11:00–12:00/), 'Choose adjacent slot')
      const review = button('Xem lại đặt sân')
      await press(review, 'Review')
      await expect(p.getByRole('dialog')).toContainText('240.000')
      await key('Escape')
      await expect(review).toBeFocused()
      await log('Review focus restored')
      await press(review, 'Reopen review')
      await press(button('Xác nhận đặt sân'), 'Confirm booking')
      await expect(
        p.getByRole('heading', { name: 'Đặt sân thành công' }),
      ).toBeVisible()
      const receipt = p.url()
      await p.reload()
      await expect(p.locator('.badge-confirmed')).toContainText('Đã xác nhận')
      await expect(p.locator('.total')).toContainText('240.000')
      await press(button('Tạo phòng Open Play'), 'Open room form')
      await tabTo(p.getByLabel('Sức chứa phòng', { exact: true }))
      await key('Control+a')
      await key('2')
      await press(button('Tạo phòng'), 'Create room')
      await expect(
        p.getByText('1 / 2 thành viên', { exact: true }),
      ).toBeVisible()
      const url = p.url()
      await visit(member, '/rooms')
      await tabTo(p.getByRole('button', { name: 'Tìm phòng', exact: true }))
      await log('Open Play listing')
      await visit(member, url)
      await press(button('Tham gia phòng'), 'Join dialog')
      await press(button('Xác nhận tham gia'), 'Join')
      await expect(
        p.getByText('2 / 2 thành viên', { exact: true }),
      ).toBeVisible()
      await press(button('Rời phòng'), 'Leave dialog')
      await press(button('Giữ nguyên / Quay lại'), 'Keep')
      await press(button('Rời phòng'), 'Reopen leave dialog')
      await press(button('Xác nhận rời phòng'), 'Leave')
      await expect(
        p.getByText('1 / 2 thành viên', { exact: true }),
      ).toBeVisible()
      await visit(player, url)
      await press(button('Đóng phòng'), 'Close dialog')
      await press(button('Xác nhận đóng phòng'), 'Close')
      await expect(button('Đóng phòng')).toBeDisabled()
      await visit(player, receipt)
      await expect(p.locator('.badge-confirmed')).toContainText('Đã xác nhận')
      await press(button('Hủy toàn bộ booking'), 'Cancel dialog')
      await press(button('Xác nhận hủy booking'), 'Cancel')
      await expect(p.locator('.badge-cancelled')).toContainText('Đã hủy')
      await visit(player, cal)
      await expect(button(/10:00–11:00/)).toBeEnabled()
      await expect(button(/11:00–12:00/)).toBeEnabled()
      await tabTo(button(/10:00–11:00/))
      await log('Released slots')
      await visit(owner, '/owner/schedule?court=' + id + '&date=' + day)
      await press(button('Tạo nhanh nhiều slot'), 'Batch editor')
      const price = p.locator('.batch-editor input[name=price]')
      await tabTo(price)
      await key('Control+a')
      await p.keyboard.type('95000')
      await key('Escape')
      await log('Escape edited batch')
      if (!(await p.getByRole('dialog').isVisible()))
        await press(button('Hủy nháp, không công bố'), 'Request draft discard')
      await press(button('Giữ nguyên / Quay lại'), 'Keep draft')
      await expect(price).toHaveValue('95000')
      await visit(owner, '/owner/schedule?court=' + id + '&date=' + day)
      const blocked = p
        .locator('.calendar-row.slot')
        .filter({ hasText: '12:00–13:00' })
        .first()
      await expect(blocked).toBeVisible()
      await press(
        blocked.getByRole('button', { name: 'Sửa', exact: true }),
        'Blocked slot editor',
      )
      await key('Escape')
      await log('Blocked slot focus return')
      const records = readFileSync('speech.jsonl', 'utf8')
        .trim()
        .split('\n')
        .map((x) => JSON.parse(x))
        .filter((x) => x.width === width)
      expect(
        records.some((x) => x.speech.some((s: string) => s.trim().length > 0)),
      ).toBeTruthy()
    }
  } finally {
    await nvda.stop()
  }
})
