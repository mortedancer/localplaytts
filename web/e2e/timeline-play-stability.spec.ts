/**
 * pc-run-fixes-12: starting timeline playback must not crash the page
 * (minified React error #185 / maximum update depth exceeded).
 */
import { test, expect, type Page } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };

async function j<T = Record<string, unknown>>(res: Response): Promise<T> {
  const text = await res.text();
  if (!res.ok) throw new Error(`${res.status} ${text}`);
  return (text ? JSON.parse(text) : {}) as T;
}

async function waitJob(id: string) {
  for (let i = 0; i < 80; i++) {
    const s = await j<{ status: string }>(await fetch(`${API}/api/v1/jobs/${id}`));
    if (['done', 'error', 'cancelled'].includes(s.status)) return s;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error('job timeout');
}

function wav(seconds: number, freq = 220): Buffer {
  const sr = 24000;
  const n = Math.round(sr * seconds);
  const b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(sr, 24); b.writeUInt32LE(sr * 2, 28);
  b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(6000 * Math.sin((2 * Math.PI * freq * i) / sr)), 44 + i * 2);
  return b;
}

async function seedProject(): Promise<string> {
  const p = await j<{ id: string }>(await fetch(`${API}/api/v1/projects`, {
    method: 'POST', headers: H, body: JSON.stringify({ name: 'E2E play-stability ' + Date.now() }),
  }));
  const pid = p.id;
  const imp = await fetch(`${API}/api/v1/projects/${pid}/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      text: 'Анна: Первый абзац для таймлайна, достаточно длинный, чтобы получился настоящий клип.\nБорис: Ответ Бориса, тоже не короткий текст и тоже со своей дорожкой.\nАнна: Финальная реплика Анны в сцене, после музыки ещё слышно голос.\n',
      fmt: 'txt',
    }),
  });
  if (!imp.ok) throw new Error('import ' + imp.status + ' ' + await imp.text());
  const job = await j<{ id: string }>(await fetch(`${API}/api/v1/projects/${pid}/generate`, {
    method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }),
  }));
  const done = await waitJob(job.id);
  if (done.status !== 'done') throw new Error('generate ' + done.status);
  await fetch(`${API}/api/v1/projects/${pid}/tracks/relayout`, { method: 'POST', headers: H, body: JSON.stringify({ gap_sec: 0.3 }) });

  // 12 s music bed so playback lasts well past 10 s, plus the voiced mock clips.
  const music = await j<{ id: string }>(await fetch(`${API}/api/v1/projects/${pid}/tracks`, {
    method: 'POST', headers: H, body: JSON.stringify({ type: 'music', name: 'Музыка' }),
  }));
  const fd = new FormData();
  fd.set('file', new Blob([wav(12, 220)], { type: 'audio/wav' }), 'bed.wav');
  fd.set('start_time', '0');
  const up = await fetch(`${API}/api/v1/projects/${pid}/tracks/${music.id}/clips/upload`, { method: 'POST', body: fd });
  if (!up.ok) throw new Error('upload ' + up.status + ' ' + await up.text());
  return pid;
}

function clock(text: string): number {
  const parts = text.trim().split(':').map(Number);
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return Number(text) || 0;
}

function isBenignConsole(text: string): boolean {
  return /favicon|Download the React DevTools|\[vite\]/i.test(text);
}

async function openTimeline(page: Page, pid: string) {
  await page.goto(`/project/${pid}/timeline`, { waitUntil: 'networkidle' });
  await expect(page.getByTestId('timeline-scroll')).toBeVisible();
}

test.describe('timeline play stability', () => {
  test.describe.configure({ timeout: 90_000 });
  let pid = '';

  test.beforeAll(async () => {
    pid = await seedProject();
  });

  test('playing for at least 10 s does not show the error boundary or console/page errors', async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
    page.on('pageerror', (err) => pageErrors.push(String(err)));

    await openTimeline(page, pid);
    await expect(page.getByTestId('timeline-error')).toHaveCount(0);

    const started = Date.now();
    await page.getByTestId('transport-play').click();
    await expect.poll(async () => clock(await page.getByTestId('mix-playhead').innerText()), {
      timeout: 20_000,
    }).toBeGreaterThanOrEqual(10);
    expect(Date.now() - started).toBeGreaterThanOrEqual(10_000);

    await expect(page.getByTestId('timeline-error')).toHaveCount(0);
    await expect(page.getByTestId('timeline-scroll')).toBeVisible();
    expect(pageErrors, pageErrors.join('\n')).toEqual([]);
    const real = consoleErrors.filter((t) => !isBenignConsole(t));
    expect(real, real.join('\n')).toEqual([]);

    await page.getByTestId('transport-stop').click();
  });
});
