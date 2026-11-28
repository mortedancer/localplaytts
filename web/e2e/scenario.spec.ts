/**
 * ui-integration — end-to-end scenario S1–S7 on the mock backend (05_integration_e2e.md, steps 1–8).
 * Backend: LOCALPLAYTTS_TTS_BACKEND=mock, LOCALPLAYTTS_XAI_TRANSPORT=mock (+ LOCALPLAYTTS_XAI_REPLAY_PATH for
 * the finding-#10 case), separate data dir. API 4950, web 4951 (playwright.integration.config.ts).
 * No live xAI / paid calls: the transport is the deterministic mock or the recorded fixture.
 */
import { test, expect, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolveE2EPython } from './e2e-python';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const API = process.env.E2E_API_URL || 'http://127.0.0.1:4950';
const DATA = process.env.E2E_DATA_DIR || '';
const PY = resolveE2EPython();
const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const HELPER = path.join(HERE, 'helpers', 'drama_e2e.py');
const PLAY = path.join(HERE, 'fixtures', 'play.txt');
const VISHNEVY = path.join(REPO, 'tests', 'fixtures', 'source_vishnevy_sad_fragment.txt');
const H = { 'Content-Type': 'application/json' };
const UUID = /^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$|^[0-9a-f]{32}$/i;

type Clip = { id: string; start_time: number; duration: number; line_id: string | null; audio_path: string | null; volume: number; fade_in_ms: number; name?: string };
type Line = { id: string; original_text: string; marked_text: string | null; markup_source: string; audio_path: string | null; status: string; scene_id: string; character_id: string | null; line_type: string };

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

async function voiceClipsInOrder(pid: string): Promise<Clip[]> {
  const tracks = await j<any[]>(`/api/v1/projects/${pid}/tracks`);
  const lines = await j<Line[]>(`/api/v1/projects/${pid}/lines`);
  const scenes = await j<any[]>(`/api/v1/projects/${pid}/scenes`);
  const sceneOrder = new Map<string, number>(scenes.map((s: any, i: number) => [s.id, s.order ?? i]));
  const lineOrder = new Map<string, number>();
  lines
    .slice()
    .sort((a: any, b: any) => (sceneOrder.get(a.scene_id) ?? 0) - (sceneOrder.get(b.scene_id) ?? 0) || (a.order ?? 0) - (b.order ?? 0))
    .forEach((l, i) => lineOrder.set(l.id, i));
  const out: Clip[] = [];
  for (const t of tracks) if (t.type === 'voice') for (const c of t.clips || []) out.push(c);
  out.sort((a, b) => (lineOrder.get(a.line_id || '') ?? 1e9) - (lineOrder.get(b.line_id || '') ?? 1e9));
  return out;
}

async function setRange(page: Page, testId: string, value: string) {
  await page.getByTestId(testId).evaluate((el: HTMLInputElement, v: string) => {
    const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
    desc?.set?.call(el, v);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }, value);
}

/** Taps the master bus (the only node wired to ctx.destination) into 10 ms mean-square blocks. Test-only. */
const TAP_SCRIPT = `(() => {
  const BLOCK_S = 0.01;
  const tap = { on: false, sr: 0, msL: [], msR: [], accL: 0, accR: 0, n: 0 };
  window.__tap = tap;
  const orig = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (dest, ...rest) {
    if (typeof AudioDestinationNode !== 'undefined' && dest instanceof AudioDestinationNode && !this.__tapped) {
      this.__tapped = true;
      const ctx = this.context;
      tap.sr = ctx.sampleRate;
      const sp = ctx.createScriptProcessor(2048, 2, 2);
      const per = Math.max(1, Math.round(ctx.sampleRate * BLOCK_S));
      sp.onaudioprocess = (e) => {
        const L = e.inputBuffer.getChannelData(0);
        const R = e.inputBuffer.numberOfChannels > 1 ? e.inputBuffer.getChannelData(1) : L;
        for (let c = 0; c < e.outputBuffer.numberOfChannels; c++) e.outputBuffer.getChannelData(c).fill(0);
        if (!tap.on) return;
        for (let i = 0; i < L.length; i++) {
          tap.accL += L[i] * L[i]; tap.accR += R[i] * R[i]; tap.n++;
          if (tap.n === per) { tap.msL.push(tap.accL / per); tap.msR.push(tap.accR / per); tap.accL = 0; tap.accR = 0; tap.n = 0; }
        }
      };
      orig.call(this, sp);
      orig.call(sp, ctx.destination);
    }
    return orig.call(this, dest, ...rest);
  };
})();`;

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  expect(DATA, 'E2E_DATA_DIR must point to the API data dir').not.toBe('');
  await j('/api/v1/settings', {
    method: 'PATCH', headers: H,
    body: JSON.stringify({ xai_enabled: true, xai_confirm_threshold_usd: 10, xai_confirm_threshold_tokens: 10_000_000, xai_expand_split_long_lines: false }),
  });
  const st = await j<any>('/api/v1/queue/state');
  if (st.paused) await j('/api/v1/queue/resume', { method: 'POST' });
});

test('S1–S7: import → xAI → voices → queue → timeline → play → edits → export', async ({ page }) => {
  test.setTimeout(300_000);
  await page.addInitScript(TAP_SCRIPT);
  await page.setViewportSize({ width: 1280, height: 800 });
  let pid = '';

  await test.step('1. import play.txt: 3 characters, 2 scenes, 8 lines', async () => {
    await page.goto('/import');
    await page.getByTestId('import-name').fill('Сквозной тест');
    await page.getByTestId('import-next').click();
    await page.getByTestId('import-file').setInputFiles(PLAY);
    await expect(page.getByTestId('preview-characters').locator('.tag')).toHaveCount(3);
    for (const n of ['Анна', 'Борис', 'Вера']) await expect(page.getByTestId('preview-characters')).toContainText(n);
    await expect(page.getByTestId('parse-preview')).toContainText('Всего сцен: 2');
    await expect(page.getByTestId('parse-preview')).toContainText('реплик: 8');
  });

  await test.step('2. xAI autoformat: price dialog → confirm → Diff → accept all → markup_source=xai', async () => {
    await page.getByTestId('import-next').click();
    await page.getByLabel(/Автоформатирование через xAI/).click();
    await page.getByTestId('import-next').click();
    await page.getByTestId('import-create').click();
    await expect(page.getByTestId('xai-confirm-dialog')).toBeVisible();
    await expect(page.getByTestId('xai-est-cost')).toBeVisible();
    await expect(page.getByTestId('xai-est-cost')).toContainText('$');
    await page.getByTestId('xai-confirm-submit').click();
    await page.waitForURL(/\/project\/[^/]+\/diff\?request=/);
    pid = page.url().split('/project/')[1].split('/')[0];
    await expect(page.locator('.diff-table tr').first()).toBeVisible();
    await page.getByRole('button', { name: 'Принять всё' }).click();
    await expect(page.getByTestId('diff-done')).toBeVisible();
    const lines = await j<Line[]>(`/api/v1/projects/${pid}/lines`);
    expect(lines).toHaveLength(8); // long-line split is behind a flag that is OFF by default
    expect(lines.every((l) => l.markup_source === 'xai')).toBe(true);
    expect(Math.max(...lines.map((l) => l.original_text.length))).toBeGreaterThan(400);
    await page.goto(`/project/${pid}`);
    await expect(page.locator('[data-testid^="editor-line-"][data-character]')).not.toHaveCount(0);
  });

  const chars = async () => j<any[]>(`/api/v1/projects/${pid}/characters`);

  await test.step('3. character profiles: CustomVoice speaker for Анна, clone + reference for Борис', async () => {
    const list = await chars();
    const anna = list.find((c) => c.name === 'Анна');
    const boris = list.find((c) => c.name === 'Борис');
    expect(anna && boris).toBeTruthy();
    await page.goto(`/project/${pid}/character/${anna.id}`);
    await page.getByTestId('mode-custom_voice').click();
    await page.getByTestId('char-speaker').selectOption('Vivian'); // pc-run-fixes-6: a list of ready-made voices
    await page.getByTestId('save-profile').click();
    await expect.poll(async () => (await chars()).find((c) => c.id === anna.id)?.voice_profile?.qwen_speaker).toBe('Vivian');

    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'scenario-ref-'));
    const wav = path.join(dir, 'boris_ref5s.wav');
    execFileSync('ffmpeg', ['-y', '-f', 'lavfi', '-i', 'sine=frequency=220:duration=5', '-ac', '1', '-ar', '24000', wav], { stdio: 'ignore' });
    await page.goto(`/project/${pid}/character/${boris.id}`);
    await page.getByTestId('mode-clone').click();
    await page.getByTestId('char-ref-file').setInputFiles(wav);
    await expect(page.getByTestId('char-ref-path')).toBeVisible({ timeout: 15_000 });
    await page.getByTestId('char-ref-text').fill('Тихо, потому что все ещё спят.');
    await page.getByTestId('save-profile').click();
    await expect.poll(async () => {
      const vp = (await chars()).find((c) => c.id === boris.id)?.voice_profile || {};
      return [vp.mode || vp.voice_mode, Boolean(vp.reference_audio_path)].join(':');
    }).toBe('clone:true');
    // The reference mini-player is the real useClipPlayer.
    await expect(page.getByTestId('char-ref-player-play')).toBeEnabled({ timeout: 15_000 });
  });

  await test.step('4. «Запустить сборку» → queue: pause holds, resume → progress grows → all done', async () => {
    await page.goto('/queue');
    if (await page.getByTestId('queue-pause').count()) await page.getByTestId('queue-pause').click();
    await expect(page.getByTestId('queue-resume')).toBeVisible();

    const scenes = await j<Array<{ id: string }>>(`/api/v1/projects/${pid}/scenes`);
    expect(scenes).toHaveLength(2);
    await page.goto(`/project/${pid}`);
    for (const s of scenes) {
      await page.getByTestId(`scene-${s.id}`).first().click();
      const first = page.locator('[data-testid^="editor-line-"][data-character]').first();
      await first.click();
      await page.getByTestId('start-build').click();
      await page.waitForTimeout(300);
    }
    await page.goto('/queue');
    const rows = page.locator('[data-testid^="job-"][data-status]');
    await expect.poll(async () => rows.count()).toBeGreaterThanOrEqual(2);
    const ourJobs = async () => (await j<any[]>('/api/v1/jobs')).filter((x) => x.project_id === pid);
    await page.waitForTimeout(1200);
    const held = await ourJobs();
    expect(held.filter((x) => x.status === 'queued').length).toBeGreaterThanOrEqual(1);
    expect(held.every((x) => (x.done_count || 0) === 0)).toBe(true);

    const seen: number[] = [];
    await page.getByTestId('queue-resume').click();
    await expect(page.getByTestId('queue-pause')).toBeVisible();
    await expect.poll(async () => {
      const js = await ourJobs();
      seen.push(js.reduce((n, x) => n + (x.done_count || 0), 0));
      return js.every((x) => x.status === 'done');
    }, { timeout: 120_000, intervals: [100, 200, 300] }).toBe(true);
    for (let i = 1; i < seen.length; i++) expect(seen[i]).toBeGreaterThanOrEqual(seen[i - 1]);
    expect(seen[seen.length - 1]).toBeGreaterThan(seen[0]);
    await expect(page.locator('[data-testid^="job-"][data-status="done"]').first()).toBeVisible();
  });

  await test.step('5. timeline: one clip per voiced line, play order without overlaps, human names', async () => {
    const lines = await j<Line[]>(`/api/v1/projects/${pid}/lines`);
    const voiced = lines.filter((l) => l.audio_path);
    expect(voiced.length).toBe(8);
    const clips = await voiceClipsInOrder(pid);
    expect(clips.length).toBe(voiced.length);
    for (let i = 1; i < clips.length; i++) {
      expect(clips[i].start_time + 1e-3, `clip ${i} starts before previous ends`).toBeGreaterThanOrEqual(clips[i - 1].start_time + clips[i - 1].duration);
    }
    await page.goto(`/project/${pid}/timeline`, { waitUntil: 'networkidle' });
    await expect(page.getByTestId('timeline-scroll')).toBeVisible();
    await expect(page.locator('[data-testid^="clip-"][data-start]')).toHaveCount(clips.length);
    for (const c of clips) {
      const name = (await page.getByTestId(`clip-${c.id}`).locator('.cn').innerText()).trim();
      expect(name).not.toMatch(UUID);
      expect(name.length).toBeGreaterThan(3);
    }
    const sw = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    expect(sw[0]).toBeLessThanOrEqual(sw[1]);
  });

  await test.step('6. Play: position ≥ 1.5 s after 2 s, playhead moved, L > −60 dBFS, follow scroll; Pause holds', async () => {
    await expect.poll(async () => page.locator('[data-peaks="real"]').count(), { timeout: 15_000 }).toBeGreaterThan(0);
    const headX0 = await page.locator('.playhead').first().boundingBox().then((b) => b?.x ?? 0).catch(() => 0);
    await page.getByTestId('transport-play').click();
    await expect.poll(async () => clock(await page.getByTestId('mix-playhead').innerText()), { timeout: 10_000 }).toBeGreaterThan(0.05);
    let maxDb = -Infinity;
    for (let i = 0; i < 10; i++) {
      const v = await page.getByTestId('meter-l').getAttribute('data-db');
      if (v && v !== '-inf') maxDb = Math.max(maxDb, Number(v));
      await page.waitForTimeout(200);
    }
    const pos = clock(await page.getByTestId('mix-playhead').innerText());
    expect(pos).toBeGreaterThanOrEqual(1.5);
    expect(maxDb).toBeGreaterThan(-60);
    const headX1 = await page.locator('.playhead').first().boundingBox().then((b) => b?.x ?? 0).catch(() => 0);
    expect(headX1).toBeGreaterThan(headX0);
    await page.getByTestId('transport-play').click();
    const paused = clock(await page.getByTestId('mix-playhead').innerText());
    await page.waitForTimeout(800);
    expect(Math.abs(clock(await page.getByTestId('mix-playhead').innerText()) - paused)).toBeLessThan(0.15);

    // Follow-playhead (on by default): zoomed in, the lane scroll follows the playhead.
    for (let i = 0; i < 12; i++) await page.getByTestId('zoom-in').click();
    await page.getByTestId('transport-stop').click();
    const scroll = page.getByTestId('timeline-scroll');
    await scroll.evaluate((el) => { el.scrollLeft = 0; });
    await page.getByTestId('transport-play').click();
    await expect.poll(async () => scroll.evaluate((el) => el.scrollLeft), { timeout: 8_000 }).toBeGreaterThan(0);
    await page.getByTestId('transport-play').click();
    await page.getByTestId('transport-stop').click();
    await page.getByTestId('zoom-fit').click();
  });

  let edited: Clip;
  await test.step('7. edits: −6 dB, fade in 300 ms, EQ low +6, drag +1 s → reload keeps all; regenerate swaps audio', async () => {
    const before = (await voiceClipsInOrder(pid))[0];
    await page.getByTestId('snap-select').selectOption('none');
    const clipEl = page.getByTestId(`clip-${before.id}`);
    await clipEl.click();
    await expect(page.getByTestId('inspector')).toBeVisible();
    await setRange(page, 'clip-volume', '-6');
    await setRange(page, 'fade-in', '300');
    await setRange(page, 'eq-low', '6');
    // Drag +1 s at the current zoom.
    const pct = Number((await page.getByTestId('zoom-label').innerText()).replace(/[^\d.]/g, '')) || 100;
    const pxPerSec = (pct / 100) * 40;
    await clipEl.scrollIntoViewIfNeeded();
    const box = (await clipEl.boundingBox())!;
    const gx = box.x + Math.min(box.width / 2, 40);
    const gy = box.y + box.height / 2;
    await page.mouse.move(gx, gy);
    await page.mouse.down();
    await page.mouse.move(gx + pxPerSec, gy, { steps: 12 });
    await page.mouse.up();

    await expect.poll(async () => {
      const c = (await voiceClipsInOrder(pid)).find((x) => x.id === before.id)!;
      return [Math.abs(c.start_time - before.start_time - 1) < 0.1, Math.abs(c.volume - 0.501) < 0.01, c.fade_in_ms === 300].join();
    }, { timeout: 10_000 }).toBe('true,true,true');
    await expect.poll(async () => {
      const mixes = await j<any[]>(`/api/v1/projects/${pid}/mixes`);
      return Number(mixes[0]?.settings?.mixer?.clip_fx?.[before.id]?.eq_low);
    }, { timeout: 8_000 }).toBe(6);

    await page.reload({ waitUntil: 'networkidle' });
    await page.getByTestId(`clip-${before.id}`).click();
    await expect(page.getByTestId('clip-volume')).toHaveValue('-6');
    await expect(page.getByTestId('fade-in-val')).toContainText('300');
    await expect(page.getByTestId('eq-low')).toHaveValue('6');
    edited = (await voiceClipsInOrder(pid)).find((x) => x.id === before.id)!;
    expect(Number(await page.getByTestId(`clip-${before.id}`).getAttribute('data-start'))).toBeCloseTo(edited.start_time, 2);

    // Context menu → regenerate another line: job done, audio_path changes, the engine fetches the new take.
    const other = (await voiceClipsInOrder(pid))[1];
    const oldPath = other.audio_path;
    const fetched: string[] = [];
    page.on('request', (r) => { if (r.url().includes(`/clips/${other.id}/audio`)) fetched.push(r.url()); });
    await page.getByTestId(`clip-${other.id}`).click({ button: 'right' });
    await page.getByTestId('ctx-regen').click();
    await expect.poll(async () => (await voiceClipsInOrder(pid)).find((x) => x.id === other.id)!.audio_path, { timeout: 30_000 }).not.toBe(oldPath);
    await expect(page.getByTestId('busy-toast')).toHaveCount(0, { timeout: 30_000 });
    const newPath = (await voiceClipsInOrder(pid)).find((x) => x.id === other.id)!.audio_path!;
    await expect.poll(() => fetched.some((u) => decodeURIComponent(u).includes(newPath)), { timeout: 10_000 }).toBe(true);
    const jobs = (await j<any[]>('/api/v1/jobs')).filter((x) => x.project_id === pid);
    expect(jobs.every((x) => x.status === 'done')).toBe(true);
  });

  await test.step('8. export mix wav: download, duration ≈ project, fade-in quieter; browser vs render RMS ±1 dB', async () => {
    // Browser capture of the edited mix for the RMS comparison (first ~6 s from 0).
    if (await page.getByTestId('transport-stop').isEnabled()) await page.getByTestId('transport-stop').click();
    await page.evaluate(() => { const t = (window as any).__tap; t.msL = []; t.msR = []; t.on = true; });
    await page.getByTestId('transport-play').click();
    await page.waitForTimeout(6500);
    await page.getByTestId('transport-play').click();
    const tap = await page.evaluate(() => { const t = (window as any).__tap; t.on = false; return { sr: t.sr, msL: t.msL, msR: t.msR }; });
    expect(tap.msL.length).toBeGreaterThan(300);

    await page.getByTestId('export-btn').click();
    await expect(page.getByTestId('export-dialog')).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent('download', { timeout: 120_000 }),
      page.getByTestId('export-mix').click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/_mix\.wav$/);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'scenario-mix-'));
    const file = path.join(dir, download.suggestedFilename());
    await download.saveAs(file);
    await expect(page.getByTestId('export-msg')).toContainText('Микс сохранён');

    const tracks = await j<any[]>(`/api/v1/projects/${pid}/tracks`);
    let projectEnd = 0;
    for (const t of tracks) for (const c of t.clips || []) projectEnd = Math.max(projectEnd, c.start_time + c.duration);
    const info = py<any>('wav', file, String(edited.start_time), String(edited.duration));
    expect(Math.abs(info.duration - projectEnd), `export ${info.duration}s vs project ${projectEnd}s`).toBeLessThanOrEqual(0.2);
    expect(info.head_rms_db, 'first 300 ms of the faded clip is quieter than its middle').toBeLessThan(info.mid_rms_db - 1);

    const envFile = path.join(dir, 'browser_env.json');
    fs.writeFileSync(envFile, JSON.stringify({ block_s: 0.01, sr: tap.sr, msL: tap.msL, msR: tap.msR, export_path: file }));
    const cmp = py<any>('compare', DATA, pid, envFile);
    console.log('[rms-compare]', JSON.stringify(cmp));
    fs.writeFileSync(path.join(process.env.E2E_REPORT_DIR || dir, `rms_compare_${Date.now()}.json`), JSON.stringify(cmp, null, 2));
    expect(cmp.corr).toBeGreaterThan(0.9);
    expect(Math.abs(cmp.delta_db), `browser ${cmp.browser_rms_db} dB vs render ${cmp.render_rms_db} dB`).toBeLessThanOrEqual(1);
  });
});

test('finding #10: replay fixture → spoken/TTS text has no character names or stage directions', async ({ page }) => {
  test.setTimeout(180_000);
  expect(fs.existsSync(VISHNEVY)).toBeTruthy();
  await page.goto('/import');
  await page.getByTestId('import-name').fill('Вишнёвый сад (replay e2e)');
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-file').setInputFiles(VISHNEVY);
  await expect(page.getByTestId('preview-characters').locator('.tag')).toHaveCount(3);
  await page.getByTestId('import-next').click();
  await page.getByLabel(/Автоформатирование через xAI/).click();
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-create').click();
  await page.getByTestId('xai-confirm-submit').click();
  await page.waitForURL(/\/project\/[^/]+\/diff\?request=/);
  const pid = page.url().split('/project/')[1].split('/')[0];
  await page.getByRole('button', { name: 'Принять всё' }).click();
  await expect(page.getByTestId('diff-done')).toBeVisible();

  const job = await j<any>(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) });
  await expect.poll(async () => (await j<any>(`/api/v1/jobs/${job.id}`)).status, { timeout: 120_000 }).toBe('done');

  const res = py<{ lines: any[]; characters: string[] }>('tts-plans', DATA, pid);
  expect(res.lines.length).toBe(20);
  const names = res.characters;
  expect(names.sort()).toEqual(['Дуняша', 'Епиходов', 'Лопахин']);
  const cue = new RegExp(`^\\s*(${names.join('|')})\\s*[.,:!]`, 'i');
  let voiced = 0;
  for (const l of res.lines) {
    const t: string = l.tts_text || '';
    if (l.line_type === 'stage_direction') {
      expect(l.audio_path, `stage direction must not be voiced: ${l.original_text}`).toBeFalsy();
      continue;
    }
    if (!l.audio_path) { expect(l.status).toBe('skipped'); continue; }
    voiced++;
    expect(t, `TTS text starts with a character cue: ${t}`).not.toMatch(cue);
    expect(t.toLowerCase()).not.toContain('stage_direction');
    expect(t).not.toMatch(/\[(emotion|pause|rate|stage_direction):/i);
    expect(t, `stage direction in parentheses: ${t}`).not.toMatch(/\([^)]*\)/);
  }
  expect(voiced).toBeGreaterThanOrEqual(15);
});

test('long-line split: only with the flag ON (expand mode), default OFF keeps 8 lines', async () => {
  const txt = fs.readFileSync(PLAY, 'utf8');
  const run = async (flag: boolean) => {
    await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ xai_expand_split_long_lines: flag }) });
    const p = await j<any>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Разбиение ${flag ? 'вкл' : 'выкл'}` }) });
    await j(`/api/v1/projects/${p.id}/import`, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ text: txt, fmt: 'txt' }) });
    const log = await j<any>(`/api/v1/projects/${p.id}/xai/requests`, { method: 'POST', headers: H, body: JSON.stringify({ mode: 'expand', confirm: true }) });
    const rid = log.id || log.request?.id;
    await expect.poll(async () => (await j<any>(`/api/v1/xai/requests/${rid}`)).status).not.toMatch(/^(estimated|pending|running|queued)$/);
    await j(`/api/v1/xai/requests/${rid}/accept`, { method: 'POST', headers: H, body: JSON.stringify({ mode: 'all' }) });
    return j<Line[]>(`/api/v1/projects/${p.id}/lines`);
  };
  try {
    const off = await run(false);
    expect(off).toHaveLength(8);
    expect(Math.max(...off.map((l) => l.original_text.length))).toBeGreaterThan(400);
    const on = await run(true);
    expect(on.length).toBeGreaterThan(8);
    expect(Math.max(...on.map((l) => l.original_text.length))).toBeLessThanOrEqual(400);
  } finally {
    await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ xai_expand_split_long_lines: false }) });
  }
});
