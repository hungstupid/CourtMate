import { expect, test } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import type { Locator, Page } from '@playwright/test'
import { actor, api, court, day, slot } from './review-fixtures'

test('TC-019 GPS denial keeps the map, manual directions and booking access', async ({ browser }) => {
  test.skip(Boolean(process.env.E2E_BASE_URL), 'Uses guarded local fixtures.')
  const owner = await actor(browser, 'release-detail-owner', true)
  const player = await actor(browser, 'release-detail-player')
  try {
    const venue = await court(owner.page, 'PA3 address')
    await slot(owner.page, venue.id, 8)
    await slot(owner.page, venue.id, 9, day, { blocked: true })
    const cdp = await player.context.newCDPSession(player.page)
    const { targetInfo } = await cdp.send('Target.getTargetInfo')
    await cdp.send('Browser.setPermission', {
      permission: { name: 'geolocation' },
      setting: 'denied',
      origin: 'http://localhost:5173',
      browserContextId: targetInfo.browserContextId,
    })
    await player.page.goto('/?q=' + encodeURIComponent(venue.name))
    await player.page.getByRole('link', { name: 'Xem sân →', exact: true }).click()
    await expect(player.page.getByText(venue.address, { exact: false }).first()).toBeVisible()
    const map = player.page.getByRole('button', { name: 'Vị trí & chỉ đường' })
    await expect(player.page.locator('iframe')).toHaveCount(0)
    await map.click()
    const dialog = player.page.getByRole('dialog', { name: 'Vị trí & chỉ đường' })
    await expect(dialog.getByText(venue.address, { exact: true })).toBeVisible()
    await expect(dialog.getByTitle(`Bản đồ ${venue.name}`)).toBeVisible()
    const location = dialog.getByRole('link', { name: 'Xem vị trí trên Google Maps' })
    const mapUrl = new URL((await location.getAttribute('href'))!)
    expect(mapUrl.searchParams.get('query')).toBe(`${venue.name}, ${venue.address}`)
    await expect(dialog.getByRole('button', { name: 'Mở chỉ đường' })).toBeDisabled()
    await dialog.getByRole('button', { name: 'Dùng vị trí hiện tại' }).click()
    await expect(dialog.getByText(/Quyền vị trí bị từ chối/)).toBeVisible()
    const origin = '227 Nguyễn Văn Cừ, Quận 5'
    await dialog.getByLabel('Điểm xuất phát').fill(origin)
    const link = dialog.getByRole('link', { name: 'Mở chỉ đường' })
    const url = new URL((await link.getAttribute('href'))!)
    expect(url.origin).toBe('https://www.google.com')
    expect(url.pathname).toBe('/maps/dir/')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      api: '1', origin, destination: venue.address,
    })
    await player.page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(map).toBeFocused()
    await player.page.getByRole('link', { name: 'Xem giờ trống', exact: true }).click()
    await player.page.getByLabel('Ngày xem lịch', { exact: true }).fill(day)
    await expect(player.page.getByRole('button', { name: /08:00–09:00/ })).toBeEnabled()
    const blocked = player.page.getByRole('button', { name: /09:00–10:00/ })
    await expect(blocked).toBeDisabled()
    await expect(blocked).toContainText('Chủ sân đã chặn giờ này')
  } finally {
    await owner.context.close()
    await player.context.close()
  }
})

test('TC-019 uses a granted location only after an explicit action and clears it on close', async ({ browser }) => {
  test.skip(Boolean(process.env.E2E_BASE_URL), 'Uses guarded local fixtures.')
  const owner = await actor(browser, 'map-opt-in', true)
  const visitor = await browser.newContext({
    baseURL: 'http://localhost:5173',
    permissions: ['geolocation'],
    geolocation: { latitude: 10.7626, longitude: 106.6602 },
    viewport: { width: 375, height: 760 },
  })
  try {
    const venue = await court(owner.page, 'Map opt in')
    const page = await visitor.newPage()
    await page.goto(`/courts/${venue.id}`)
    const open = page.getByRole('button', { name: 'Vị trí & chỉ đường' })
    await open.click()
    const origin = page.getByLabel('Điểm xuất phát')
    await expect(origin).toHaveValue('')
    await page.getByRole('button', { name: 'Dùng vị trí hiện tại' }).click()
    await expect(origin).toHaveValue('10.7626,106.6602')
    const href = await page.getByRole('link', { name: 'Mở chỉ đường' }).getAttribute('href')
    expect(new URL(href!).searchParams.get('origin')).toBe('10.7626,106.6602')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.getByRole('button', { name: 'Đóng hộp thoại' }).click()
    await open.click()
    await expect(origin).toHaveValue('')
  } finally {
    await visitor.close()
    await owner.context.close()
  }
})

test('TC-020 provider failure and GPS timeout preserve address, manual origin and slots', async ({ browser, page }) => {
  test.skip(Boolean(process.env.E2E_BASE_URL), 'Uses guarded local fixtures.')
  const owner = await actor(browser, 'map-fallback', true)
  try {
    const venue = await court(owner.page, 'Map fallback')
    await slot(owner.page, venue.id, 8)
    await page.route('https://maps.google.com/**', (route) => route.abort())
    await page.addInitScript(() => {
      navigator.geolocation.getCurrentPosition = (_success, onError) => {
        onError?.({ code: 3, message: 'test timeout', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 })
      }
    })
    await page.goto(`/courts/${venue.id}`)
    const failed = page.waitForEvent('requestfailed', (request) => request.url().startsWith('https://maps.google.com/'))
    await page.getByRole('button', { name: 'Vị trí & chỉ đường' }).click()
    await failed
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByText(venue.address, { exact: true })).toBeVisible()
    await expect(dialog.getByRole('link', { name: 'Xem vị trí trên Google Maps' })).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Thử tải lại bản đồ' })).toBeVisible()
    await dialog.getByRole('button', { name: 'Dùng vị trí hiện tại' }).click()
    await expect(dialog.getByText(/Không lấy được vị trí kịp thời/)).toBeVisible()
    await dialog.getByLabel('Điểm xuất phát').fill('Thủ Đức')
    await expect(dialog.getByRole('link', { name: 'Mở chỉ đường' })).toBeVisible()
    await dialog.getByRole('button', { name: 'Đóng hộp thoại' }).click()
    await page.getByRole('link', { name: 'Xem giờ trống' }).click()
    await page.getByLabel('Ngày xem lịch').fill(day)
    await expect(page.getByRole('button', { name: /08:00–09:00/ })).toBeEnabled()
  } finally {
    await owner.context.close()
  }
})

async function checkDialogFocus(page: Page, dialog: Locator) {
  for (const key of ['Tab', 'Tab', 'Shift+Tab', 'Tab']) {
    await page.keyboard.press(key)
    expect(await dialog.evaluate((node) => node.contains(document.activeElement))).toBe(true)
    expect(await dialog.evaluate(() => getComputedStyle(document.activeElement!).outlineStyle)).toBe('solid')
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze()
  expect(axe.violations).toEqual([])
}

test('TC-064 map and maintenance dialogs restore keyboard focus at each baseline width @a11y', async ({ browser, page }) => {
  const owner = await actor(browser, 'keyboard-owner', true)
  try {
    const venue = await court(owner.page, 'Keyboard access')
    await slot(owner.page, venue.id, 10)
    // This case isolates keyboard behavior; the provider cases cover network outcomes.
    await page.route('https://maps.google.com/**', (route) => route.abort())
    for (const width of [375, 768, 1280]) {
      await page.setViewportSize({ width, height: 760 })
      await page.goto(`/courts/${venue.id}`)
      const openMap = page.getByRole('button', { name: 'Vị trí & chỉ đường' })
      await openMap.focus()
      await page.keyboard.press('Space')
      const map = page.getByRole('dialog', { name: 'Vị trí & chỉ đường' })
      await expect(map.getByRole('button', { name: 'Đóng hộp thoại' })).toBeFocused()
      await checkDialogFocus(page, map)
      await page.keyboard.press('Escape')
      await expect(map).toHaveCount(0)
      await expect(openMap).toBeFocused()

      const admin = owner.page
      await admin.setViewportSize({ width, height: 760 })
      await admin.goto(`/owner/schedule?court=${venue.id}&date=${day}`)
      const add = admin.getByRole('button', { name: 'Thêm bảo trì' })
      await add.focus()
      await admin.keyboard.press('Enter')
      const form = admin.getByRole('dialog', { name: 'Thêm bảo trì' })
      await expect(form.getByRole('button', { name: 'Đóng hộp thoại' })).toBeFocused()
      await checkDialogFocus(admin, form)
      const review = form.getByRole('button', { name: 'Xem trước ảnh hưởng' })
      for (let i = 0; i < 18 && !(await review.evaluate((node) => node === document.activeElement)); i++)
        await admin.keyboard.press('Tab')
      await expect(review).toBeFocused()
      await admin.keyboard.press('Enter')
      const preview = admin.getByRole('dialog', { name: 'Xem trước ảnh hưởng bảo trì' })
      await expect(preview.getByRole('heading', { name: 'Slot giao với khoảng bảo trì' })).toBeFocused()
      await expect(preview.getByRole('listitem')).toContainText('10:00–11:00')
      await admin.keyboard.press('Escape')
      const discard = admin.getByRole('button', { name: 'Bỏ thay đổi và tiếp tục', exact: true })
      await discard.focus()
      await admin.keyboard.press('Enter')
      await expect(preview).toHaveCount(0)
      await expect(add).toBeFocused()
    }
    expect(await api(owner.page, `/api/owner/courts/${venue.id}/maintenance`)).toEqual([])
  } finally {
    await owner.context.close()
  }
})
