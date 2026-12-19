import { randomUUID } from 'node:crypto'
import { join } from 'node:path'
import { defineConfig } from '@playwright/test'

process.env.COURTMATE_E2E_MARKER ||= `e2e-${randomUUID().replaceAll("-", "")}`
const artifacts = process.env.COURTMATE_ARTIFACT_DIR

export default defineConfig({
  globalTeardown: process.env.E2E_BASE_URL ? undefined : "./e2e/cleanup.ts",
  testDir: './e2e',
  // API failure injection is a local regression suite, separate from real cloud acceptance.
  testIgnore: process.env.E2E_BASE_URL ? ['**/client.spec.ts', '**/booking-recovery.spec.ts'] : undefined,
  timeout: 120000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  outputDir: artifacts ? join(artifacts, 'browser-results') : undefined,
  reporter: artifacts ? [
    ['list'],
    ['junit', { outputFile: join(artifacts, 'playwright.xml') }],
    ['html', { outputFolder: join(artifacts, 'playwright-report'), open: 'never' }],
  ] : 'list',
  use: {
    baseURL: process.env.E2E_BASE_URL || 'http://localhost:5173',
    browserName: 'chromium',
    channel: process.env.BROWSER_CHANNEL || undefined,
    // Raw traces capture Firebase tokens and authentication request bodies.
    trace: 'off',
    screenshot: process.env.E2E_BASE_URL ? 'off' : 'only-on-failure',
    video: 'off',
  },
  webServer: process.env.E2E_BASE_URL ? undefined : {
    command: 'npm run dev',
    url: 'http://localhost:5173',
    reuseExistingServer: !process.env.CI && !process.env.COURTMATE_E2E_CLOCK_FILE,
  },
})
