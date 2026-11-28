import { defineConfig } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const webRoot = path.dirname(fileURLToPath(import.meta.url));
const dramaRoot = path.resolve(webRoot, '..');
const API_PORT = 4930;
const WEB_PORT = 4931;
const BASE = process.env.PLAYWRIGHT_BASE_URL ?? `http://127.0.0.1:${WEB_PORT}`;
const API = process.env.E2E_API_URL || `http://127.0.0.1:${API_PORT}`;
const dataDir = path.join(dramaRoot, 'data', 'ui-markup');
const venvPython = '/workspace/drama/.venv/bin/python';
const fixturePath = path.join(dramaRoot, 'tests', 'fixtures', 'xai_full_vishnevy_sad_fixture.json');
const distDir = process.env.MARKUP_WEB_DIST || '/tmp/ui-markup-dist';


// Keep e2e/ids.ts (E2E_API_URL / E2E_API_PORT, default 5180) on this config's ports.
process.env.E2E_API_PORT ||= String(API_PORT);
process.env.E2E_API_URL ||= API;
process.env.E2E_WEB_PORT ||= String(WEB_PORT);
process.env.PLAYWRIGHT_BASE_URL ||= BASE;

export default defineConfig({
  testDir: './e2e',
  testMatch: /markup\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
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
  },
  webServer: [
    {
      command: `${venvPython} -m localplaytts --host 127.0.0.1 --port ${API_PORT} --data-dir ${dataDir}`,
      cwd: dramaRoot,
      url: `${API}/api/v1/health`,
      reuseExistingServer: true,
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
        RUNPOD_API_KEY: '',
        LOCALPLAYTTS_RUNPOD_ENDPOINT_ID: '',
        LOCALPLAYTTS_XAI_TRANSPORT: 'mock',
        LOCALPLAYTTS_XAI_REPLAY_PATH: fixturePath,
        LOCALPLAYTTS_DATA_DIR: dataDir,
        LOCALPLAYTTS_HOST: '127.0.0.1',
        LOCALPLAYTTS_PORT: String(API_PORT),
        PYTHONPATH: path.join(dramaRoot, 'src'),
      },
    },
    {
      command: `npx vite preview --outDir ${distDir} --port ${WEB_PORT} --strictPort --host 127.0.0.1`,
      cwd: webRoot,
      url: BASE,
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
