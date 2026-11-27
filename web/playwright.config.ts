import { defineConfig } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const webRoot = path.dirname(fileURLToPath(import.meta.url));
const dramaRoot = path.resolve(webRoot, '..');
const PORT = 4174; // 4173 is a foreign vite on the PC (forbidden)
const BASE = process.env.PLAYWRIGHT_BASE_URL ?? `http://127.0.0.1:${PORT}`;
const API = process.env.E2E_API_URL || 'http://127.0.0.1:4120';
const dataDir = path.join(dramaRoot, 'data', 'e2e-runtime');

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  globalSetup: './e2e/global-setup.ts',
  use: {
    baseURL: BASE,
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
    channel: 'chrome',
    trace: 'off',
    video: 'off',
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
  },
  webServer: [
    {
      command: `${dramaRoot}/.venv/bin/python -m localplaytts --host 127.0.0.1 --port 4120 --data-dir ${dataDir}`,
      cwd: dramaRoot,
      url: `${API}/api/v1/health`,
      reuseExistingServer: true,
      timeout: 60_000,
      stdout: 'pipe',
      stderr: 'pipe',
      env: {
        ...process.env,
        LOCALPLAYTTS_TTS_BACKEND: 'mock',
        LOCALPLAYTTS_DATA_DIR: dataDir,
        LOCALPLAYTTS_HOST: '127.0.0.1',
        LOCALPLAYTTS_PORT: '4120',
        PYTHONPATH: path.join(dramaRoot, 'src'),
      },
    },
    {
      command: 'npm run preview',
      cwd: webRoot,
      url: BASE,
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
