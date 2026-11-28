/**
 * pc-run-fixes-7 — full voice editor (maintainer: «создавать, редактировать… послушать до того, как применять»).
 * (a) from scratch → 4 variants (price + ONE confirm) → listen → anchor → stability → save → assign to 2
 *     characters, in ≤ 12 user actions;
 * (b) imported set-B voice → change temperature → listen → save v2 → roll back to v1;
 * (batch) «Пакетная генерация»: 2 voices × 2 phrases × seed range, one total + one confirm, background
 *     progress, drafts kept in the library with a batch filter, manual delete only.
 * MOCK ONLY: refuses unless the API runs with the offline mock Runpod transport; fake key, removed after.
 */
import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { API } from './ids';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SETS = path.resolve(HERE, '..', '..', 'tests', 'fixtures', 'voice_sets');
const H = { 'Content-Type': 'application/json' };
const FAKE_KEY = 'rp_E2E_FAKE_KEY_not_a_secret_42';

async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

let before: Record<string, unknown> = {};
let pid = '';
let chars: Record<string, string> = {};
test.beforeAll(async () => {
  const st = await j<{ transport: string; offline: boolean }>('/api/v1/runpod/status');
  expect(st.offline, 'API must run with LOCALPLAYTTS_RUNPOD_OFFLINE=1').toBe(true);
  expect(st.transport, 'API must run with the mock Runpod transport').toBe('MockRunpodTransport');
  before = await j('/api/v1/settings');
  await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ runpod_fish_endpoint_id: 'e2eEndpoint42', runpod_fish_poll_s: 0.05, runpod_fish_job_limit_usd: 5 }) });
  await j('/api/v1/settings/runpod-key', { method: 'PUT', headers: H, body: JSON.stringify({ key: FAKE_KEY }) });
  for (const f of ['voice_candidates', 'voices_fish']) {
    await j('/api/v1/voices/fish/import', { method: 'POST', headers: H, body: JSON.stringify({ folder: path.join(SETS, f) }) });
  }
  const proj = await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Редактор голосов ${Date.now() % 100000}` }) });
  pid = proj.id;
  const fd = new FormData();
  fd.set('text', 'Сцена 1\nАнна: Доброе утро. Чайник вскипел.\nБорис: Иду.\nВера: Тише.\n');
  fd.set('fmt', 'txt');
  await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  chars = Object.fromEntries((await j<Array<{ id: string; name: string }>>(`/api/v1/projects/${pid}/characters`)).map((c) => [c.name, c.id]));
  // Борис already has a voiced line: it must be kept and flagged after the assign
  await j(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [] }) });
  await expect.poll(async () => (await j<Array<{ status: string }>>(`/api/v1/projects/${pid}/lines`)).every((l) => l.status === 'ready'), { timeout: 30_000 }).toBe(true);
});

test.afterAll(async () => {
  await fetch(API + '/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({
    runpod_fish_endpoint_id: String(before.runpod_fish_endpoint_id ?? ''), runpod_fish_poll_s: Number(before.runpod_fish_poll_s ?? 2),
    runpod_fish_job_limit_usd: Number(before.runpod_fish_job_limit_usd ?? 1) }) }).catch(() => {});
  await fetch(API + '/api/v1/settings/runpod-key', { method: 'DELETE' }).catch(() => {});
});

/** counts user actions (clicks / fills / checks) */
function actions(page: Page) {
  let n = 0;
  return {
    get count() { return n; },
    click: async (id: string) => { n++; await page.getByTestId(id).click(); },
    fill: async (id: string, v: string) => { n++; await page.getByTestId(id).fill(v); },
    check: async (id: string) => { n++; await page.getByTestId(id).check(); },
  };
}

test('(a) from scratch → 4 variants → listen → anchor → stability → save → assign to 2, ≤ 12 actions', async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto(`/voices?project=${pid}`); // start: the voices page of the project (not counted)
  const a = actions(page);
  await a.click('vlibs-new');
  await expect(page.getByTestId('voice-editor')).toBeVisible();
  await a.fill('ve-description', 'молодая женщина, тёплый низкий голос, говорит неспешно');
  await expect(page.getByTestId('ve-price')).toContainText('4 задания');
  await a.click('ve-generate');
  // (c) the price comes first: one dialog for 4 variants + the stability follow-up
  const dlg = page.getByTestId('paid-confirm');
  await expect(dlg).toBeVisible();
  await expect(page.getByTestId('paid-confirm-jobs')).toContainText('7 заданий');
  await expect(page.getByTestId('paid-confirm-usd')).toContainText('$');
  await a.click('paid-confirm-ok');
  await expect(page.getByTestId('draft-3')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('draft-strip')).toContainText('Гц');
  await a.click('draft-play-1');
  await expect(page.getByTestId('draft-play-1')).toHaveAttribute('data-playing', 'true');
  await a.click('draft-anchor-1');
  await expect(page.getByTestId('ve-anchor-pending')).toBeVisible();
  await expect(page.getByTestId('ve-stability')).toContainText('уже подтверждено');
  await a.click('ve-stability');
  await expect(page.getByTestId('stability-verdict')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('paid-confirm')).toHaveCount(0); // covered by the one confirm above
  await a.click('ve-save');
  await expect(page).toHaveURL(/\/voices\/edit\//);
  await expect(page.getByTestId('ve-anchor')).toBeVisible();
  await expect(page.getByTestId('ve-msg')).toContainText('создан');
  await a.click('ve-assign');
  await expect(page.getByTestId('assign-dialog')).toBeVisible();
  await a.check('assign-char-Анна');
  await a.check('assign-char-Борис');
  await expect(page.getByTestId('assign-kept')).toBeVisible();
  await a.click('assign-apply');
  await expect(page.getByTestId('ve-msg')).toContainText('назначен');
  await expect(page.getByTestId('ve-msg')).toContainText('старой версией голоса');
  expect(a.count, 'user actions').toBeLessThanOrEqual(12);
  await page.screenshot({ path: test.info().outputPath('a-done.png'), fullPage: true });

  const vid = decodeURIComponent(page.url().split('/voices/edit/')[1].split('?')[0]);
  for (const name of ['Анна', 'Борис']) {
    const c = await j<{ voice_profile: Record<string, unknown> }>(`/api/v1/projects/${pid}/characters/${chars[name]}`);
    expect(c.voice_profile.editor_voice_id).toBe(vid);
    expect(c.voice_profile.backend).toBe('runpod_fish');
  }
  // the already voiced line is kept and flagged in the scene editor
  const lines = await j<Array<{ id: string; character_id: string; audio_path: string | null }>>(`/api/v1/projects/${pid}/lines`);
  const boris = lines.find((l) => l.character_id === chars['Борис'])!;
  expect(boris.audio_path).toBeTruthy();
  await page.goto(`/project/${pid}`);
  await expect(page.getByTestId(`line-old-voice-${boris.id}`)).toBeVisible();
  // the unpicked variants stay in the library
  const drafts = await j<unknown[]>(`/api/v1/voice-editor/drafts?voice_id=${encodeURIComponent(vid)}`);
  expect(drafts.length).toBeGreaterThanOrEqual(4);
});

test('(b) imported set-B voice → change temperature → listen → save v2 → roll back to v1', async ({ page }) => {
  test.setTimeout(90_000);
  const lib = await j<{ shared: Array<{ id: string; name: string; origin: string; set?: string; params: { temperature?: number; seed?: number } }> }>('/api/v1/voice-editor/voices');
  const b = lib.shared.find((c) => c.origin === 'imported' && /F1_myagkij/.test(c.name))!;
  expect(b, 'set B voice imported').toBeTruthy();
  await page.goto(`/voices?project=${pid}`);
  await page.getByTestId(`vcard-open-${b.id}`).click();
  await expect(page.getByTestId('ve-anchor')).toBeVisible(); // opens with its own anchor
  await expect(page.getByTestId('ve-seed')).toHaveValue('58'); // and its confirmed seed (D5)
  const t0 = await page.getByTestId('ve-temperature-val').textContent();
  await page.getByTestId('ve-temperature').fill('0.45');
  await expect(page.getByTestId('ve-temperature-val')).toHaveText('0.45');
  await page.getByTestId('ve-n').selectOption('1');
  await page.getByTestId('ve-generate').click();
  await expect(page.getByTestId('paid-confirm')).toBeVisible();
  await page.getByTestId('paid-confirm-ok').click();
  await expect(page.getByTestId('draft-0')).toBeVisible({ timeout: 30_000 });
  await page.getByTestId('draft-play-0').click();
  await expect(page.getByTestId('draft-play-0')).toHaveAttribute('data-playing', 'true');
  await page.getByTestId('ve-save').click();
  await expect(page.getByTestId('ve-version-2')).toBeVisible();
  await expect(page.getByTestId('ve-msg')).toContainText('v2');
  await page.getByTestId('ve-rollback-1').click();
  await expect(page.getByTestId('ve-msg')).toContainText('v1');
  await expect(page.getByTestId('ve-temperature-val')).toHaveText(t0 ?? '');
  await expect(page.getByTestId('ve-anchor')).toBeVisible();
});

test('batch: 2 voices × 2 phrases × seed range — one total, one confirm, progress, drafts kept, manual delete', async ({ page }) => {
  test.setTimeout(120_000);
  const lib = await j<{ shared: Array<{ id: string; name: string; origin: string }> }>('/api/v1/voice-editor/voices');
  const imp = lib.shared.filter((c) => c.origin === 'imported').slice(0, 2);
  await page.goto(`/voices?project=${pid}`);
  await page.getByTestId('vlibs-batch').click();
  await page.getByTestId(`batch-voice-${imp[0].id}`).check();
  await page.getByTestId(`batch-voice-${imp[1].id}`).check();
  await page.getByTestId('batch-phrases').fill('Да.\nНу что ты стоишь? Заходи.');
  await page.getByTestId('batch-mode-range').click();
  await page.getByTestId('batch-seed-from').fill('10');
  await page.getByTestId('batch-seed-to').fill('12');
  await page.getByTestId('batch-label').fill('Ночной пакет');
  await expect(page.getByTestId('batch-total')).toContainText('12 заданий');
  await page.getByTestId('batch-run').click();
  await expect(page.getByTestId('paid-confirm-jobs')).toContainText('12 заданий');
  await page.getByTestId('paid-confirm-ok').click();
  await expect(page.getByTestId('vlibs-drafts')).toBeVisible();
  await expect(page.getByTestId('draft-11')).toBeVisible({ timeout: 60_000 });
  // filter by batch, then by voice
  const bid = await page.getByTestId('vlibs-draft-batch').inputValue();
  expect(bid).not.toBe('all');
  await page.getByTestId('vlibs-draft-voice').selectOption(imp[0].id);
  await expect(page.getByTestId('draft-5')).toBeVisible();
  await expect(page.getByTestId('draft-6')).toHaveCount(0);
  await page.getByTestId('vlibs-draft-voice').selectOption('all');
  // pick one as a new voice; the rest stay
  await page.getByTestId('draft-save-voice-0').click();
  await expect(page.getByTestId('vlibs-msg')).toContainText('сохранён как голос');
  await expect(page.getByTestId('draft-picked-0')).toBeVisible();
  expect((await j<unknown[]>(`/api/v1/voice-editor/drafts?batch_id=${bid}`)).length).toBe(12);
  // manual delete only: «Удалить невыбранные» keeps the picked one
  page.once('dialog', (d) => void d.accept());
  await page.getByTestId('vlibs-drafts-del-unpicked').click();
  await expect.poll(async () => (await j<unknown[]>(`/api/v1/voice-editor/drafts?batch_id=${bid}`)).length).toBe(1);
});
