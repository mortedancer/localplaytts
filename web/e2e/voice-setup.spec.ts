import { test, expect, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { API } from './ids';

// pc-run-fixes-6: Yuzi's review §4 — «Персонаж → Голос → Прослушать → Озвучить сцену» on the mock
// backend, in ≤10 user actions after the text is parsed, plus blockers 1 (preview before any line)
// and 2 (garble is visible). Servers are started by the runner (mock TTS, mock xAI).

const H = { 'Content-Type': 'application/json' };

async function j<T = any>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  const t = await r.text();
  if (!r.ok) throw new Error(`${r.status} ${p}: ${t}`);
  return (t ? JSON.parse(t) : undefined) as T;
}

const KITCHEN = `Сцена 1. Кухня
Анна: Доброе утро. Чайник уже вскипел?
Борис: Вскипел. Садись, пока горячий.
Вера: А мне никто не налил, как всегда.
Анна: Вера, не начинай с утра.
Борис: Тише, все ещё спят.
Вера: Ладно. Давайте хоть позавтракаем спокойно.
`;

let dir = '';
let play = '';
let ref = '';

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pc6-voice-setup-'));
  play = path.join(dir, 'kitchen.txt');
  fs.writeFileSync(play, KITCHEN, 'utf8');
  ref = path.join(dir, 'boris_ref.wav');
  execFileSync('ffmpeg', ['-y', '-f', 'lavfi', '-i', 'sine=frequency=180:duration=6', '-af', 'volume=-14dB', '-ac', '1', '-ar', '24000', ref], { stdio: 'ignore' });
  const st = await j<any>('/api/v1/queue/state');
  if (st.paused) await j('/api/v1/queue/resume', { method: 'POST' });
});

test.afterAll(() => {
  if (dir) fs.rmSync(dir, { recursive: true, force: true });
});

async function importKitchen(page: Page, name: string) {
  await page.goto('/import');
  await page.getByTestId('import-name').fill(name);
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-file').setInputFiles(play);
  await expect(page.getByTestId('preview-characters').locator('.tag')).toHaveCount(3);
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-next').click();
}

test('§4: персонаж → голос → прослушать → озвучить сцену in ≤10 actions', async ({ page }) => {
  test.setTimeout(180_000);
  // Text parse (import wizard, unchanged) — not part of the §4 count.
  await importKitchen(page, 'Кухня §4');
  // Blocker 1 in the wizard: every character already has a suggested ready-made voice that can be heard.
  await expect(page.getByTestId('wiz-0-speaker')).not.toHaveValue('');
  await page.getByTestId('wiz-0-preview').click();
  await expect(page.getByTestId('wiz-0-preview-audio')).toHaveAttribute('src', /\/tts\/preview\//);
  await page.getByTestId('import-create-voices').click();
  await page.waitForURL(/\/project\/[^/]+\/voices$/);
  const pid = page.url().split('/project/')[1].split('/')[0];

  let actions = 0;
  const act = async (fn: () => Promise<unknown>) => { actions += 1; await fn(); };

  // Screen 1 «Персонажи»: the parsed three are already there.
  await expect(page.getByTestId('vs-screen-characters')).toBeVisible();
  for (const [i, n] of ['Анна', 'Борис', 'Вера'].entries()) await expect(page.getByTestId(`vs-name-${i}`)).toHaveValue(n);
  await act(() => page.getByTestId('vs-next').click());

  // Screen 2 «Голос»: Анна keeps the suggested ready-made voice, Борис is cloned from a recording,
  // Вера is described in words.
  await expect(page.getByTestId('vs-screen-voice')).toBeVisible();
  await expect(page.getByTestId('vs-0-mode-custom_voice')).toHaveAttribute('aria-checked', 'true');
  await act(() => page.getByTestId('vs-1-mode-clone').click());
  await act(() => page.getByTestId('vs-1-ref-file').setInputFiles(ref));
  await expect(page.getByTestId('vs-1-ref-name')).toContainText('boris_ref.wav', { timeout: 15_000 });
  await act(() => page.getByTestId('vs-2-mode-voice_design').click());
  await act(() => page.getByTestId('vs-2-desc').fill('Молодой звонкий женский голос, говорит быстро и с иронией.'));
  await act(() => page.getByTestId('vs-next').click());

  // Screen 3 «Прослушать»: one button plays the same phrase in all three voices.
  await expect(page.getByTestId('vs-screen-listen')).toBeVisible();
  await expect(page.getByTestId('vs-summary-1')).toContainText('Voice from a sample');
  await expect(page.getByTestId('vs-summary-2')).toContainText('Voice from a description');
  await act(() => page.getByTestId('vs-listen-all').click());
  for (const i of [0, 1, 2]) await expect(page.getByTestId(`vs-listen-audio-${i}`)).toHaveAttribute('src', /\/tts\/preview\//);
  await expect(page.getByTestId('vs-not-listened')).toHaveCount(0);
  await expect(page.getByTestId('vs-no-voice')).toHaveCount(0);
  await act(() => page.getByTestId('vs-next').click());

  // Screen 4 «Озвучить сцену»: one main button and a plain progress line.
  await act(() => page.getByTestId('vs-run').click());
  await expect(page.getByTestId('vs-progress-text')).toHaveText('Done 6 of 6', { timeout: 60_000 });
  expect(actions).toBeLessThanOrEqual(10);
  test.info().annotations.push({ type: 'actions', description: String(actions) });

  // The voices really landed in the profiles and every line has audio.
  const chars = await j<any[]>(`/api/v1/projects/${pid}/characters`);
  const by = (n: string) => chars.find((c) => c.name === n)!.voice_profile;
  expect(by('Анна').mode).toBe('custom_voice');
  expect(by('Анна').qwen_speaker).toBeTruthy();
  expect(by('Борис').mode).toBe('clone');
  expect(by('Борис').reference_audio_path).toBeTruthy();
  expect(by('Вера').mode).toBe('voice_design');
  const lines = await j<any[]>(`/api/v1/projects/${pid}/lines`);
  expect(lines).toHaveLength(6);
  expect(lines.every((l) => l.status === 'ready' && l.audio_path)).toBe(true);

  await page.getByTestId('vs-open-timeline').click();
  await page.waitForURL(new RegExp(`/project/${pid}/timeline`));
});

test('a character without a voice is blocked, not voiced silently by the first speaker', async ({ page }) => {
  await importKitchen(page, 'Кухня без голоса');
  await page.getByTestId('import-create-voices').click();
  await page.waitForURL(/\/voices$/);
  const pid = page.url().split('/project/')[1].split('/')[0];
  await page.getByTestId('vs-next').click();
  await page.getByTestId('vs-2-mode-voice_design').click(); // no description
  await page.getByTestId('vs-next').click();
  await expect(page.getByTestId('vs-no-voice')).toContainText('Вера (no voice description)');
  await page.getByTestId('vs-next').click();
  await page.getByTestId('vs-run').click();
  await expect(page.getByTestId('vs-missing')).toContainText('Вера — There is no voice description');
  const lines = await j<any[]>(`/api/v1/projects/${pid}/lines`);
  expect(lines.every((l) => l.status === 'draft')).toBe(true);
});

test('blocker 1 in the profile: hear all three modes before any line; name opens the profile; «Добавить персонажа»', async ({ page }) => {
  await importKitchen(page, 'Кухня профиль');
  await page.getByTestId('import-create').click();
  await page.waitForURL(/\/project\/[^/]+$/);
  const pid = page.url().split('/project/')[1].split('/')[0];
  await page.goto(`/project/${pid}`);
  await page.getByTestId('char-open-Борис').click();
  await page.waitForURL(/\/character\//);
  // ready-made
  await page.getByTestId('mode-custom_voice').click();
  await page.getByTestId('char-speaker').selectOption('Ryan');
  await page.getByTestId('char-preview').click();
  await expect(page.getByTestId('char-preview-audio')).toHaveAttribute('src', /\/tts\/preview\//);
  // description
  await page.getByTestId('mode-voice_design').click();
  await expect(page.getByTestId('char-preview')).toBeDisabled();
  await page.getByTestId('char-desc').fill('Низкий спокойный мужской голос.');
  await page.getByTestId('char-preview').click();
  await expect(page.getByTestId('char-preview-audio')).toHaveAttribute('src', /\/tts\/preview\/p-/);
  // clone: the upload is only here, and listening uses the uploaded file
  await page.getByTestId('mode-clone').click();
  await page.getByTestId('char-ref-file').setInputFiles(ref);
  await expect(page.getByTestId('char-ref-path')).toContainText('boris_ref.wav', { timeout: 15_000 });
  await page.getByTestId('char-preview').click();
  await expect(page.getByTestId('char-preview-error')).toHaveCount(0);
  await expect(page.getByTestId('char-preview-audio')).toHaveAttribute('src', /\/tts\/preview\/p-/);
  const lines = await j<any[]>(`/api/v1/projects/${pid}/lines`);
  expect(lines.every((l) => !l.audio_path)).toBe(true);

  await page.getByTestId('char-back-project').click();
  await page.waitForURL(new RegExp(`/project/${pid}$`));
  page.once('dialog', (d) => void d.accept('Дед Мороз'));
  await page.getByTestId('char-add').click();
  await page.waitForURL(/\/character\//);
  const chars = await j<any[]>(`/api/v1/projects/${pid}/characters`);
  expect(chars.map((c) => c.name)).toContain('Дед Мороз');
});

test('blocker 2: a garbled line has a badge and a filter; the detector-off notice is visible', async ({ page }) => {
  const settings = await j<any>('/api/v1/settings');
  const was = settings.tts_garble_check_enabled;
  await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ tts_garble_check_enabled: false }) });
  try {
    const demo = await j<any>('/api/v1/demo/cherry-orchard', { method: 'POST' });
    const lines = await j<any[]>(`/api/v1/projects/${demo.id}/lines`);
    const bad = lines[1];
    await j(`/api/v1/projects/${demo.id}/lines/${bad.id}`, {
      method: 'PATCH', headers: H,
      body: JSON.stringify({ status: 'error', params: { tts_error: 'not recognized (similarity 0.21)', tts_check: [{ ok: false, reason: 'каша' }] } }),
    });
    await page.goto(`/project/${demo.id}`);
    await expect(page.getByTestId('garble-off-notice')).toBeVisible();
    await expect(page.getByTestId(`line-garble-${bad.id}`)).toHaveText(/reject\?/);
    await page.getByTestId('filter-garble').click();
    await expect(page.locator('[data-testid^="editor-line-"][data-character]')).toHaveCount(1);
    await expect(page.getByTestId(`editor-line-${bad.id}`)).toBeVisible();
  } finally {
    await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ tts_garble_check_enabled: was ?? false }) });
  }
});

test('voices library: «Назначить» starts empty and copies the clone recording; a recording can be attached to an existing character', async ({ page }) => {
  const projects = await j<any>('/api/v1/projects');
  const list: any[] = Array.isArray(projects) ? projects : projects.items;
  const kitchen = list.find((p) => p.name === 'Кухня §4');
  expect(kitchen, 'runs after the §4 test').toBeTruthy();
  const boris = (await j<any[]>(`/api/v1/projects/${kitchen.id}/characters`)).find((c) => c.name === 'Борис');
  const demo = await j<any>('/api/v1/demo/cherry-orchard', { method: 'POST' });
  const demoChars = await j<any[]>(`/api/v1/projects/${demo.id}/characters`);
  const [first, second] = demoChars;

  await page.goto('/voices');
  const vid = `clone:${kitchen.id}:${boris.id}`;
  await page.getByTestId(`voice-play-${vid}`).click();
  await expect(page.getByTestId(`voice-preview-${vid}`)).toBeVisible();
  await page.getByTestId(`voice-assign-${vid}`).click();
  await page.getByTestId('assign-project').selectOption(demo.id);
  await expect(page.getByTestId('assign-character')).toHaveValue('');
  await expect(page.getByTestId('assign-confirm')).toBeDisabled();
  await expect(page.getByTestId('assign-will-write')).toContainText('Voice from a sample');
  await page.getByTestId('assign-character').selectOption(first.id);
  await page.getByTestId('assign-confirm').click();
  await expect(page.getByTestId('assign-dialog')).toHaveCount(0);
  const got = (await j<any[]>(`/api/v1/projects/${demo.id}/characters`)).find((c) => c.id === first.id).voice_profile;
  expect(got.mode).toBe('clone');
  expect(got.reference_audio_path).toBe(`audio/reference/${first.id}.wav`);
  expect(got.reference_filename).toBe('boris_ref.wav');

  // §11 #9: attach to an existing character
  await page.getByTestId('clone-project').selectOption(demo.id);
  await page.getByTestId('clone-file').setInputFiles(ref);
  await page.getByTestId('clone-target').selectOption(second.id);
  await expect(page.getByTestId('clone-name')).toHaveCount(0);
  await page.getByTestId('clone-save').click();
  await expect(page.getByTestId('clone-msg')).toContainText(`The recording was attached to character “${second.name}”`);
  const vp2 = (await j<any[]>(`/api/v1/projects/${demo.id}/characters`)).find((c) => c.id === second.id).voice_profile;
  expect(vp2.mode).toBe('clone');
  expect(vp2.reference_audio_path).toBeTruthy();
  expect((await j<any[]>(`/api/v1/projects/${demo.id}/characters`)).length).toBe(demoChars.length);
});
