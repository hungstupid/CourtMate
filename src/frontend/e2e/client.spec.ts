import { expect, test } from '@playwright/test'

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
