/**
 * pc-run-fixes-10 (SPEC_fixes10 G) — paid RunPod jobs in the browser. MOCK ONLY: the API runs with
 * LOCALPLAYTTS_RUNPOD_OFFLINE=1 + the mock transport (checked first); the mock worker is slowed
 * with the mock-only setting runpod_fish_mock_job_s; the key is a fake, deleted afterwards.
 *  1. Timeline «Перегенерировать реплику» on a Fish line: price dialog (the old direct call got 428),
 *     RunPod answers after ~75 s (> the old 60 s cap) → the new take is loaded, no error.
 *  2. Editor: a running paid job → reload → progress again («можно закрыть страницу»), then «Готово».
 *  3. Price dialog says «реплик M, запросов N» (1440 and the maintainer's 390 flow, nothing clipped).
 */
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { API } from './ids';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FISH_DIR = path.resolve(HERE, '..', '..', 'tests', 'fixtures', 'voices_fish');
const H = { 'Content-Type': 'application/json' };
const FAKE_KEY = 'rp_E2E_FAKE_KEY_not_a_secret_10';
const SHOTS = process.env.PC10_SHOT_DIR || '';
const PHRASES = ['Доброе утро, как спалось?', 'Ты опять не спала всю ночь?', 'Чайник давно вскипел.', 'Где мои ключи от машины?'];

async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}
const patchSettings = (b: Record<string, unknown>) => j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify(b) });
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(250);
  await page.screenshot({ path: path.join(SHOTS, `${name}_${page.viewportSize()!.width}.png`) });
}
async function clipped(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const W = window.innerWidth; const out: string[] = [];
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      const r = (el as HTMLElement).getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right <= W + 1 && r.left >= -1) continue;
      let p = el.parentElement, scroller = false;
      while (p) { const cs = getComputedStyle(p); if (['auto', 'scroll', 'hidden'].includes(cs.overflowX)) { scroller = true; break; } p = p.parentElement; }
      if (scroller) continue;
      out.push(`${el.tagName.toLowerCase()}#${(el as HTMLElement).dataset.testid || ''} [${Math.round(r.left)}..${Math.round(r.right)}]`);
    }
    return out;
  });
}
async function project(n: number, name: string): Promise<{ pid: string; ids: string[] }> {
  const p = await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name }) });
  const fd = new FormData();
  fd.set('text', 'Сцена 1\n' + Array.from({ length: n }, (_, i) => `Анна: ${PHRASES[i % PHRASES.length]} Раз ${i + 1}.\n`).join(''));
  fd.set('fmt', 'txt');
  expect((await fetch(`${API}/api/v1/projects/${p.id}/import`, { method: 'POST', body: fd })).ok).toBeTruthy();
  const chars = await j<Array<{ id: string; name: string }>>(`/api/v1/projects/${p.id}/characters`);
  const anna = chars.find((c) => c.name === 'Анна')!;
  await j(`/api/v1/projects/${p.id}/characters/${anna.id}/fish-voice`, { method: 'POST', headers: H, body: JSON.stringify({ voice_id: 'fish-anna-bright' }) });
  const lines = await j<Array<{ id: string; line_type: string }>>(`/api/v1/projects/${p.id}/lines`);
  return { pid: p.id, ids: lines.filter((l) => l.line_type === 'dialogue').map((l) => l.id) };
}
async function apiGenerate(pid: string, ids: string[], wait = true): Promise<string> {
  const body = { scope: 'line', target_ids: ids, force: true };
  const est = await j<{ confirm_token?: string }>(`/api/v1/projects/${pid}/generate/estimate`, { method: 'POST', headers: H, body: JSON.stringify(body) });
  const job = await j<{ id: string }>(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ ...body, confirm_token: est.confirm_token }) });
  if (wait) await expect.poll(async () => (await j<{ status: string }>(`/api/v1/jobs/${job.id}`)).status, { timeout: 30_000 }).toMatch(/done|partial|error/);
  return job.id;
}
async function runs(): Promise<number> {
  const st = await j<{ jobs: Record<string, { requests: number }> }>('/api/v1/runpod/status');
  return Object.entries(st.jobs).filter(([k]) => !k.startsWith('preview-')).reduce((a, [, v]) => a + (v.requests || 0), 0);
}

let before: Record<string, unknown> = {};
test.beforeAll(async () => {
  const st = await j<{ transport: string; offline: boolean }>('/api/v1/runpod/status');
  expect(st.offline, 'API must run with LOCALPLAYTTS_RUNPOD_OFFLINE=1').toBe(true);
  expect(st.transport, 'API must run with the mock Runpod transport').toBe('MockRunpodTransport');
  before = await j('/api/v1/settings');
  await patchSettings({ runpod_fish_endpoint_id: 'e2eEndpoint10', runpod_fish_poll_s: 0.2, runpod_fish_job_limit_usd: 1, runpod_fish_mock_job_s: 0 });
  await j('/api/v1/settings/runpod-key', { method: 'PUT', headers: H, body: JSON.stringify({ key: FAKE_KEY }) });
  await j('/api/v1/voices/fish/import', { method: 'POST', headers: H, body: JSON.stringify({ folder: FISH_DIR }) });
});
test.afterAll(async () => {
  await patchSettings({
    runpod_fish_endpoint_id: String(before.runpod_fish_endpoint_id ?? ''), runpod_fish_poll_s: Number(before.runpod_fish_poll_s ?? 2),
    runpod_fish_job_limit_usd: Number(before.runpod_fish_job_limit_usd ?? 1), runpod_fish_mock_job_s: 0,
  }).catch(() => {});
  await fetch(API + '/api/v1/settings/runpod-key', { method: 'DELETE' }).catch(() => {});
});

test('timeline: RunPod answers after ~75 s (> old 60 s cap) → the new take is loaded', async ({ page }) => {
  test.setTimeout(240_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(1, 'pc10 timeline slow');
  await apiGenerate(pid, ids);
  const tracks = await j<Array<{ clips?: Array<{ id: string; line_id?: string; audio_path?: string }> }>>(`/api/v1/projects/${pid}/tracks`);
  const clip = tracks.flatMap((t) => t.clips || []).find((c) => c.line_id === ids[0])!;
  expect(clip).toBeTruthy();
  const oldPath = clip.audio_path;
  await patchSettings({ runpod_fish_mock_job_s: 75 });
  try {
    await page.goto(`/project/${pid}/timeline`);
    await expect(page.getByTestId(`clip-${clip.id}`)).toBeVisible({ timeout: 20_000 });
    const fetched: string[] = [];
    page.on('request', (r) => { if (r.url().includes(`/clips/${clip.id}/audio`)) fetched.push(r.url()); });
    const runs0 = await runs();
    await page.getByTestId(`clip-${clip.id}`).click({ button: 'right' });
    await page.getByTestId('ctx-regen').click();
    await expect(page.getByTestId('gen-confirm')).toBeVisible();          // paid → price first (was a 428)
    await page.getByTestId('gen-confirm-ok').click();
    await expect(page.getByTestId('busy-toast')).toBeVisible();
    await page.waitForTimeout(65_000);                                     // past the old 60 s give-up
    await expect(page.getByTestId('busy-toast')).toContainText('можно закрыть страницу');
    await shot(page, '01_timeline_waiting_runpod');
    await expect(page.getByTestId('busy-toast')).toHaveCount(0, { timeout: 90_000 });
    const after = (await j<Array<{ clips?: Array<{ id: string; audio_path?: string }> }>>(`/api/v1/projects/${pid}/tracks`))
      .flatMap((t) => t.clips || []).find((c) => c.id === clip.id)!;
    expect(after.audio_path).not.toBe(oldPath);
    await expect.poll(() => fetched.length, { timeout: 15_000 }).toBeGreaterThan(0);   // the engine fetched the new take
    expect(await runs()).toBe(runs0 + 1);
  } finally {
    await patchSettings({ runpod_fish_mock_job_s: 0 });
  }
});

test('editor: reload during a paid job shows its progress again', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(3, 'pc10 reload');
  await patchSettings({ runpod_fish_mock_job_s: 6, runpod_fish_window: 1 });
  try {
    const jid = await apiGenerate(pid, ids, false);
    await page.goto(`/project/${pid}`);
    await expect(page.getByTestId(`editor-line-${ids[0]}`)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('editor-toast')).toContainText('можно закрыть страницу', { timeout: 15_000 });
    await page.reload();
    await expect(page.getByTestId('editor-toast')).toContainText(/Озвучиваю .*готово/, { timeout: 15_000 });
    await shot(page, '02_editor_reattached_after_reload');
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    expect(await clipped(page)).toEqual([]);
    await shot(page, '02_editor_reattached_after_reload');
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(page.getByTestId('editor-toast')).toContainText('Готово: 3 из 3', { timeout: 60_000 });
    expect((await j<{ status: string }>(`/api/v1/jobs/${jid}`)).status).toBe('done');
    expect((await j<unknown[]>(`/api/v1/jobs?active=1&project_id=${pid}`)).length).toBe(0);
  } finally {
    await patchSettings({ runpod_fish_mock_job_s: 0, runpod_fish_window: 0 });
  }
});

test('price dialog: lines and RunPod requests (1440 and 390)', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(2, 'pc10 price');
  await page.goto(`/project/${pid}`);
  await expect(page.getByTestId(`editor-line-${ids[0]}`)).toBeVisible({ timeout: 15_000 });
  await page.getByTestId(`line-check-${ids[0]}`).click();
  await page.getByTestId(`line-check-${ids[1]}`).click({ modifiers: ['Shift'] });
  await page.setViewportSize({ width: 390, height: 844 });                 // the maintainer's flow: load at 1440, then 390
  await page.waitForTimeout(300);
  await page.getByTestId('mass-generate').click();
  await expect(page.getByTestId('gen-confirm')).toBeVisible();
  await expect(page.getByTestId('gen-confirm-requests')).toContainText(/реплик 2, запросов 2, ≈\$/);
  expect(await clipped(page)).toEqual([]);
  await shot(page, '03_price_dialog_requests');
  await page.setViewportSize({ width: 1440, height: 900 });
  await shot(page, '03_price_dialog_requests');
  await page.getByTestId('gen-confirm-cancel').click();
});
