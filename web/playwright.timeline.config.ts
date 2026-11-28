import { defineConfig } from '@playwright/test';

const BASE = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:4921';

export default defineConfig({
  testDir: './e2e',
  testMatch: /timeline.*\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: BASE,
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
  },
  // Servers are started by the stream runner on 4920/4921; do not bind 4120/4173.
});
