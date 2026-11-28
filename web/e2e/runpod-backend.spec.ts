/**
 * runpod-fish — choosing the Fish Audio Drama 3 (Runpod) backend in Settings → Общие.
 * Live API with mock TTS; nothing here reaches Runpod: the key is a fake, saved into the
 * temporary e2e data dir through the key endpoint and never rendered back.
 */
import { test, expect } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };
const FAKE_KEY = 'rp_E2E_FAKE_KEY_not_a_secret_42';

async function j<T = Record<string, unknown>>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + path, init);
  return (await r.json()) as T;
}

let before: Record<string, unknown> = {};
test.beforeAll(async () => {
  // HARD GUARD: refuse to run against a server that could reach Runpod
  const st = await j<{ offline?: boolean; transport?: string }>('/api/v1/runpod/status');
  expect(st.offline, 'API must run with LOCALPLAYTTS_RUNPOD_OFFLINE=1').toBe(true);
  expect(st.transport).toBe('MockRunpodTransport');
  before = await j('/api/v1/settings');
});
test.afterAll(async () => {
  await fetch(API + '/api/v1/settings', {
    method: 'PATCH', headers: H,
    body: JSON.stringify({
      tts_backend: String(before.tts_backend_saved || before.tts_backend || 'mock'),
      runpod_fish_endpoint_id: String(before.runpod_fish_endpoint_id ?? ''),
      runpod_fish_job_limit_usd: Number(before.runpod_fish_job_limit_usd ?? 1),
    }),
  }).catch(() => {});
  await fetch(API + '/api/v1/settings/runpod-key', { method: 'DELETE' }).catch(() => {});
});

test('choose runpod_fish, set endpoint, limit and key; the key is never shown', async ({ page }) => {
  await page.goto('/settings?tab=general');
  const select = page.getByTestId('tts-backend');
  await expect(select).toBeVisible();
  await expect(select.locator('option[value="runpod_fish"]')).toHaveCount(1);

  const patched = page.waitForRequest((r) => r.url().endsWith('/api/v1/settings') && r.method() === 'PATCH');
  await select.selectOption('runpod_fish');
  expect(JSON.parse((await patched).postData() || '{}')).toMatchObject({ tts_backend: 'runpod_fish' });
  await expect.poll(async () => (await j('/api/v1/settings')).tts_backend_saved).toBe('runpod_fish');

  const panel = page.getByTestId('runpod-panel');
  await expect(panel).toBeVisible();
  await expect(page.getByTestId('runpod-spend')).toContainText('Расход Runpod всего: $0.0000');

  await page.getByTestId('runpod-endpoint').fill('e2eEndpoint42');
  await page.getByTestId('runpod-endpoint').blur();
  await expect.poll(async () => (await j('/api/v1/settings')).runpod_fish_endpoint_id).toBe('e2eEndpoint42');

  await page.getByTestId('runpod-job-limit').fill('0.5');
  await expect.poll(async () => (await j('/api/v1/settings')).runpod_fish_job_limit_usd).toBe(0.5);

  await expect(page.getByTestId('runpod-key-save')).toBeDisabled();
  await expect(page.getByTestId('runpod-key-input')).toHaveAttribute('type', 'password');
  await page.getByTestId('runpod-key-input').fill(FAKE_KEY);
  await page.getByTestId('runpod-key-save').click();
  await expect(page.getByTestId('runpod-key-status')).toHaveText('Ключ задан (файл)');
  await expect(page.getByTestId('runpod-key-input')).toHaveValue('');
  expect(await page.content()).not.toContain(FAKE_KEY);
  const st = await j<{ key: { has_key: boolean }; endpoint_id: string; job_limit_usd: number }>('/api/v1/runpod/status');
  expect(st.key.has_key).toBe(true);
  expect(st.endpoint_id).toBe('e2eEndpoint42');
  expect(JSON.stringify(st)).not.toContain(FAKE_KEY);
  expect(JSON.stringify(await j('/api/v1/settings'))).not.toContain(FAKE_KEY);

  // After a reload the choice and the endpoint are still there, the key still hidden.
  await page.reload();
  await expect(page.getByTestId('tts-backend')).toHaveValue('runpod_fish');
  await expect(page.getByTestId('runpod-endpoint')).toHaveValue('e2eEndpoint42');
  await expect(page.getByTestId('runpod-key-status')).toHaveText('Ключ задан (файл)');
  expect(await page.content()).not.toContain(FAKE_KEY);

  await page.getByTestId('runpod-key-delete').click();
  await expect(page.getByTestId('runpod-key-status')).toHaveText('Ключ не задан');

  // Back to mock.
  await page.getByTestId('tts-backend').selectOption('mock');
  await expect.poll(async () => (await j('/api/v1/settings')).tts_backend_saved).toBe('mock');
});
