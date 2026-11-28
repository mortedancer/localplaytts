/**
 * pc-run-fixes-6 — voices library + Fish (maintainer: «хочу услышать голос до озвучки сцены»).
 * Profile → «Прослушать» 3 Fish variants (the character's own line) → «Назначить» in 1 click
 * from the compare strip → voice the line: it goes through runpod_fish.
 * MOCK ONLY: the API must run with LOCALPLAYTTS_RUNPOD_TRANSPORT=mock (checked first, the test
 * refuses otherwise); the key is a fake saved into the e2e data dir and deleted afterwards.
 */
import { test, expect } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { API } from './ids';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FISH_DIR = path.resolve(HERE, '..', '..', 'tests', 'fixtures', 'voices_fish');
const H = { 'Content-Type': 'application/json' };
const FAKE_KEY = 'rp_E2E_FAKE_KEY_not_a_secret_42';

async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

let before: Record<string, unknown> = {};
test.beforeAll(async () => {
  const st = await j<{ transport: string; offline: boolean }>('/api/v1/runpod/status');
  // HARD GUARD: never talk to the real Runpod from tests
  expect(st.offline, 'API must run with LOCALPLAYTTS_RUNPOD_OFFLINE=1').toBe(true);
  expect(st.transport, 'API must run with the mock Runpod transport').toBe('MockRunpodTransport');
  before = await j('/api/v1/settings');
  await j('/api/v1/settings', {
    method: 'PATCH', headers: H,
    body: JSON.stringify({ runpod_fish_endpoint_id: 'e2eEndpoint42', runpod_fish_poll_s: 0.2, runpod_fish_job_limit_usd: 1 }),
  });
  await j('/api/v1/settings/runpod-key', { method: 'PUT', headers: H, body: JSON.stringify({ key: FAKE_KEY }) });
  const imp = await j<{ total: number }>('/api/v1/voices/fish/import', { method: 'POST', headers: H, body: JSON.stringify({ folder: FISH_DIR }) });
  expect(imp.total).toBeGreaterThanOrEqual(4);
});

test.afterAll(async () => {
  await fetch(API + '/api/v1/settings', {
    method: 'PATCH', headers: H,
    body: JSON.stringify({
      runpod_fish_endpoint_id: String(before.runpod_fish_endpoint_id ?? ''),
      runpod_fish_poll_s: Number(before.runpod_fish_poll_s ?? 2),
      runpod_fish_job_limit_usd: Number(before.runpod_fish_job_limit_usd ?? 1),
    }),
  }).catch(() => {});
  await fetch(API + '/api/v1/settings/runpod-key', { method: 'DELETE' }).catch(() => {});
});

test('profile: preview 3 Fish voices, assign one in 1 click, the line is voiced via runpod_fish', async ({ page }) => {
  const stamp = Date.now() % 100000;
  const line = `Доброе утро, ${stamp}.`;
  const proj = await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Fish ${stamp}` }) });
  const fd = new FormData();
  fd.set('text', `Сцена 1\nАнна: ${line}\nБорис: Вскипел.\n`);
  fd.set('fmt', 'txt');
  await fetch(`${API}/api/v1/projects/${proj.id}/import`, { method: 'POST', body: fd });
  const chars = await j<Array<{ id: string; name: string }>>(`/api/v1/projects/${proj.id}/characters`);
  const anna = chars.find((c) => c.name === 'Анна')!;
  const statusBefore = await j<{ jobs: Record<string, { requests: number }> }>('/api/v1/runpod/status');

  await page.goto(`/project/${proj.id}/character/${anna.id}`);
  const lib = page.getByTestId('char-voice-library');
  await expect(lib).toBeVisible();
  // the character's own line is what will be spoken
  await expect(page.getByTestId('char-lib-text-source')).toHaveValue(/^line:/);
  await expect(page.getByTestId('char-lib-text-source').locator('option:checked')).toContainText(line);

  const variants = ['fish-anna-warm', 'fish-anna-bright', 'fish-anna-tired'];
  for (const [i, v] of variants.entries()) {
    await page.getByTestId(`char-lib-listen-fish-${v}`).click();                 // actions 1–3
    await expect(page.getByTestId(`char-lib-compare-audio-${i}`)).toHaveAttribute('src', /\/api\/v1\/tts\/preview\/f-/);
  }
  await expect(page.getByTestId('char-lib-compare').locator('audio')).toHaveCount(3);
  await expect(page.getByTestId('char-lib-note')).toContainText('Runpod');
  // every preview is playable audio
  for (let i = 0; i < 3; i++) {
    const src = await page.getByTestId(`char-lib-compare-audio-${i}`).getAttribute('src');
    const r = await fetch(src!);
    expect(r.status).toBe(200);
    expect(r.headers.get('content-type')).toContain('audio/wav');
  }

  await page.getByTestId('char-lib-compare-assign-1').click();                      // action 4: 1 click
  await expect(page.getByTestId('char-msg')).toContainText('Анна — звонкая');
  await expect(page.getByTestId('char-voice-summary')).toHaveText('Голос Fish · Анна — звонкая');
  await expect(page.getByTestId('char-lib-current-fish-fish-anna-bright')).toBeVisible();
  const ch = await j<{ voice_profile: Record<string, unknown> }>(`/api/v1/projects/${proj.id}/characters/${anna.id}`);
  expect(ch.voice_profile).toMatchObject({ mode: 'fish_design', backend: 'runpod_fish', fish_voice_id: 'fish-anna-bright', seed: 1202 });

  await page.getByTestId('rebuild-all').click();                                    // action 5: voice the line
  // pc7: runpod_fish is paid → the job count and price are shown first and confirmed once
  await expect(page.getByTestId('gen-confirm')).toBeVisible();
  await expect(page.getByTestId('gen-confirm-jobs')).toContainText('1');
  await page.getByTestId('gen-confirm-ok').click();                                 // action 6: confirm the price
  await expect(page.getByTestId('char-msg')).toContainText('поставлена в очередь');
  await expect.poll(async () => {
    const ls = await j<Array<{ character_id: string; status: string }>>(`/api/v1/projects/${proj.id}/lines`);
    return ls.find((l) => l.character_id === anna.id)?.status;
  }, { timeout: 30_000 }).toBe('ready');

  const st = await j<{ jobs: Record<string, { requests: number; status?: string }> }>('/api/v1/runpod/status');
  const fresh = Object.entries(st.jobs).filter(([k]) => !(k in statusBefore.jobs) && !k.startsWith('preview-'));
  expect(fresh.length).toBe(1);                  // the generation job went through runpod_fish (mock)
  expect(fresh[0][1].requests).toBe(1);
  const day = Object.keys(st.jobs).find((k) => k.startsWith('preview-'))!;
  expect(st.jobs[day].requests - (statusBefore.jobs[day]?.requests ?? 0)).toBe(3);   // 3 paid previews
});
