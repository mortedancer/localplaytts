/**
 * pc-run-fixes — «До утра» (manual markup) СЦЕНА 1 as the import + synthesis scenario,
 * and the editor row ▶ → right mini-player time tracking (fix #7).
 * Mock TTS, xAI transport mock/replay only (no live calls). Box ports: API 4960, web 4961.
 */
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolveE2EPython } from './e2e-python';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const API = process.env.E2E_API_URL || 'http://127.0.0.1:4960';
const DATA = process.env.E2E_DATA_DIR || '';
const PY = resolveE2EPython();
const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const HELPER = path.join(HERE, 'helpers', 'drama_e2e.py');
// Lines 1–125 of tests/fixtures/do_utra_LocalPlayTTS.txt (title, АКТ I, СЦЕНА 1), verbatim.
const SCENE1 = path.join(HERE, 'fixtures', 'do_utra_scene1.txt');
const H = { 'Content-Type': 'application/json' };

async function j<T = any>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url.startsWith('http') ? url : API + url, init);
  const text = await res.text();
  if (!res.ok) throw new Error(`${res.status} ${url} ${text.slice(0, 300)}`);
  return (text ? JSON.parse(text) : {}) as T;
}

function py<T = any>(...args: string[]): T {
  const out = execFileSync(PY, [HELPER, ...args], {
    env: { ...process.env, PYTHONPATH: path.join(REPO, 'src') },
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  return JSON.parse(out) as T;
}

function clock(text: string): number {
  const m = text.trim().match(/(\d+):(\d+)\.(\d+)/);
  return m ? Number(m[1]) * 60 + Number(m[2]) + Number(`0.${m[3]}`) : 0;
}

test.describe.configure({ mode: 'serial' });
let pid = '';

test('«До утра» СЦЕНА 1: import → mock synthesis → TTS text has no names, directions or tags', async ({ page }) => {
  test.setTimeout(240_000);
  expect(DATA, 'E2E_DATA_DIR must point to the API data dir').not.toBe('');
  const st = await j<any>('/api/v1/queue/state');
  if (st.paused) await j('/api/v1/queue/resume', { method: 'POST' });

  await page.goto('/import');
  await page.getByTestId('import-name').fill('До утра — сцена 1 (e2e)');
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-file').setInputFiles(SCENE1);
  await expect(page.getByTestId('preview-characters').locator('.tag')).toHaveCount(2);
  for (const n of ['КИРА', 'ФЁДОР']) await expect(page.getByTestId('preview-characters')).toContainText(n);
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-create').click();
  await page.waitForURL(/\/project\/[^/?]+$/);
  pid = page.url().split('/project/')[1].split(/[/?]/)[0];

  const lines = await j<any[]>(`/api/v1/projects/${pid}/lines`);
  const dialogue = lines.filter((l) => l.line_type === 'dialogue');
  expect(dialogue).toHaveLength(94);
  expect(lines.filter((l) => l.line_type === 'stage_direction')).toHaveLength(24);
  const chars = await j<any[]>(`/api/v1/projects/${pid}/characters`);
  expect(chars.map((c) => c.name).sort()).toEqual(['КИРА', 'ФЁДОР']);
  // «КИРА (внутренний голос).» — the parenthetical is a direction, kept losslessly, not in the name.
  expect(dialogue.filter((l) => l.params?.cue_remark === 'внутренний голос').length).toBeGreaterThanOrEqual(1);

  const job = await j<any>(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) });
  await expect.poll(async () => (await j<any>(`/api/v1/jobs/${job.id}`)).status, { timeout: 180_000 }).toBe('done');

  const res = py<{ lines: any[]; characters: string[] }>('tts-plans', DATA, pid);
  let voiced = 0;
  for (const l of res.lines) {
    const t: string = l.tts_text || '';
    if (l.line_type !== 'dialogue') {
      expect(l.audio_path, `not voiced: ${l.original_text}`).toBeFalsy();
      continue;
    }
    expect(l.status, l.original_text).toBe('ready');
    voiced++;
    expect(t, `cue in TTS text: ${t}`).not.toMatch(/^\s*(КИРА|ФЁДОР)\s*[.(:]/);
    expect(t, `direction in TTS text: ${t}`).not.toMatch(/\(|\)|ЗВУК/);
    expect(t, `markup in TTS text: ${t}`).not.toMatch(/[\[\]<>]|instruct:/);
  }
  expect(voiced).toBe(94);
  // ФЁДОР's vocative «Кира.» stays spoken (only the speaker's own cue is stripped).
  const voc = res.lines.find((l) => l.character === 'ФЁДОР' && /^\s*(\[[^\]]*\]\s*)*Кира\./.test(l.original_text || ''));
  if (voc) expect(voc.tts_text).toMatch(/^Кира/);
});

test('editor row ▶ plays the line in the right mini-player and its time follows (fix #7)', async ({ page }) => {
  test.setTimeout(120_000);
  expect(pid).not.toBe('');
  const lines = await j<any[]>(`/api/v1/projects/${pid}/lines`);
  const scenes = await j<any[]>(`/api/v1/projects/${pid}/scenes`);
  const first = lines
    .filter((l) => l.line_type === 'dialogue' && l.audio_path && l.scene_id === scenes[0].id)
    .sort((a, b) => a.order - b.order)
    .find((l) => (l.params?.duration_sec ?? 0) >= 1.2) ?? lines.find((l) => l.audio_path);
  await page.goto(`/project/${pid}`);
  const play = page.getByTestId(`line-play-${first.id}`);
  await expect(play).toBeEnabled();
  await play.click();
  await expect(play).toHaveAttribute('data-playing', 'true');
  await expect(page.getByTestId('line-mini-player-play')).toHaveAttribute('title', 'Пауза');
  const time = page.getByTestId('line-mini-player-time');
  const t0 = clock(await time.innerText());
  await expect.poll(async () => clock(await time.innerText()), { timeout: 10_000 }).toBeGreaterThan(Math.max(0.3, t0));
  const total = clock((await time.innerText()).split('/')[1] || '');
  expect(total).toBeGreaterThan(0.5);
  // ▶ again pauses; the position stops moving.
  await play.click();
  await expect(play).toHaveAttribute('data-playing', 'false');
  const tPaused = clock(await time.innerText());
  await page.waitForTimeout(600);
  expect(Math.abs(clock(await time.innerText()) - tPaused)).toBeLessThan(0.05);
});
