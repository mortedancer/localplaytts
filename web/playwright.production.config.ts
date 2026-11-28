import { defineConfig } from '@playwright/test';

const BASE = process.env.PLAYWRIGHT_BASE_URL ?? 'http://127.0.0.1:4941';

export default defineConfig({
  testDir: './e2e',
  testMatch: /(production|mobile-390)\.spec\.ts$/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: [['list']],
  use: {
    baseURL: BASE,
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1440, height: 900 },
  },
});
