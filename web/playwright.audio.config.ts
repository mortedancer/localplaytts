import { defineConfig } from '@playwright/test';

const BASE = process.env.PLAYWRIGHT_BASE_URL ?? 'http://127.0.0.1:4911';

export default defineConfig({
  testDir: './e2e',
  testMatch: 'audio-engine.spec.ts',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: BASE,
    locale: 'en-US',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
  },
});
