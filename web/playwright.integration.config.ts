import { defineConfig } from '@playwright/test';

// ui-integration (stream 05). Servers are started by the runner (API 4950 / web 4951, mock TTS,
// LOCALPLAYTTS_XAI_TRANSPORT=mock + LOCALPLAYTTS_XAI_REPLAY_PATH, LOCALPLAYTTS_RUNPOD_TRANSPORT=mock,
// separate data dir) — no webServer here
// so the default 4120/4173 ports are never bound. INT_SPECS can widen the match to the stream specs.
const BASE = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:4951';
const specs = process.env.INT_SPECS ? new RegExp(process.env.INT_SPECS) : /(scenario|no-dead-controls|do-utra|runpod-backend|voice-setup|voice-library-fish)\.spec\.ts$/;

export default defineConfig({
  testDir: './e2e',
  testMatch: specs,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 20_000 },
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
    acceptDownloads: true,
    actionTimeout: 20_000,
  },
});
