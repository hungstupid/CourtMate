import { expect, test } from '@playwright/test'
import { actor, api, password } from './review-fixtures'

test('Field preserves child accessibility attributes and combines descriptions @a11y', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(async () => {
    // @ts-expect-error Vite serves this local component fixture.
    const { mountField } = await import('/e2e/fixtures/field.fixture.tsx')
    const host = document.createElement('section')
    document.querySelector('main')!.append(host)
    mountField(host)
  })
  const field = page.getByRole('textbox', { name: 'Test address' })
  await expect(field).toHaveAttribute('id', 'named-field')
  await expect(field).toHaveAttribute('aria-invalid', 'grammar')
  await expect(field).toHaveAttribute('aria-errormessage', 'external-error')
  await expect(field).toHaveAccessibleDescription('External description. Enter a street and city.')
  const ids = (await field.getAttribute('aria-describedby'))!.split(' ')
  expect(ids).toHaveLength(2)
})

test('API client handles HTTP errors without echoing provider payloads', async ({
  page,
}) => {
  await page.goto('/')
  for (const status of [401, 403, 409, 422, 500, 503]) {
    await page.route('**/regression-client', (route) =>
      route.fulfill({
        status,
        contentType: 'application/json',
        body: '{"detail":"private-provider-sentinel"}',
        headers: { 'Access-Control-Allow-Origin': 'http://localhost:5173' },
      })
    )
    const result = await page.evaluate(async () => {
      // @ts-expect-error Vite serves this local source module in the regression runner.
      const { apiRequest } = await import('/src/lib/api.ts')
      try {
        await apiRequest('/regression-client', { authenticated: false })
      } catch (error) {
        const value = error as { status: number; message: string }
        return { status: value.status, message: value.message }
      }
    })
    expect(result?.status).toBe(status)
    expect(result?.message).not.toContain('private-provider-sentinel')
    await page.unroute('**/regression-client')
  }
})

test('API client cancels, times out, handles network failure and sends JSON', async ({
  page,
}) => {
  await page.goto('/')
  await page.route('**/regression-client', async (route) => {
    if (route.request().method() === 'OPTIONS') {
      await route.fulfill({
        status: 200,
        headers: {
          'Access-Control-Allow-Origin': 'http://localhost:5173',
          'Access-Control-Allow-Methods': 'POST',
          'Access-Control-Allow-Headers': 'content-type',
        },
      })
    } else
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: route.request().postData() || '{}',
        headers: { 'Access-Control-Allow-Origin': 'http://localhost:5173' },
      })
  })
  expect(
    await page.evaluate(async () => {
      // @ts-expect-error Vite local module.
      const { apiRequest } = await import('/src/lib/api.ts')
      return apiRequest('/regression-client', {
        method: 'POST',
        body: { example: 1 },
        authenticated: false,
      })
    })
  ).toEqual({ example: 1 })
  await page.unroute('**/regression-client')
  await page.route('**/regression-client', (route) => route.abort('failed'))
  expect(
    await page.evaluate(async () => {
      // @ts-expect-error Vite local module.
      const { apiRequest } = await import('/src/lib/api.ts')
      try {
        await apiRequest('/regression-client', { authenticated: false })
      } catch (error) {
        return (error as { kind: string }).kind
      }
    })
  ).toBe('network')
  await page.unroute('**/regression-client')
  await page.route('**/regression-client', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 100))
    await route.abort().catch(() => {})
  })
  const outcomes = await page.evaluate(async () => {
    // @ts-expect-error Vite local module.
    const { apiRequest } = await import('/src/lib/api.ts')
    const cancelled = new AbortController()
    cancelled.abort()
    const values = []
    for (const options of [{ signal: cancelled.signal }, { timeoutMs: 10 }]) {
      try {
        await apiRequest('/regression-client', {
          ...options,
          authenticated: false,
        })
      } catch (error) {
        values.push((error as { kind: string }).kind)
      }
    }
    return values
  })
  expect(outcomes).toEqual(['cancelled', 'timeout'])
})

test('session outage, retry and expiry fail closed', async ({ page }) => {
  await page.goto('/register')
  await page
    .getByLabel('Email', { exact: true })
    .fill(`${process.env.COURTMATE_E2E_MARKER}-outage@courtmate.test`)
  await page
    .getByLabel('Mật khẩu', { exact: true })
    .fill('Local-session-only-123!')
  let mode = 'offline'
  await page.route('**/api/me', async (route) => {
    if (mode === 'ready') return route.continue()
    await new Promise((resolve) => setTimeout(resolve, 400))
    await route.fulfill({
      status: mode === 'expired' ? 401 : 503,
      contentType: 'application/json',
      body: '{}',
      headers: { 'Access-Control-Allow-Origin': 'http://localhost:5173' },
    })
  })
  await page.getByRole('button', { name: 'Tạo tài khoản', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('tạm thời không khả dụng')
  await expect(
    page.getByRole('heading', { name: 'Thông tin cá nhân' })
  ).toHaveCount(0)
  mode = 'ready'
  await page.getByRole('button', { name: 'Thử lại phiên đăng nhập' }).click()
  await expect(page).toHaveURL('/')
  await page.goto('/profile')
  await expect(
    page.getByRole('heading', { name: 'Thông tin cá nhân' })
  ).toBeVisible()
  mode = 'expired'
  await page.reload()
  await expect(
    page.getByRole('button', { name: 'Đăng nhập', exact: true })
  ).toBeVisible()
  await expect(page.getByRole('alert')).toContainText(
    'Phiên đăng nhập đã hết hạn'
  )
  await expect(
    page.getByRole('heading', { name: 'Thông tin cá nhân' })
  ).toHaveCount(0)
})

test('a late 401 for the previous identity leaves the new login active', async ({ browser }) => {
  const previous = await actor(browser, 'late-auth-old')
  const next = await actor(browser, 'late-auth-new', true)
  const arrived = Promise.withResolvers<void>()
  const release = Promise.withResolvers<void>()
  const { page } = previous
  try {
    await page.goto('/profile')
    await expect(page.getByLabel('Email', { exact: true })).toHaveValue(previous.email)
    await page.route('**/api/session-regression', async (route) => {
      if (route.request().method() === 'OPTIONS') {
        return route.fulfill({ status: 204, headers: {
          'Access-Control-Allow-Origin': 'http://localhost:5173',
          'Access-Control-Allow-Headers': 'authorization',
        } })
      }
      arrived.resolve()
      await release.promise
      await route.fulfill({ status: 401, json: {}, headers: {
        'Access-Control-Allow-Origin': 'http://localhost:5173',
      } })
    })
    const oldResponse = page.evaluate(async () => {
      // @ts-expect-error Vite serves the real client module in local E2E.
      const { apiRequest } = await import('/src/lib/api.ts')
      try {
        await apiRequest('/api/session-regression')
      } catch (error) {
        return (error as { status: number }).status
      }
    })
    await arrived.promise
    await page.getByRole('button', { name: 'Đăng xuất' }).click()
    await expect(page).toHaveURL('/login')
    await page.getByLabel('Email', { exact: true }).fill(next.email)
    await page.getByLabel('Mật khẩu', { exact: true }).fill(password)
    await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click()
    await expect(page.getByLabel('Email', { exact: true })).toHaveValue(next.email)
    release.resolve()
    expect(await oldResponse).toBe(401)
    const expected = await api(next.page, '/api/me')
    expect(await api(page, '/api/me')).toEqual(expected)
    await expect(page).toHaveURL('/profile')
    await expect(page.getByRole('alert').filter({ hasText: 'hết hạn' })).toHaveCount(0)
  } finally {
    release.resolve()
    await previous.context.close()
    await next.context.close()
  }
})

test('public reads recover within a fixed budget and writes are never replayed', async ({ page }) => {
  await page.goto('/')
  const counts: Record<string, number> = {}
  await page.route('**/regression-recovery/*', async (route) => {
    const key = new URL(route.request().url()).pathname.split('/').pop()!
    counts[key] = (counts[key] ?? 0) + 1
    if (key === 'startup' && counts[key] === 1) return route.abort('failed')
    const status = key === 'startup' && counts[key] === 3 ? 200 : key === 'limited' ? 429 : 503
    await route.fulfill({
      status,
      json: { status },
      headers: { 'Access-Control-Allow-Origin': 'http://localhost:5173' },
    })
  })
  const statuses = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the local source module.
    const { apiRequest } = await import('/src/lib/api.ts')
    const results = []
    for (const key of ['startup', 'down', 'limited', 'write', 'deadline']) {
      try {
        const data = await apiRequest('/regression-recovery/' + key, {
          authenticated: false,
          method: key === 'write' ? 'POST' : 'GET',
          timeoutMs: key === 'deadline' ? 500 : 10000,
        })
        results.push(data.status)
      } catch (error) {
        const value = error as { status: number; kind: string }
        results.push(value.status || value.kind)
      }
    }
    return results
  })
  expect(statuses).toEqual([200, 503, 429, 503, 'timeout'])
  expect(counts).toEqual({ startup: 3, down: 3, limited: 1, write: 1, deadline: 1 })
})
