/**
 * pc-run-fixes-8 — «Сгенерировать выбранное» + the Fish queue (bug_gen_selected/REPORT.md §6).
 * MOCK ONLY: the API runs with LOCALPLAYTTS_RUNPOD_OFFLINE=1 + the mock Runpod transport (checked
 * first); the key is a fake saved into the e2e data dir and deleted afterwards.
 *  1. 5 marked lines (2 error, 3 ready) + the cursor on a 6th → both buttons send exactly the 5, force.
 *  2. price dialog for 1 and 5 lines: «Отмена» → 0 /run, «Озвучить» → N /run; a 428 → the dialog again.
 *  3. per-line progress: the mock worker gives one result a second → badges change, «5 из 5».
 *  4. the job limit: modal «X из N, $Y», job «partial», «Дослать остаток» sends exactly the rest.
 *  5. «Приложение обновилось» banner when the API build differs.
 *  6. maintainer: check line 2, Shift-click line 7 → 6 checked, «Озвучить отмеченные (6)».
 *  7. 390 px the way maintainer checks (load at 1440, then setViewportSize 390×844).
 */
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { API } from './ids';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FISH_DIR = path.resolve(HERE, '..', '..', 'tests', 'fixtures', 'voices_fish');
const H = { 'Content-Type': 'application/json' };
const FAKE_KEY = 'rp_E2E_FAKE_KEY_not_a_secret_42';
const SHOTS = process.env.PC8_SHOT_DIR || '';
const PHRASES = ['Доброе утро.', 'Ты опять не спала?', 'Чайник вскипел.', 'Где ключи?', 'Я сейчас.', 'Подожди минуту.',
  'Ну что там?', 'Холодно сегодня.', 'Закрой окно.', 'Уже поздно.'];

async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}
const patchSettings = (b: Record<string, unknown>) => j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify(b) });
async function runs(): Promise<number> {
  const st = await j<{ jobs: Record<string, { requests: number }> }>('/api/v1/runpod/status');
  return Object.entries(st.jobs).filter(([k]) => !k.startsWith('preview-')).reduce((a, [, v]) => a + (v.requests || 0), 0);
}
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

/** A project with n lines of Анна on the Fish voice «fish-anna-bright» (runpod_fish, paid). */
async function project(n: number, name: string): Promise<{ pid: string; ids: string[] }> {
  const p = await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name }) });
  const fd = new FormData();
  fd.set('text', 'Сцена 1\n' + Array.from({ length: n }, (_, i) => `Анна: ${PHRASES[i % PHRASES.length]} ${i + 1}.\n`).join(''));
  fd.set('fmt', 'txt');
  expect((await fetch(`${API}/api/v1/projects/${p.id}/import`, { method: 'POST', body: fd })).ok).toBeTruthy();
  const chars = await j<Array<{ id: string; name: string }>>(`/api/v1/projects/${p.id}/characters`);
  const anna = chars.find((c) => c.name === 'Анна')!;
  await j(`/api/v1/projects/${p.id}/characters/${anna.id}/fish-voice`, { method: 'POST', headers: H, body: JSON.stringify({ voice_id: 'fish-anna-bright' }) });
  const lines = await j<Array<{ id: string; line_type: string }>>(`/api/v1/projects/${p.id}/lines`);
  return { pid: p.id, ids: lines.filter((l) => l.line_type === 'dialogue').map((l) => l.id) };
}
async function apiGenerate(pid: string, ids: string[]) {
  const body = { scope: 'line', target_ids: ids, force: true };
  const est = await j<{ confirm_token?: string }>(`/api/v1/projects/${pid}/generate/estimate`, { method: 'POST', headers: H, body: JSON.stringify(body) });
  const job = await j<{ id: string }>(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ ...body, confirm_token: est.confirm_token }) });
  await expect.poll(async () => (await j<{ status: string }>(`/api/v1/jobs/${job.id}`)).status, { timeout: 30_000 }).toMatch(/done|partial|error/);
}
async function openEditor(page: Page, pid: string, firstId: string) {
  await page.goto(`/project/${pid}`);
  await expect(page.getByTestId(`editor-line-${firstId}`)).toBeVisible({ timeout: 15_000 });
}

let before: Record<string, unknown> = {};
test.beforeAll(async () => {
  const st = await j<{ transport: string; offline: boolean }>('/api/v1/runpod/status');
  expect(st.offline, 'API must run with LOCALPLAYTTS_RUNPOD_OFFLINE=1').toBe(true);
  expect(st.transport, 'API must run with the mock Runpod transport').toBe('MockRunpodTransport');
  before = await j('/api/v1/settings');
  await patchSettings({ runpod_fish_endpoint_id: 'e2eEndpoint42', runpod_fish_poll_s: 0.2, runpod_fish_job_limit_usd: 1, runpod_fish_mock_job_s: 0 });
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

test('marked lines: both buttons send exactly the 5 marked (2 error, 3 ready), not the cursor line; force', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(8, 'pc8 marked');
  await apiGenerate(pid, ids.slice(0, 5));
  for (const id of ids.slice(0, 2)) {
    await j(`/api/v1/projects/${pid}/lines/${id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ status: 'error' }) });
  }
  await openEditor(page, pid, ids[0]);
  await page.getByTestId(`line-check-${ids[0]}`).click();
  await page.getByTestId(`line-check-${ids[4]}`).click({ modifiers: ['Shift'] });
  await page.getByTestId(`editor-line-${ids[5]}`).click();                      // the cursor on a 6th line
  await expect(page.getByTestId('generate-marked')).toHaveText(/Озвучить отмеченные \(5\)/);
  await expect(page.getByTestId('mass-generate')).toHaveText(/Озвучить выбранные \(5\)/);
  for (const btn of ['generate-marked', 'mass-generate']) {
    const runs0 = await runs();
    const reqP = page.waitForRequest((r) => r.url().endsWith('/generate/estimate') && r.method() === 'POST');
    await page.getByTestId(btn).click();
    const body = JSON.parse((await reqP).postData() || '{}');
    expect(body.target_ids.sort()).toEqual(ids.slice(0, 5).sort());
    expect(body.force).toBe(true);
    await expect(page.getByTestId('gen-confirm-jobs')).toContainText('5');
    if (btn === 'generate-marked') {
      await shot(page, '01_price_dialog_5');
      await page.getByTestId('gen-confirm-cancel').click();                     // «Отмена» → nothing sent
      await page.waitForTimeout(600);
      expect(await runs()).toBe(runs0);
    } else {
      const gen = page.waitForRequest((r) => /\/generate$/.test(r.url()) && r.method() === 'POST');
      await page.getByTestId('gen-confirm-ok').click();
      const g = JSON.parse((await gen).postData() || '{}');
      expect(g.target_ids.sort()).toEqual(ids.slice(0, 5).sort());
      expect(g.target_ids).not.toContain(ids[5]);
      await expect.poll(runs, { timeout: 30_000 }).toBe(runs0 + 5);             // exactly N /run
    }
  }
});

test('one line is priced too; a 428 opens the dialog again', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(2, 'pc8 one');
  await openEditor(page, pid, ids[0]);
  await page.getByTestId(`editor-line-${ids[1]}`).click();
  const runs0 = await runs();
  await page.getByTestId('generate-selected').click();
  await expect(page.getByTestId('gen-confirm')).toBeVisible();
  await expect(page.getByTestId('gen-confirm-jobs')).toContainText('1 реплика');
  await expect(page.getByTestId('gen-confirm-cold')).toBeVisible();
  await page.getByTestId('gen-confirm-cancel').click();
  await page.waitForTimeout(500);
  expect(await runs()).toBe(runs0);
  // the server answers 428 once (stale token / another selection) → the dialog comes back
  let faked = false;
  await page.route('**/generate', async (route) => {
    if (!faked && route.request().method() === 'POST') {
      faked = true;
      await route.fulfill({ status: 428, contentType: 'application/json', body: JSON.stringify({ detail: { need_confirm: true, message: 'подтвердите' } }) });
    } else await route.continue();
  });
  await page.getByTestId('generate-selected').click();
  await page.getByTestId('gen-confirm-ok').click();
  await expect(page.getByTestId('gen-confirm-again')).toBeVisible();
  await shot(page, '02_price_dialog_428_again');
  await page.getByTestId('gen-confirm-ok').click();
  await expect.poll(runs, { timeout: 30_000 }).toBe(runs0 + 1);
});

test('per-line progress: badges change one by one, «5 из 5»', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(5, 'pc8 progress');
  await patchSettings({ runpod_fish_mock_job_s: 1 });
  try {
    await openEditor(page, pid, ids[0]);
    await page.getByTestId(`line-check-${ids[0]}`).click();
    await page.getByTestId(`line-check-${ids[4]}`).click({ modifiers: ['Shift'] });
    await page.getByTestId('generate-marked').click();
    await page.getByTestId('gen-confirm-ok').click();
    await expect(page.locator('[data-testid^="line-state-"]').first()).toBeVisible({ timeout: 15_000 });   // job line_states arrived
    const seen = new Set<string>();
    let readyFirstAt = -1, readyLastAt = -1;
    const t0 = Date.now();
    let shotTaken = false;
    while (Date.now() - t0 < 40_000) {
      const states = await page.evaluate((list) => list.map((id) => document.querySelector(`[data-testid="line-state-${id}"]`)?.getAttribute('data-state') || 'final'), ids);
      states.forEach((s) => seen.add(s));
      const doneN = states.filter((s) => s === 'final' || s === 'ready').length;
      if (doneN >= 1 && readyFirstAt < 0) readyFirstAt = Date.now() - t0;
      if (!shotTaken && doneN >= 2 && doneN < 5) { shotTaken = true; await shot(page, '03_progress_per_line'); await page.setViewportSize({ width: 390, height: 844 }); await page.getByTestId(`line-check-${ids[0]}`).scrollIntoViewIfNeeded(); await shot(page, '03_progress_per_line'); await page.setViewportSize({ width: 1440, height: 900 }); }
      if (doneN === 5) { readyLastAt = Date.now() - t0; break; }
      await page.waitForTimeout(150);
    }
    expect(seen.has('runpod_queue') || seen.has('synth')).toBe(true);
    expect(readyLastAt - readyFirstAt).toBeGreaterThan(1500);               // one by one, not all at once
    await expect(page.getByTestId('editor-toast')).toContainText('5 из 5');
  } finally {
    await patchSettings({ runpod_fish_mock_job_s: 0 });
  }
});

test('job limit: modal X of N / $, job partial, «Дослать остаток» sends exactly the rest', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(5, 'pc8 limit');
  const body = { scope: 'line', target_ids: ids, force: true };
  const est = await j<{ usd_total: number; usd_each: number }>(`/api/v1/projects/${pid}/generate/estimate`, { method: 'POST', headers: H, body: JSON.stringify(body) });
  const limit = Math.round((est.usd_total - 1.5 * est.usd_each) * 10000) / 10000;   // fits 3 of 5
  await patchSettings({ runpod_fish_job_limit_usd: limit });
  try {
    await openEditor(page, pid, ids[0]);
    await page.getByTestId(`line-check-${ids[0]}`).click();
    await page.getByTestId(`line-check-${ids[4]}`).click({ modifiers: ['Shift'] });
    const runs0 = await runs();
    await page.getByTestId('generate-marked').click();
    await page.getByTestId('gen-confirm-ok').click();
    const dlg = page.getByTestId('limit-dialog');
    await expect(dlg).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('limit-text')).toContainText('озвучено 3 из 5');
    await expect(page.getByTestId('limit-text')).toContainText('Осталось 2 реплики');
    await shot(page, '04_limit_modal');
    const jobs = await j<Array<{ status: string; limit_info?: { remaining_ids: string[] } }>>(`/api/v1/projects/${pid}/jobs`);
    const job = jobs.find((x) => x.limit_info && x.limit_info.remaining_ids?.length)!;
    expect(job.status).toBe('partial');
    expect(await runs()).toBe(runs0 + 3);
    for (const id of job.limit_info!.remaining_ids) await expect(page.getByTestId(`line-status-${id}`)).toContainText('не отправлено (лимит)');
    await patchSettings({ runpod_fish_job_limit_usd: 1 });
    const reqP = page.waitForRequest((r) => r.url().endsWith('/generate/estimate') && r.method() === 'POST');
    await page.getByTestId('limit-send-rest').click();
    expect(JSON.parse((await reqP).postData() || '{}').target_ids.sort()).toEqual([...job.limit_info!.remaining_ids].sort());
    await page.getByTestId('gen-confirm-ok').click();                          // a new confirmation
    await expect.poll(runs, { timeout: 30_000 }).toBe(runs0 + 5);
  } finally {
    await patchSettings({ runpod_fish_job_limit_usd: 1 });
  }
});

test('«Приложение обновилось» banner when the API runs another build', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.waitForTimeout(800);
  await expect(page.getByTestId('update-banner')).toHaveCount(0);                // same build: quiet
  await page.route('**/api/v1/health', async (route) => {
    const r = await route.fetch();
    const b = await r.json();
    await route.fulfill({ response: r, json: { ...b, build: 'zz-newer-build' } });
  });
  await page.reload();
  await expect(page.getByTestId('update-banner')).toBeVisible();
  await expect(page.getByTestId('update-banner')).toContainText('Приложение обновилось');
  await shot(page, '05_update_banner');
});

test('maintainer: check line 2, Shift-click line 7 → 6 checked, «Озвучить отмеченные (6)»', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(9, 'pc8 shift');
  await openEditor(page, pid, ids[0]);
  await page.getByTestId(`line-check-${ids[1]}`).click();
  await page.getByTestId(`line-check-${ids[6]}`).click({ modifiers: ['Shift'] });
  for (let i = 0; i < ids.length; i++) {
    const want = i >= 1 && i <= 6;
    if (want) await expect(page.getByTestId(`line-check-${ids[i]}`)).toBeChecked();
    else await expect(page.getByTestId(`line-check-${ids[i]}`)).not.toBeChecked();
  }
  await expect(page.getByTestId('generate-marked')).toHaveText(/Озвучить отмеченные \(6\)/);
  await expect(page.getByTestId('mass-generate')).toHaveText(/Озвучить выбранные \(6\)/);
  await shot(page, '06_shift_range_6');
});

test('390 px (maintainer: load at 1440, then 390×844): marks, price dialog and limit modal fit', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { pid, ids } = await project(5, 'pc8 390');
  await openEditor(page, pid, ids[0]);
  await page.getByTestId(`line-check-${ids[0]}`).click();
  await page.getByTestId(`line-check-${ids[2]}`).click({ modifiers: ['Shift'] });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  expect(await clipped(page)).toEqual([]);
  await shot(page, '06_shift_range_6');
  await page.getByTestId('mass-generate').click();
  await expect(page.getByTestId('gen-confirm')).toBeVisible();
  expect(await clipped(page)).toEqual([]);
  await shot(page, '01_price_dialog_5');
  await page.getByTestId('gen-confirm-cancel').click();
  // limit modal at 390
  const est = await j<{ usd_total: number; usd_each: number }>(`/api/v1/projects/${pid}/generate/estimate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'line', target_ids: ids.slice(0, 3), force: true }) });
  await patchSettings({ runpod_fish_job_limit_usd: Math.round((est.usd_total - 0.5 * est.usd_each) * 10000) / 10000 });
  try {
    await page.getByTestId('mass-generate').click();
    await page.getByTestId('gen-confirm-ok').click();
    await expect(page.getByTestId('limit-dialog')).toBeVisible({ timeout: 30_000 });
    expect(await clipped(page)).toEqual([]);
    await shot(page, '04_limit_modal');
  } finally {
    await patchSettings({ runpod_fish_job_limit_usd: 1 });
  }
  await page.route('**/api/v1/health', async (route) => {
    const r = await route.fetch();
    await route.fulfill({ response: r, json: { ...(await r.json()), build: 'zz-newer-build' } });
  });
  await page.reload();
  await expect(page.getByTestId('update-banner')).toBeVisible();
  expect(await clipped(page)).toEqual([]);
  await shot(page, '05_update_banner');
});
