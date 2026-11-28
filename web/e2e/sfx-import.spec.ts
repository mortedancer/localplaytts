/**
 * pc-run-fixes-7 (maintainer 20:29): «Импорт SFX-разметки» on the timeline — the «До утра» scene-1 cue
 * sheet (fixture copy, file paths moved away so the run is hermetic): 28 cues on SFX / atmosphere
 * tracks, labelled placeholders, a file put on a placeholder, a cue that follows its line, 390 px.
 */
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { API } from './ids';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SHEET = path.join(ROOT, 'tests', 'fixtures', 'sfx', 'do_utra_sfx_cues_scene1.json');
const PLAY = path.join(ROOT, 'tests', 'fixtures', 'do_utra_LocalPlayTTS.txt');
const H = { 'Content-Type': 'application/json' };
async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}
type Clip = { id: string; start_time: number; duration: number; line_id: string | null; audio_path: string | null; meta: Record<string, any> };

function wav(seconds: number, freq = 440): Buffer {
  const sr = 24000, n = Math.round(sr * seconds);
  const b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(sr, 24); b.writeUInt32LE(sr * 2, 28);
  b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(9000 * Math.sin((2 * Math.PI * freq * i) / sr)), 44 + i * 2);
  return b;
}

let pid = '';
let sheetPath = '';
test.beforeAll(async () => {
  test.setTimeout(180_000);
  const sheet = JSON.parse(fs.readFileSync(SHEET, 'utf-8'));
  for (const c of sheet.cues) if (c.file) c.file = '/nonexistent-e2e-sfx/' + path.basename(c.file);
  sheetPath = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'sfx-')), 'sfx_cues_scene1.json');
  fs.writeFileSync(sheetPath, JSON.stringify(sheet));
  pid = (await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `SFX ${Date.now() % 100000}` }) })).id;
  const fd = new FormData();
  fd.set('text', fs.readFileSync(PLAY, 'utf-8').split('\n').slice(0, 125).join('\n') + '\n');
  fd.set('fmt', 'txt');
  await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  await j(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [] }) });
  await expect.poll(async () => (await j<Array<{ status: string; character_id: string | null }>>(`/api/v1/projects/${pid}/lines`))
    .filter((l) => l.character_id).every((l) => l.status === 'ready'), { timeout: 150_000, intervals: [1000] }).toBe(true);
});

const cues = async () => Object.fromEntries((await j<Clip[]>(`/api/v1/projects/${pid}/clips`)).filter((c) => c.meta?.cue_id).map((c) => [c.meta.cue_id, c])) as Record<string, Clip>;

test('import the cue sheet, placeholders, put a file, a cue follows its line', async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto(`/project/${pid}/timeline`);
  await page.getByTestId('add-track').click();
  await page.getByTestId('sfx-import-open').click();
  await page.getByTestId('sfx-import-file').setInputFiles(sheetPath);
  await page.getByTestId('sfx-import-submit').click();
  await expect(page.getByTestId('sfx-import-result')).toContainText('Markers: 28');
  await expect(page.getByTestId('sfx-import-result')).toContainText('placeholders: 28');
  await expect(page.getByTestId('sfx-import-missing')).toContainText('BED-01');
  await expect(page.getByTestId('sfx-import-unresolved')).toHaveCount(0);
  await page.getByTestId('sfx-import-close').click();
  await expect(page.locator('.clip[data-cue-id]')).toHaveCount(28);
  await expect(page.locator('.clip[data-cue-id="S01"]')).toHaveAttribute('data-placeholder', '1');
  await expect(page.locator('.clip[data-cue-id="BED-01"]')).toHaveAttribute('data-loop', '1');
  await expect(page.getByTestId('cue-placeholder-S01')).toBeVisible();

  // inspector: anchor, licence, put a file on the placeholder
  await page.locator('.clip[data-cue-id="S07"]').click();
  await expect(page.getByTestId('cue-anchor')).toContainText('Тебе какая разница');
  await expect(page.getByTestId('cue-anchor')).toContainText('+0.30 s');
  await page.locator('.clip[data-cue-id="BED-01"]').click();
  await expect(page.getByTestId('cue-duck')).toContainText('-9');
  await expect(page.getByTestId('cue-license')).toContainText('CC BY 4.0');
  await expect(page.getByTestId('cue-credits')).toContainText('klankbeeld');
  await page.locator('.clip[data-cue-id="S01"]').click();
  await expect(page.getByTestId('cue-placeholder-note')).toBeVisible();
  await page.getByTestId('cue-file-input').setInputFiles({ name: 'zip.wav', mimeType: 'audio/wav', buffer: wav(0.45) });
  await expect(page.locator('.clip[data-cue-id="S01"]')).not.toHaveAttribute('data-placeholder', '1');
  await expect.poll(async () => (await cues()).S01.audio_path).toBeTruthy();

  // the anchor line nudged +1 s → S07 follows (server re-anchors, timeline reloads)
  const before = await cues();
  const lineClip = (await j<Clip[]>(`/api/v1/projects/${pid}/clips`)).find((c) => c.line_id === before.S07.meta.anchor.line_id)!;
  await page.locator(`.clip[data-clip-id="${lineClip.id}"]`).click();
  await expect(page.getByTestId('bulk-count')).toHaveText('Selected: 1');
  await page.getByTestId('bulk-nudge-step').selectOption('1');
  await page.getByTestId('bulk-nudge-right').click();
  await expect.poll(async () => +((await cues()).S07.start_time - before.S07.start_time).toFixed(3)).toBe(1);
  await expect.poll(async () => Number(await page.locator('.clip[data-cue-id="S07"]').getAttribute('data-start')).toFixed(3))
    .toBe((before.S07.start_time + 1).toFixed(3));
  await page.getByTestId('undo-btn').click();
  await expect.poll(async () => +((await cues()).S07.start_time - before.S07.start_time).toFixed(3)).toBe(0);
});

test('390 px: import dialog and a placeholder fit', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/project/${pid}/timeline`);
  await page.getByTestId('add-track').click();
  await page.getByTestId('sfx-import-open').click();
  const dlg = page.getByTestId('sfx-import');
  await expect(dlg).toBeVisible();
  const bb = (await dlg.boundingBox())!;
  expect(bb.x).toBeGreaterThanOrEqual(0);
  expect(bb.x + bb.width).toBeLessThanOrEqual(391);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
});
