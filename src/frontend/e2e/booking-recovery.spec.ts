import { rename, rm, writeFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { Booking, Room, Slot } from '../src/lib/types'
import { actor, api, book, court, day, slot } from './review-fixtures'

type OwnerSlot = Slot & { booking_id: string | null }

for (const outcome of ['response lost', 'leave page', 'receipt unavailable then retry'] as const) {
  test(`recover one real confirmation after ${outcome}`, async ({ browser }) => {
    const owner = await actor(browser, 'receipt-owner', true)
    const player = await actor(browser, 'receipt-player')
    const { page } = player
    const committed = Promise.withResolvers<Booking>()
    const release = Promise.withResolvers<void>()
    let firstConfirmation = true
    try {
      const venue = await court(owner.page, 'Recover confirmation')
      const slots = [await slot(owner.page, venue.id, 8), await slot(owner.page, venue.id, 9)]
      await page.goto(`/courts/${venue.id}/slots?date=${day}`)
      await page.getByRole('button', { name: /08:00–09:00/ }).click()
      await page.getByRole('button', { name: /09:00–10:00/ }).click()
      await page.getByRole('button', { name: 'Xem lại đặt sân' }).click()
      await page.route('**/api/bookings', async (route) => {
        if (route.request().method() !== 'POST' || !firstConfirmation) return route.continue()
        firstConfirmation = false
        try {
          const response = await route.fetch()
          expect(response.status()).toBe(201)
          const booking: Booking = await response.json()
          if (outcome === 'receipt unavailable then retry') {
            await page.route(`**/api/bookings/${booking.id}`, (receipt) => receipt.fulfill({
              status: 503, json: {}, headers: { 'Access-Control-Allow-Origin': 'http://localhost:5173' },
            }), { times: 1 })
          }
          committed.resolve(booking)
          if (outcome === 'leave page') await release.promise
          await route.abort('failed').catch(() => {})
        } catch (error) {
          committed.reject(error)
          await route.abort().catch(() => {})
        }
      })
      await page.getByRole('button', { name: 'Xác nhận đặt sân' }).click()
      const accepted = await committed.promise
      if (outcome === 'leave page') {
        await page.goBack()
        release.resolve()
        await page.goto('/bookings')
        const receipt = page.getByRole('region', { name: 'Lượt xác nhận trước' })
        await expect(receipt).toBeVisible()
        await expect(page.getByRole('link', { name: 'Xem lượt đặt', exact: true }))
          .toHaveAttribute('href', `/bookings/${accepted.id}`)
        await page.getByRole('link', { name: 'Xem lượt đặt', exact: true }).click()
        await expect(receipt).toHaveCount(0)
      } else if (outcome === 'receipt unavailable then retry') {
        const dialog = page.getByRole('dialog', { name: 'Xem lại các slot đã chọn' })
        await expect(dialog.getByRole('status')).toContainText('Chưa xác minh được lượt đặt')
        await expect(dialog.getByRole('link', { name: 'Kiểm tra lịch đặt của tôi', exact: true }))
          .toHaveAttribute('href', '/bookings')
        await dialog.getByRole('button', { name: 'Thử xác nhận lại' }).click()
      }
      await expect(page).toHaveURL(new RegExp(`/bookings/${accepted.id}$`))
      await expect(page.locator('.badge-confirmed')).toBeVisible()
      const persisted = await api<Booking[]>(page, '/api/bookings')
      expect(persisted).toHaveLength(1)
      expect(persisted[0]).toMatchObject({ id: accepted.id, status: 'CONFIRMED', total_price_vnd: 240000 })
      expect(persisted[0].slots.map((row) => row.slot_id)).toEqual(slots.map((row) => row.id))
      const claims = await api<OwnerSlot[]>(owner.page, `/api/owner/courts/${venue.id}/slots?date=${day}`)
      expect(claims.map((row) => row.booking_id)).toEqual([accepted.id, accepted.id])
    } finally {
      release.resolve()
      await player.context.close()
      await owner.context.close()
    }
  })
}

for (const variant of ['first microsecond', 'one minute with earlier client header'] as const) {
  test(`TC-031 rejects cancellation at the ${variant} after the server cutoff`, async ({ browser }) => {
    const clockFile = process.env.COURTMATE_E2E_CLOCK_FILE
    if (!clockFile) throw new Error('Run the controlled-clock cases through scripts/ci-integration.sh.')
    const setClock = async (value: string) => {
      await writeFile(`${clockFile}.new`, value)
      await rename(`${clockFile}.new`, clockFile)
    }
    const owner = await actor(browser, 'cutoff-owner', true)
    const player = await actor(browser, 'cutoff-player')
    const member = await actor(browser, 'cutoff-member')
    const { page } = player
    try {
      const venue = await court(owner.page, 'Cancellation cutoff')
      const slots = [await slot(owner.page, venue.id, 18), await slot(owner.page, venue.id, 19)]
      const booking = await book(page, slots)
      const room = await api<Room>(page, `/api/bookings/${booking.id}/room`, 'POST', { capacity: 4 })
      await api(member.page, `/api/rooms/${room.id}/join`, 'POST')
      const bookingPath = `/api/bookings/${booking.id}`
      const roomPath = `/api/rooms/${room.id}`
      const ownerSchedule = `/api/owner/courts/${venue.id}/slots?date=${day}`
      const cutoff = new Date(booking.start_at).getTime() - 6 * 60 * 60 * 1000
      const earlier = new Date(cutoff - 1000).toISOString()
      await setClock(earlier)
      const enrolled = await api<Room>(page, roomPath)
      expect(enrolled).toMatchObject({ status: 'OPEN', member_count: 2 })
      const claims = await api<OwnerSlot[]>(owner.page, ownerSchedule)
      expect(claims.map((row) => row.booking_id)).toEqual([booking.id, booking.id])
      await page.goto('/bookings')
      await page.getByRole('link', { name: 'Xem chi tiết' }).click()
      const cancel = page.getByRole('button', { name: 'Hủy toàn bộ booking' })
      await expect(cancel).toBeEnabled()
      await cancel.click()

      if (variant === 'first microsecond') {
        await setClock(new Date(cutoff).toISOString().replace('.000Z', '.000001Z'))
      } else {
        await setClock(new Date(cutoff + 60_000).toISOString())
        await page.route(`**${bookingPath}/cancel`, async (route) => {
          if (route.request().method() !== 'POST') return route.continue()
          const headers = await route.request().allHeaders()
          const response = await route.fetch({ headers: { ...headers, 'x-client-received-at': earlier } })
          expect(response.status()).toBe(409)
          await route.fulfill({ response })
        })
      }
      const rejected = page.waitForResponse((response) =>
        response.url().endsWith(`${bookingPath}/cancel`) && response.request().method() === 'POST')
      await page.getByRole('button', { name: 'Xác nhận hủy booking' }).click()
      const response = await rejected
      expect(response.status()).toBe(409)
      expect((await response.json()).detail.code).toBe('CANCELLATION_TOO_LATE')
      await expect(page.getByRole('alert')).toContainText('Đã qua hạn hủy')
      await expect(cancel).toBeDisabled()
      await page.reload()
      await expect(cancel).toBeDisabled()
      await expect(page.getByText('Chỉ có thể hủy trước giờ chơi ít nhất 6 giờ.', { exact: true })).toBeVisible()
      const persisted = await api<Booking>(page, bookingPath)
      expect(persisted).toMatchObject({ status: 'CONFIRMED', slots: booking.slots, total_price_vnd: booking.total_price_vnd })
      expect(await api(owner.page, ownerSchedule)).toEqual(claims)
      expect(await api(page, roomPath)).toEqual(enrolled)
    } finally {
      await rm(clockFile, { force: true })
      await rm(`${clockFile}.new`, { force: true })
      await Promise.all([owner.context, player.context, member.context].map((context) => context.close()))
    }
  })
}
