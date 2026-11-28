import { defineConfig } from '@playwright/test';

const BASE = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:4921';
const API_PORT = Number(process.env.E2E_API_PORT || 4920);
process.env.E2E_API_PORT ||= String(API_PORT);
process.env.E2E_API_URL ||= `http://127.0.0.1:${API_PORT}`;
process.env.PLAYWRIGHT_BASE_URL ||= BASE;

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
    locale: 'en-US',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
  },
  projects: [
    { name: 'en', use: { locale: 'en-US' } },
    {
      name: 'ru',
      use: { locale: 'ru-RU' },
      testMatch: /timeline-play-stability\.spec\.ts/,
    },
  ],
  // Servers are started by the stream runner on 4920/4921; do not bind 4120/4173.
});
