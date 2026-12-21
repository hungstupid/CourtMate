import { expect, test } from '@playwright/test'
import type { Room, Slot } from '../src/lib/types'
import { actor, api, book, court, day, nextDay, password, slot } from './review-fixtures'

test('TC-065 first Tab reaches the skip link and navigation moves focus to main', async ({ page }) => {
  const main = page.getByRole('main')
  const skipLink = page.getByRole('link', { name: 'Chuyển đến nội dung', exact: true })
  for (const width of [375, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/')
    await expect(skipLink).toBeAttached()
    await page.keyboard.press('Tab')
    await expect(skipLink).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(main).toBeFocused()
    const menu = page.getByRole('button', { name: 'Menu', exact: true })
    if (await menu.isVisible()) {
      await menu.focus()
      await page.keyboard.press('Enter')
      await page.keyboard.press('Escape')
      await expect(menu).toBeFocused()
      await page.keyboard.press('Enter')
    }
    await page.getByRole('link', { name: 'Open Play', exact: true }).filter({ visible: true }).click()
    await expect(page).toHaveURL(/\/rooms$/)
    await expect(main).toBeFocused()
  }
})

test('TC-005 Owner reauthenticates on the protected page after sign-out', async ({ browser }) => {
  const owner = await actor(browser, 'reauth-owner', true)
  try {
    const { page, email } = owner
    const venue = await court(page, 'Saved on reauthentication')
    const path = `/owner/schedule?court=${venue.id}&date=${day}`
    await page.goto('/profile')
    await page.getByRole('button', { name: 'Đăng xuất', exact: true }).click()
    await expect(page).toHaveURL(/\/login$/)
    await page.goto(path)
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole('button', { name: 'Thêm bảo trì' })).toHaveCount(0)
    await page.getByLabel('Email', { exact: true }).fill(email)
    await page.getByLabel('Mật khẩu', { exact: true }).fill(password)
    await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`court=${venue.id}&date=${day}$`))
    await expect(page.getByLabel('Sân đang quản lý')).toHaveValue(venue.id)
    await expect(page.getByRole('button', { name: 'Thêm bảo trì' })).toBeEnabled()
  } finally {
    await owner.context.close()
  }
})

test('TC-009/012/013 court filters follow navigation, validation, and clear actions', async ({ browser, page }) => {
  const owner = await actor(browser, 'search-owner', true)
  try {
    const venue = await court(owner.page, 'Filter navigation', 'Tennis')
    const alternate = await court(owner.page, 'Filter other result', 'Tennis')
    await slot(owner.page, venue.id, 8)
    await slot(owner.page, alternate.id, 10)
    const applied = new URLSearchParams({
      q: 'FILTER NAVIGATION', sport: 'Tennis', area: venue.area, start: `${day}T08:00`, end: `${day}T09:00`,
    })
    await page.goto(`/?${applied}`)
    const name = page.getByLabel('Tên sân', { exact: true })
    const area = page.getByLabel('Địa chỉ hoặc khu vực', { exact: true })
    const start = page.getByLabel('Bắt đầu · tùy chọn', { exact: true })
    const end = page.getByLabel('Kết thúc · tùy chọn', { exact: true })
    const submit = page.getByRole('button', { name: 'Tìm sân', exact: true })
    const card = page.getByRole('heading', { name: venue.name, exact: true })
    const other = page.getByRole('heading', { name: alternate.name, exact: true })
    await expect(card).toBeVisible()
    await expect(other).toHaveCount(0)
    await page.reload()
    await expect(name).toHaveValue(applied.get('q')!)
    for (const invalid of [`${day}T08:00`, `${day}T07:00`]) {
      await end.fill(invalid)
      await submit.click()
      await expect(end).toBeFocused()
      await expect(end).toHaveAttribute('aria-invalid', 'true')
      await expect(end).toHaveAccessibleDescription(/Có thể bỏ trống.*kết thúc phải sau bắt đầu/)
      await expect(area).toHaveValue(venue.area)
      await expect(name).toHaveValue(applied.get('q')!)
      await expect(start).toHaveValue(`${day}T08:00`)
      await expect(page.getByRole('button', { name: /Tennis/ })).toBeVisible()
      expect(new URL(page.url()).searchParams.get('end')).toBe(`${day}T09:00`)
      await expect(card).toBeVisible()
    }
    const header = page.getByRole('navigation', { name: 'Điều hướng chính' })
    await header.getByRole('link', { name: 'Tìm sân', exact: true }).click()
    await expect(name).toHaveValue('')
    await expect(area).toHaveValue('')
    await expect(other).toBeVisible()
    await page.goBack()
    await expect(end).toHaveValue(`${day}T09:00`)
    await expect(other).toHaveCount(0)
    await page.goForward()
    await expect(name).toHaveValue('')
    await expect(other).toBeVisible()
    await page.goBack()
    await page.getByRole('button', { name: 'Chỉ xóa thời gian', exact: true }).click()
    expect(Object.fromEntries(new URL(page.url()).searchParams)).toEqual({
      q: applied.get('q'), sport: 'Tennis', area: venue.area,
    })
    await expect(start).toHaveValue('')
    await expect(end).toHaveValue('')
    await name.fill('no matching court for this run')
    await submit.click()
    await expect(page.getByRole('heading', { name: 'Không có sân phù hợp' })).toBeVisible()
    await page.locator('.search-form').getByRole('button', { name: 'Xóa tất cả', exact: true }).click()
    await expect(name).toHaveValue('')
    await expect(other).toBeVisible()
    const malformed = new URLSearchParams(applied)
    malformed.set('start', 'malformed')
    await page.goto(`/?${malformed}`)
    await expect(start).toHaveAttribute('aria-invalid', 'true')
    await expect(page.getByRole('heading', { name: 'Kiểm tra khoảng thời gian' })).toBeVisible()
    await expect(name).toHaveValue(applied.get('q')!)
    await expect(area).toHaveValue(venue.area)
    await expect(end).toHaveValue(`${day}T09:00`)
  } finally {
    await owner.context.close()
  }
})

test('TC-009 older catalogue response cannot replace a newer search', async ({ browser, page }) => {
  const owner = await actor(browser, 'search-delay-owner', true)
  const release = Promise.withResolvers<void>()
  const delivered = Promise.withResolvers<void>()
  try {
    const old = await court(owner.page, 'Slow result')
    const newest = await court(owner.page, 'Latest result')
    await page.route(
      (url) => url.pathname === '/api/courts' && url.searchParams.get('q') === old.name,
      async (route) => {
        const result = await route.fetch()
        await release.promise
        await route.fulfill({ response: result }).catch(() => {})
        delivered.resolve()
      }
    )
    await page.goto('/')
    const input = page.getByLabel('Tên sân', { exact: true })
    const submit = page.getByRole('button', { name: 'Tìm sân', exact: true })
    await input.fill(old.name)
    const request = page.waitForRequest((req) => new URL(req.url()).searchParams.get('q') === old.name)
    await submit.click()
    await request
    await input.fill(newest.name)
    await submit.click()
    await expect(page.getByRole('heading', { name: newest.name, exact: true })).toBeVisible()
    release.resolve()
    await delivered.promise
    await expect(page.getByRole('heading', { name: old.name, exact: true })).toHaveCount(0)
  } finally {
    release.resolve()
    await owner.context.close()
  }
})

test('TC-039 maintenance refreshes affected slots from both days and revalidates before save', async ({ browser }) => {
  const owner = await actor(browser, 'maintenance-preview-owner', true)
  const player = await actor(browser, 'maintenance-preview-player')
  try {
    const { page } = owner
    const venue = await court(page, 'Multi-day interval')
    await slot(page, venue.id, 8)
    await slot(page, venue.id, 9)
    const second = await slot(page, venue.id, 9, nextDay)
    await slot(page, venue.id, 10, nextDay)
    const path = `/api/owner/courts/${venue.id}/maintenance`
    await page.goto(`/owner/schedule?court=${venue.id}&date=${day}`)
    await page.getByRole('button', { name: 'Thêm bảo trì' }).click()
    await page.getByLabel('Bắt đầu bảo trì').fill(`${day}T09:00`)
    await page.getByLabel('Kết thúc bảo trì').fill(`${nextDay}T10:00`)
    await page.getByRole('button', { name: 'Xem trước ảnh hưởng' }).click()
    const dialog = page.getByRole('dialog', { name: 'Xem trước ảnh hưởng bảo trì' })
    const impacts = dialog.getByRole('listitem')
    await expect(impacts).toHaveCount(2)
    for (const row of await impacts.all()) await expect(row).toContainText('09:00–10:00')
    const saved = await book(player.page, [second])
    await dialog.getByRole('button', { name: 'Xác nhận bảo trì' }).click()
    await expect(dialog.getByRole('alert')).toContainText('đã có lượt đặt xác nhận')
    await expect(dialog.getByRole('button', { name: 'Xác nhận bảo trì' })).toBeDisabled()
    expect(await api(page, path)).toEqual([])
    await dialog.getByRole('button', { name: 'Tải lại ảnh hưởng' }).click()
    await expect(impacts.nth(1)).toContainText('Đã đặt')
    expect(await api(player.page, `/api/bookings/${saved.id}`)).toMatchObject({
      id: saved.id, status: 'CONFIRMED', total_price_vnd: 120000,
    })
  } finally {
    await owner.context.close()
    await player.context.close()
  }
})

test('TC-037 reviews, discards and publishes eight slots including the midnight boundary', async ({ browser }) => {
  const owner = await actor(browser, 'eight-slots-owner', true)
  try {
    const { page } = owner
    const venue = await court(page, 'Eight evening rows')
    const path = `/api/owner/courts/${venue.id}`
    await api(page, `${path}/hours`, 'PUT', {
      windows: Array.from({ length: 7 }, (_, weekday) => ({ weekday, opens_minute: 360, closes_minute: 1440 })),
    })
    await page.goto(`/owner/schedule?court=${venue.id}&date=${day}`)
    const prepare = async () => {
      await page.getByRole('button', { name: 'Tạo nhanh nhiều slot' }).click()
      await page.getByLabel('Từ giờ').fill('16:00')
      await page.getByLabel('Đến giờ').fill('24:00')
      await page.getByRole('button', { name: 'Tạo / thay danh sách nháp' }).click()
      await page.getByLabel('Giá dòng 8').fill('150000')
      await page.getByRole('button', { name: 'Xem trước toàn bộ' }).click()
      await expect(page.locator('.draft-row')).toHaveCount(8)
      await expect(page.locator('.draft-row').last()).toContainText('23:00–24:00')
      await expect(page.locator('.draft-row').last()).toContainText('150.000')
    }
    await prepare()
    await page.getByRole('button', { name: 'Hủy nháp, không công bố' }).click()
    await page.getByRole('button', { name: 'Bỏ thay đổi và tiếp tục' }).click()
    expect(await api(page, `${path}/slots?date=${day}`)).toEqual([])
    await prepare()
    const response = page.waitForResponse((result) =>
      result.url().endsWith('/slots/batch') && result.request().method() === 'POST')
    await page.getByRole('button', { name: 'Xác nhận công bố 8 slot' }).click()
    expect((await response).status()).toBe(201)
    await expect(page.locator('.calendar-row.slot')).toHaveCount(8)
    const rows = await api<Slot[]>(page, `${path}/slots?date=${day}`)
    expect(new Set(rows.map((row) => row.id)).size).toBe(8)
    expect(rows.map((row) => row.price_vnd)).toEqual([...Array(7).fill(120000), 150000])
    expect(await api(page, `${path}/slots?date=${nextDay}`)).toEqual([])
  } finally {
    await owner.context.close()
  }
})

test('TC-069 a booking confirmed after batch review leaves the whole schedule unchanged', async ({ browser }) => {
  const owner = await actor(browser, 'batch-race-owner', true)
  const player = await actor(browser, 'batch-race-player')
  try {
    const { page } = owner
    const venue = await court(page, 'Batch change after review')
    const existing = await slot(page, venue.id, 7)
    const path = `/api/owner/courts/${venue.id}/slots?date=${day}`
    await page.goto(`/owner/schedule?court=${venue.id}&date=${day}`)
    await page.getByRole('button', { name: 'Tạo nhanh nhiều slot' }).click()
    await page.getByLabel('Đến giờ').fill('08:00')
    await page.getByRole('button', { name: 'Tạo / thay danh sách nháp' }).click()
    await page.getByRole('button', { name: 'Xem trước toàn bộ' }).click()
    const booking = await book(player.page, [existing])
    const before = await api<Slot[]>(page, path)
    const response = page.waitForResponse((result) =>
      result.url().endsWith('/slots/batch') && result.request().method() === 'POST')
    await page.getByRole('button', { name: 'Xác nhận công bố 2 slot' }).click()
    expect((await response).status()).toBe(409)
    await expect(page.getByRole('alert')).toContainText('lượt đặt xác nhận')
    expect(await api(page, path)).toEqual(before)
    const persisted = await api(player.page, `/api/bookings/${booking.id}`)
    expect(persisted).toEqual(booking)
  } finally {
    await owner.context.close()
    await player.context.close()
  }
})

test('TC-084 joining at 2/4 shows 3/4 OPEN and an 80,000 VND share immediately', async ({ browser }) => {
  const owner = await actor(browser, 'share-owner', true)
  const organizer = await actor(browser, 'share-organizer')
  const member = await actor(browser, 'share-member')
  const joiner = await actor(browser, 'share-joiner')
  try {
    const venue = await court(owner.page, 'Three-person share')
    const slots = [await slot(owner.page, venue.id, 8), await slot(owner.page, venue.id, 9)]
    const booking = await book(organizer.page, slots)
    const room = await api<Room>(organizer.page, `/api/bookings/${booking.id}/room`, 'POST', { capacity: 4 })
    await api(member.page, `/api/rooms/${room.id}/join`, 'POST')
    const before = await api<Room>(organizer.page, `/api/rooms/${room.id}`)
    expect(before).toMatchObject({ status: 'OPEN', member_count: 2, estimated_share_vnd: 120000 })
    await joiner.page.goto(`/rooms/${room.id}`)
    await joiner.page.getByRole('button', { name: 'Tham gia phòng' }).click()
    await joiner.page.getByRole('button', { name: 'Xác nhận tham gia' }).click()
    await expect(joiner.page.getByText('3 / 4 thành viên', { exact: true })).toBeVisible()
    await expect(joiner.page.getByRole('heading', { name: /Ước tính 80\.000/ })).toBeVisible()
    await expect(joiner.page.locator('.badge-open')).toHaveText('Còn chỗ')
    await expect(joiner.page.locator('.member-list li')).toHaveCount(3)
    const after = await api<Room>(organizer.page, `/api/rooms/${room.id}`)
    expect(after.members.slice(0, 2)).toEqual(before.members)
    expect(after).toMatchObject({ status: 'OPEN', member_count: 3, estimated_share_vnd: 80000 })
  } finally {
    await Promise.all([owner.context, organizer.context, member.context, joiner.context].map((context) => context.close()))
  }
})

test('TC-044 room location field restores with header navigation and browser history', async ({ page }) => {
  await page.goto('/rooms?location=location-with-no-results')
  const field = page.getByLabel('Địa chỉ hoặc khu vực')
  await expect(field).toHaveValue('location-with-no-results')
  await expect(page.getByRole('heading', { name: 'Không có phòng phù hợp' })).toBeVisible()
  await field.fill('unsubmitted draft')
  await page.getByRole('navigation', { name: 'Điều hướng chính' })
    .getByRole('link', { name: 'Open Play', exact: true }).click()
  await expect(field).toHaveValue('')
  await page.goBack()
  await expect(field).toHaveValue('location-with-no-results')
  await page.reload()
  await expect(field).toHaveValue('location-with-no-results')
  await page.getByRole('button', { name: 'Xóa địa điểm' }).click()
  await expect(field).toHaveValue('')
  await expect(page).toHaveURL(/\/rooms$/)
})

test('TC-054 renders the unavailable estimate for a room with no usable snapshot', async ({ browser, page }) => {
  const owner = await actor(browser, 'estimate-fallback-owner', true)
  const player = await actor(browser, 'estimate-fallback-player')
  try {
    const venue = await court(owner.page, 'Estimate fallback')
    const booking = await book(player.page, [await slot(owner.page, venue.id, 8)])
    const room = await api<Room>(player.page, `/api/bookings/${booking.id}/room`, 'POST', { capacity: 4 })
    // The service suite verifies real missing snapshot rows. Inject that one
    // response field here while retaining the live room and full API contract.
    await page.route(`**/api/rooms/${room.id}`, async (route) => {
      const live = await route.fetch()
      expect(live.ok()).toBe(true)
      await route.fulfill({ response: live, json: {
        ...await live.json(), estimated_share_vnd: null, estimate_status: 'unavailable',
      } })
    })
    await page.goto(`/rooms/${room.id}`)
    await expect(page.getByRole('heading', { name: 'Ước tính không khả dụng' })).toBeVisible()
    await expect(page.getByText('1 / 4 thành viên', { exact: true })).toBeVisible()
    await expect(page.getByText('120.000', { exact: false })).toHaveCount(0)
  } finally {
    await owner.context.close()
    await player.context.close()
  }
})
