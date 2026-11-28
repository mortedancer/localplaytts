import { defineConfig } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const webRoot = path.dirname(fileURLToPath(import.meta.url));
const dramaRoot = path.resolve(webRoot, '..');
// pc-run-fixes-10 (review #6): the default config used to start/attach to 4120/4174 with
// reuseExistingServer — on the PC that silently attached to the LIVE stack. Now: own ports
// (E2E_API_PORT / E2E_WEB_PORT, default 5180/5181), reserved ports refused, and an existing
// server is reused only when the caller points at it explicitly (E2E_API_URL + PLAYWRIGHT_BASE_URL,
// as the box runner does) or sets PW_REUSE_SERVERS=1.
const RESERVED = [8787, 4173, 5090, 3181, 3182, 3183, 4100, 4120, 4174, 4290, 8890];
const API_PORT = Number(process.env.E2E_API_PORT || 5180);
const PORT = Number(process.env.E2E_WEB_PORT || 5181);
const BASE = process.env.PLAYWRIGHT_BASE_URL ?? `http://127.0.0.1:${PORT}`;
const API = process.env.E2E_API_URL || `http://127.0.0.1:${API_PORT}`;
for (const u of [BASE, API]) {
  const p = Number(new URL(u).port);
  if (RESERVED.includes(p)) throw new Error(`playwright.config: port ${p} is reserved (live stack) — set E2E_API_PORT/E2E_WEB_PORT`);
}
const REUSE = process.env.PW_REUSE_SERVERS === '1' || !!(process.env.E2E_API_URL && process.env.PLAYWRIGHT_BASE_URL);
const WIN = process.platform === 'win32';
const PY = process.env.E2E_PYTHON || path.join(dramaRoot, '.venv', WIN ? 'Scripts' : 'bin', WIN ? 'python.exe' : 'python');
const dataDir = path.join(dramaRoot, 'data', 'e2e-runtime');

export default defineConfig({
  testDir: './e2e',
  // Specialized specs belong to playwright.{audio,markup,production,timeline}.config.ts
  // (they need stream ports or E2E_PROJECT_ID). Keep i18n-smoke + timeline-play-stability here.
  testIgnore: [
    /audio-engine\.spec\.ts/,
    /markup\.spec\.ts/,
    /(production|mobile-390)\.spec\.ts/,
    /timeline-ux\.spec\.ts/,
    /timeline\.spec\.ts/,
  ],
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  globalSetup: './e2e/global-setup.ts',
  use: {
    baseURL: BASE,
    locale: 'en-US',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
  },
  projects: [
    { name: 'en', use: { locale: 'en-US' } },
    {
      name: 'ru',
      use: { locale: 'ru-RU' },
      testMatch: /i18n-smoke\.spec\.ts|timeline-play-stability\.spec\.ts/,
    },
  ],
  webServer: [
    {
      command: `"${PY}" -m localplaytts --host 127.0.0.1 --port ${API_PORT} --data-dir "${dataDir}"`,
      cwd: dramaRoot,
      url: `${API}/api/v1/health`,
      reuseExistingServer: REUSE,
      timeout: 60_000,
      stdout: 'pipe',
      stderr: 'pipe',
      env: {
        ...process.env,
        LOCALPLAYTTS_TTS_BACKEND: 'mock',
        LOCALPLAYTTS_RUNPOD_TRANSPORT: 'mock',
        // HARD GUARD: offline Runpod (mock transport, localhost api_base, *.runpod.ai blocked in-process)
        LOCALPLAYTTS_RUNPOD_OFFLINE: '1',
        LOCALPLAYTTS_XAI_OFFLINE: '1', // pc9: *.x.ai blocked in-process
        LOCALPLAYTTS_XAI_TRANSPORT: 'mock',
        // the scenario / diff specs need the deterministic replay answer (same fixture as the markup config)
        LOCALPLAYTTS_XAI_REPLAY_PATH: path.join(dramaRoot, 'tests', 'fixtures', 'xai_full_vishnevy_sad_fixture.json'),
        RUNPOD_API_KEY: '',
        LOCALPLAYTTS_RUNPOD_ENDPOINT_ID: '',
        LOCALPLAYTTS_DATA_DIR: dataDir,
        LOCALPLAYTTS_HOST: '127.0.0.1',
        LOCALPLAYTTS_PORT: String(API_PORT),
        PYTHONPATH: path.join(dramaRoot, 'src'),
      },
    },
    {
      command: `npx vite preview --port ${PORT} --strictPort --host 127.0.0.1`,
      cwd: webRoot,
      url: BASE,
      reuseExistingServer: REUSE,
      env: { ...process.env, LOCALPLAYTTS_WEB_PORT: String(PORT), LOCALPLAYTTS_API_PORT: String(API_PORT) },
      timeout: 60_000,
    },
  ],
});
