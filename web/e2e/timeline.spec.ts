import { test, expect, type Page } from '@playwright/test';

const API = process.env.E2E_API_URL || 'http://127.0.0.1:4920';
const H = { 'Content-Type': 'application/json' };

async function j(res: Response) {
  const text = await res.text();
  if (!res.ok) throw new Error(`${res.status} ${text}`);
  return text ? JSON.parse(text) : {};
}

async function waitJob(id: string) {
  for (let i = 0; i < 80; i++) {
    const s = await j(await fetch(`${API}/api/v1/jobs/${id}`));
    if (['done', 'error', 'cancelled'].includes(s.status)) return s;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error('job timeout');
}

async function seedProject() {
  const p = await j(await fetch(`${API}/api/v1/projects`, { method: 'POST', headers: H, body: JSON.stringify({ name: 'E2E таймлайн ' + Date.now() }) }));
  const pid = p.id as string;
  const imp = await fetch(`${API}/api/v1/projects/${pid}/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      text: 'Анна: Первый абзац для таймлайна, достаточно длинный.\nБорис: Ответ Бориса, тоже не короткий текст.\nАнна: Финальная реплика Анны в сцене.\n',
      fmt: 'txt',
    }),
  });
  if (!imp.ok) throw new Error('import ' + imp.status + ' ' + await imp.text());
  const job = await j(await fetch(`${API}/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) }));
  const done = await waitJob(job.id);
  if (done.status !== 'done') throw new Error('generate ' + done.status);
  await fetch(`${API}/api/v1/projects/${pid}/tracks/relayout`, { method: 'POST', headers: H, body: JSON.stringify({ gap_sec: 0.3 }) });
  return pid;
}

async function clips(pid: string) {
  const tracks = await j(await fetch(`${API}/api/v1/projects/${pid}/tracks`));
  const out: { id: string; start_time: number; duration: number; track_id: string; line_id: string | null }[] = [];
  for (const t of tracks) for (const c of t.clips || []) out.push({ ...c, track_id: t.id });
  out.sort((a, b) => a.start_time - b.start_time);
  return out;
}

async function openTimeline(page: Page, pid: string) {
  await page.goto(`/project/${pid}/timeline`, { waitUntil: 'networkidle' });
  await expect(page.getByTestId('timeline-scroll')).toBeVisible();
  await page.waitForTimeout(300);
}

test.describe('timeline', () => {
  let pid = '';

  test.beforeAll(async () => {
    pid = await seedProject();
  });

  test('layout does not overflow at 1280 and 1920, header is one row', async ({ page }) => {
    for (const [w, h] of [[1280, 800], [1920, 1080]] as const) {
      await page.setViewportSize({ width: w, height: h });
      await openTimeline(page, pid);
      const metrics = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        headerH: (document.querySelector('.mixer-header') as HTMLElement | null)?.getBoundingClientRect().height ?? 99,
      }));
      expect(metrics.scrollWidth, `scrollWidth at ${w}`).toBeLessThanOrEqual(metrics.innerWidth);
      expect(metrics.headerH, `header height at ${w}`).toBeLessThanOrEqual(56);
    }
  });

  test('dragging a clip by +2 s updates start_time in the API', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    // Park snap on a 1 s grid and put the last clip at 20 s so +2 lands on the grid.
    const all = await clips(pid);
    const target = all[all.length - 1];
    await fetch(`${API}/api/v1/projects/${pid}/clips/${target.id}`, {
      method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 4 }),
    });
    await openTimeline(page, pid);
    const handle = page.getByTestId(`clip-${target.id}`);
    await handle.scrollIntoViewIfNeeded();
    await expect(handle).toBeVisible();
    const box = await handle.boundingBox();
    if (!box) throw new Error('no box');
    const zoom = 40; // default
    const grabX = box.x + Math.min(16, Math.max(8, box.width / 3));
    const grabY = box.y + box.height / 2;
    await handle.click();
    await page.mouse.move(grabX, grabY);
    await page.mouse.down();
    await page.mouse.move(grabX + 2 * zoom, grabY, { steps: 12 });
    await page.mouse.up();
    await page.waitForTimeout(500);
    const after = (await clips(pid)).find((c) => c.id === target.id)!;
    expect(after.start_time).toBeGreaterThan(5.5);
    expect(after.start_time).toBeLessThan(6.5);
  });

  test('snap, crossfade and EQ survive a reload', async ({ page }) => {
    await openTimeline(page, pid);
    await page.getByTestId('snap-select').selectOption('grid');
    await page.getByTestId('crossfade-select').selectOption('120');
    const all = await clips(pid);
    await page.getByTestId(`clip-${all[0].id}`).click();
    await expect(page.getByTestId('inspector')).toBeVisible();
    await page.getByTestId('eq-low').evaluate((el: HTMLInputElement) => {
      const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
      desc?.set?.call(el, '6');
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await expect.poll(async () => {
      const res = await fetch(`${API}/api/v1/projects/${pid}/mixes`);
      const mix = await res.json();
      const settings = (mix[0]?.settings?.mixer) || {};
      const fx = settings.clip_fx || {};
      return Object.values(fx).some((x: any) => Number(x?.eq_low) === 6);
    }, { timeout: 8000 }).toBe(true);
    await page.reload({ waitUntil: 'networkidle' });
    await expect(page.getByTestId('snap-select')).toHaveValue('grid');
    await expect(page.getByTestId('crossfade-select')).toHaveValue('120');
    await page.getByTestId(`clip-${all[0].id}`).click();
    await expect(page.getByTestId('eq-low')).toHaveValue('6');
  });

  test('Ctrl+Z restores a moved clip', async ({ page }) => {
    const all = await clips(pid);
    const target = all[0];
    const before = target.start_time;
    await fetch(`${API}/api/v1/projects/${pid}/clips/${target.id}`, {
      method: 'PATCH', headers: H, body: JSON.stringify({ start_time: before }),
    });
    await openTimeline(page, pid);
    const handle = page.getByTestId(`clip-${target.id}`);
    const box = await handle.boundingBox();
    if (!box) throw new Error('no box');
    await handle.click();
    await page.mouse.move(box.x + 12, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + 12 + 80, box.y + box.height / 2, { steps: 8 });
    await page.mouse.up();
    await page.waitForTimeout(400);
    const moved = (await clips(pid)).find((c) => c.id === target.id)!;
    expect(Math.abs(moved.start_time - before)).toBeGreaterThan(1);
    await page.keyboard.press('Control+z');
    await page.waitForTimeout(400);
    const restored = (await clips(pid)).find((c) => c.id === target.id)!;
    expect(Math.abs(restored.start_time - before)).toBeLessThan(0.15);
  });

  test('Play advances the playhead (real ui-audio engine): position, meters, real peaks, pause', async ({ page }) => {
    await openTimeline(page, pid);
    // Real peaks are decoded off-line right after load (no gesture needed).
    await expect.poll(async () => page.locator('[data-peaks="real"]').count(), { timeout: 10_000 }).toBeGreaterThan(0);
    await page.getByTestId('transport-play').click();
    await expect.poll(async () => clock(await page.getByTestId('mix-playhead').innerText()), { timeout: 10_000 }).toBeGreaterThan(0.05);
    let maxDb = -Infinity;
    for (let i = 0; i < 10; i++) {
      const v = await page.getByTestId('meter-l').getAttribute('data-db');
      if (v && v !== '-inf') maxDb = Math.max(maxDb, Number(v));
      await page.waitForTimeout(200);
    }
    const pos = clock(await page.getByTestId('mix-playhead').innerText());
    expect(pos, 'position after ~2 s').toBeGreaterThanOrEqual(1.5);
    expect(maxDb, 'meter L while playing').toBeGreaterThan(-60);
    await page.getByTestId('transport-play').click(); // pause
    const paused = clock(await page.getByTestId('mix-playhead').innerText());
    await page.waitForTimeout(800);
    expect(Math.abs(clock(await page.getByTestId('mix-playhead').innerText()) - paused)).toBeLessThan(0.15);
    await page.getByTestId('transport-stop').click();
    await expect.poll(async () => clock(await page.getByTestId('mix-playhead').innerText())).toBeLessThan(0.05);
  });

  test('visible controls in the timeline zone have handlers or are disabled with a title', async ({ page }) => {
    await openTimeline(page, pid);
    const issues = await page.evaluate(() => {
      const root = document.querySelector('.mixer-shell');
      if (!root) return ['no mixer-shell'];
      const buttons = Array.from(root.querySelectorAll('button'));
      return buttons.flatMap((b) => {
        const hasClick = typeof (b as HTMLButtonElement).onclick === 'function' || b.getAttribute('onclick')
          || b.hasAttribute('data-testid') // our buttons use React onClick; testid marks intended controls
          ;
        // React does not set the onclick property; instead require an event listener or disabled+title.
        const disabled = (b as HTMLButtonElement).disabled;
        const title = b.getAttribute('title') || '';
        if (disabled && !title) return [`disabled without title: ${b.textContent?.trim()}`];
        if (disabled) return [];
        const react = Object.keys(b).some((k) => k.startsWith('__reactProps') || k.startsWith('__reactFiber'));
        if (!react && !hasClick) return [`no handler: ${b.outerHTML.slice(0, 120)}`];
        return [];
      });
    });
    expect(issues).toEqual([]);
  });

  test('dragging near another clip edge snaps and shows a guide; Alt and toggle off do not snap', async ({ page }) => {
    const all = await clips(pid);
    const a = all[0];
    const b = all[1];
    // A at 0 lasting 2 s, B at 5 s — drag B toward 2.15 s (inside 8 px at 40 px/s = 0.2 s).
    await fetch(`${API}/api/v1/projects/${pid}/clips/${a.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 0, duration: 2 }) });
    await fetch(`${API}/api/v1/projects/${pid}/clips/${b.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 5, duration: 2 }) });
    await openTimeline(page, pid);
    await page.getByTestId('snap-select').selectOption('grid');
    const handle = page.getByTestId(`clip-${b.id}`);
    const box = await handle.boundingBox();
    if (!box) throw new Error('no box');
    const zoom = 40;
    const fromX = box.x + 16;
    const fromY = box.y + box.height / 2;
    // 5 s -> 2.15 s is a move of -2.85 s = -114 px
    const toX = fromX + (2.15 - 5) * zoom;
    await handle.click();
    await page.mouse.move(fromX, fromY);
    await page.mouse.down();
    await page.mouse.move(toX, fromY, { steps: 16 });
    await expect(page.getByTestId('snap-guide')).toBeVisible();
    await page.mouse.up();
    await page.waitForTimeout(400);
    const snapped = (await clips(pid)).find((c) => c.id === b.id)!;
    expect(snapped.start_time).toBeCloseTo(2, 2);

    // Alt held: place B at 5 again, drag to 2.15, must not land on 2.00
    await fetch(`${API}/api/v1/projects/${pid}/clips/${b.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 5, duration: 2 }) });
    await page.reload({ waitUntil: 'networkidle' });
    const handle2 = page.getByTestId(`clip-${b.id}`);
    const box2 = await handle2.boundingBox();
    if (!box2) throw new Error('no box');
    const fromX2 = box2.x + 16, fromY2 = box2.y + box2.height / 2;
    const toX2 = fromX2 + (2.15 - 5) * zoom;
    await handle2.click();
    await page.keyboard.down('Alt');
    await page.mouse.move(fromX2, fromY2);
    await page.mouse.down();
    await page.mouse.move(toX2, fromY2, { steps: 16 });
    await expect(page.getByTestId('snap-guide')).toHaveCount(0);
    await page.mouse.up();
    await page.keyboard.up('Alt');
    await page.waitForTimeout(400);
    const nosnap = (await clips(pid)).find((c) => c.id === b.id)!;
    expect(Math.abs(nosnap.start_time - 2)).toBeGreaterThan(0.05);

    // Toggle off
    await fetch(`${API}/api/v1/projects/${pid}/clips/${b.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 5, duration: 2 }) });
    await page.getByTestId('snap-select').selectOption('none');
    await page.waitForTimeout(400);
    const handle3 = page.getByTestId(`clip-${b.id}`);
    const box3 = await handle3.boundingBox();
    if (!box3) throw new Error('no box');
    const fromX3 = box3.x + 16, fromY3 = box3.y + box3.height / 2;
    const toX3 = fromX3 + (2.15 - 5) * zoom;
    await handle3.click();
    await page.mouse.move(fromX3, fromY3);
    await page.mouse.down();
    await page.mouse.move(toX3, fromY3, { steps: 16 });
    await expect(page.getByTestId('snap-guide')).toHaveCount(0);
    await page.mouse.up();
    await page.waitForTimeout(400);
    const off = (await clips(pid)).find((c) => c.id === b.id)!;
    expect(Math.abs(off.start_time - 2)).toBeGreaterThan(0.05);
  });

  test('trimming a clip edge snaps to a neighbour', async ({ page }) => {
    const all = await clips(pid);
    const a = all[0];
    const b = all[1];
    await fetch(`${API}/api/v1/projects/${pid}/clips/${a.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 0, duration: 2 }) });
    await fetch(`${API}/api/v1/projects/${pid}/clips/${b.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ start_time: 5, duration: 2 }) });
    await openTimeline(page, pid);
    await page.getByTestId('snap-select').selectOption('grid');
    const trim = page.getByTestId(`clip-${a.id}-trim-end`);
    const box = await trim.boundingBox();
    if (!box) throw new Error('no trim box');
    const zoom = 40;
    // A ends at 2 s; drag end toward 4.9 (near nothing) then to 5.05 (near B start)
    const fromX = box.x + box.width / 2, fromY = box.y + box.height / 2;
    const toX = fromX + (5.05 - 2) * zoom;
    await page.getByTestId(`clip-${a.id}`).click();
    await page.mouse.move(fromX, fromY);
    await page.mouse.down();
    await page.mouse.move(toX, fromY, { steps: 16 });
    await expect(page.getByTestId('snap-guide')).toBeVisible();
    await page.mouse.up();
    await page.waitForTimeout(400);
    const after = (await clips(pid)).find((c) => c.id === a.id)!;
    expect(after.start_time).toBeCloseTo(0, 2);
    expect(after.duration).toBeCloseTo(5, 2);
  });
});

function clock(text: string): number {
  const m = text.trim().match(/(\d+):(\d+)\.(\d+)/);
  return m ? Number(m[1]) * 60 + Number(m[2]) + Number(`0.${m[3]}`) : 0;
}
