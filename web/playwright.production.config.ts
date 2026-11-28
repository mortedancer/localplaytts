import { defineConfig } from '@playwright/test';

const BASE = process.env.PLAYWRIGHT_BASE_URL ?? 'http://127.0.0.1:4941';
const API_PORT = Number(process.env.E2E_API_PORT || 4940);
process.env.E2E_API_PORT ||= String(API_PORT);
process.env.E2E_API_URL ||= `http://127.0.0.1:${API_PORT}`;
process.env.PLAYWRIGHT_BASE_URL ||= BASE;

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
    locale: 'en-US',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1440, height: 900 },
  },
});
