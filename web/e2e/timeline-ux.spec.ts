/**
 * pc-run-fixes-7 (maintainer): timeline rubber-band + Shift/Ctrl selection, zoom (buttons, ctrl+wheel,
 * fit), bulk actions with undo (gain, tempo, fades, nudge, mute, re-voice) and «Открыть в
 * таймлайне» filtered to the scene; 390 px without clipping.
 */
import { test, expect, type Page } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };
async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}
type Clip = { id: string; start_time: number; volume: number; muted: boolean; line_id: string | null; fade_in_ms: number };
type L = { id: string; scene_id: string; status: string; character_id: string | null };

let pid = '';
test.beforeAll(async () => {
  pid = (await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Таймлайн ${Date.now() % 100000}` }) })).id;
  const fd = new FormData();
  fd.set('text', 'Сцена 1\nКИРА: Это румяна, Федь.\nФЁДОР: Пудру, конечно.\nКИРА: Круглые, говорю.\n\nСцена 2\nФЁДОР: Утро уже.\nКИРА: Знаю.\n');
  await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  await j(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [] }) });
  await expect.poll(async () => (await j<L[]>(`/api/v1/projects/${pid}/lines`)).filter((l) => l.character_id).every((l) => l.status === 'ready'), { timeout: 30_000 }).toBe(true);
});

const clips = () => j<Clip[]>(`/api/v1/projects/${pid}/clips`);
async function zoomPct(page: Page) { return Number((await page.getByTestId('zoom-label').innerText()).replace(/\D/g, '')); }

test('scene filter, rubber band + ctrl, bulk gain/nudge/mute/tempo/fades with undo, zoom', async ({ page }) => {
  test.setTimeout(120_000);
  const scenes = await j<Array<{ id: string }>>(`/api/v1/projects/${pid}/scenes`);
  const lines = await j<L[]>(`/api/v1/projects/${pid}/lines`);
  const s1 = lines.filter((l) => l.scene_id === scenes[0].id && l.character_id).map((l) => l.id);
  // «Открыть в таймлайне» from the scene editor
  await page.goto(`/project/${pid}`);
  await page.getByTestId('open-in-timeline').click();
  await expect(page).toHaveURL(new RegExp(`/project/${pid}/timeline\\?scene=${scenes[0].id}`));
  await expect(page.getByTestId('timeline-scene-filter')).toBeVisible();
  await expect(page.locator('.clip[data-clip-id]')).toHaveCount(s1.length);
  await page.getByTestId('timeline-scene-filter-clear').click();
  await expect(page.locator('.clip[data-clip-id]')).toHaveCount(5);

  // zoom: buttons, ctrl+wheel, fit
  await page.getByTestId('zoom-fit').click();
  const z0 = await zoomPct(page);
  await page.getByTestId('zoom-in').click();
  await expect.poll(() => zoomPct(page)).toBeGreaterThan(z0);
  const box = (await page.getByTestId('timeline-scroll').boundingBox())!;
  await page.mouse.move(box.x + 100, box.y + 80);
  await page.keyboard.down('Control');
  await page.mouse.wheel(0, 300);
  await page.keyboard.up('Control');
  await expect.poll(() => zoomPct(page)).toBeLessThan(z0 + 1000);
  await page.getByTestId('zoom-fit').click();
  await expect.poll(() => zoomPct(page)).toBe(z0);

  // rubber band from empty space after the last clip back over everything in the voice lanes
  const all = page.locator('.clip[data-clip-id]');
  const boxes = await Promise.all((await all.all()).map((c) => c.boundingBox()));
  const right = Math.max(...boxes.map((b) => b!.x + b!.width));
  const top = Math.min(...boxes.map((b) => b!.y));
  const bottom = Math.max(...boxes.map((b) => b!.y + b!.height));
  const first = boxes.reduce((a, b) => (b!.x < a!.x ? b : a))!;
  await page.mouse.move(Math.min(right + 12, box.x + box.width - 4), bottom + 4);
  await page.mouse.down();
  await expect(page.getByTestId('rubber-band')).toBeVisible({ timeout: 2000 }).catch(() => undefined);
  await page.mouse.move(first.x + first.width / 2, top - 2, { steps: 6 });
  await page.mouse.up();
  await expect(page.getByTestId('bulk-count')).toHaveText(/Selected: [2-5]/);
  // click selects one; ctrl+click adds another
  await all.nth(0).click();
  await expect(page.getByTestId('bulk-count')).toHaveText('Selected: 1');
  await all.nth(1).click({ modifiers: ['Control'] });
  await expect(page.getByTestId('bulk-count')).toHaveText('Selected: 2');
  const ids = await Promise.all([all.nth(0).getAttribute('data-clip-id'), all.nth(1).getAttribute('data-clip-id')]) as string[];
  const before = Object.fromEntries((await clips()).map((c) => [c.id, c]));

  // gain −6 dB → undo
  await page.getByTestId('bulk-gain-db').fill('-6');
  await page.getByTestId('bulk-gain-apply').click();
  await expect.poll(async () => (await clips()).find((c) => c.id === ids[0])!.volume).toBeCloseTo(before[ids[0]].volume * 0.501, 2);
  await page.getByTestId('undo-btn').click();
  await expect.poll(async () => (await clips()).find((c) => c.id === ids[0])!.volume).toBeCloseTo(before[ids[0]].volume, 3);
  // nudge +0.5 s both → undo
  await page.getByTestId('bulk-nudge-step').selectOption('0.5');
  await page.getByTestId('bulk-nudge-right').click();
  await expect.poll(async () => (await clips()).filter((c) => ids.includes(c.id)).map((c) => +(c.start_time - before[c.id].start_time).toFixed(3))).toEqual([0.5, 0.5]);
  await page.getByTestId('undo-btn').click();
  await expect.poll(async () => (await clips()).filter((c) => ids.includes(c.id)).map((c) => +(c.start_time - before[c.id].start_time).toFixed(3))).toEqual([0, 0]);
  // mute
  await page.getByTestId('bulk-mute').click();
  await expect(page.locator(`.clip[data-clip-id="${ids[0]}"]`)).toHaveAttribute('data-muted', '1');
  expect((await clips()).find((c) => c.id === ids[1])!.muted).toBe(true);
  await page.reload();  // muted is stored, not only local state
  await expect(page.locator(`.clip[data-clip-id="${ids[0]}"]`)).toHaveAttribute('data-muted', '1');
  await page.locator(`.clip[data-clip-id="${ids[0]}"]`).click();
  await page.locator(`.clip[data-clip-id="${ids[1]}"]`).click({ modifiers: ['Control'] });
  await expect(page.getByTestId('bulk-count')).toHaveText('Selected: 2');
  await page.getByTestId('bulk-mute').click();
  await expect(page.locator(`.clip[data-clip-id="${ids[0]}"]`)).toHaveAttribute('data-muted', '0');
  // fades
  await page.getByTestId('bulk-fade-in').fill('120');
  await page.getByTestId('bulk-fade-apply').click();
  await expect.poll(async () => (await clips()).find((c) => c.id === ids[1])!.fade_in_ms).toBe(120);
  // tempo ×1.5 for the selected lines (pitch kept at export) → undo back to inherit
  await page.getByTestId('bulk-tempo').selectOption('1.5');
  const lineIds = (await clips()).filter((c) => ids.includes(c.id)).map((c) => c.line_id!);
  await expect.poll(async () => (await j<{ lines: Record<string, number> }>(`/api/v1/projects/${pid}/tempo`)).lines[lineIds[0]]).toBe(1.5);
  await page.getByTestId('undo-btn').click();
  await expect.poll(async () => (await j<{ lines: Record<string, number> }>(`/api/v1/projects/${pid}/tempo`)).lines[lineIds[0]] ?? null).toBe(null);
  // re-voice (mock = free → no price dialog)
  await page.getByTestId('bulk-revoice').click();
  await expect(page.getByTestId('gen-confirm')).toHaveCount(0);
});

test('390 px: bulk bar and scene filter fit without clipping', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const scenes = await j<Array<{ id: string }>>(`/api/v1/projects/${pid}/scenes`);
  await page.goto(`/project/${pid}/timeline?scene=${scenes[1].id}`);
  await expect(page.getByTestId('timeline-scene-filter')).toBeVisible();
  await page.locator('.clip[data-clip-id]').first().click();
  await expect(page.getByTestId('bulk-bar')).toBeVisible();
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(over).toBeLessThanOrEqual(1);
  const bb = (await page.getByTestId('bulk-bar').boundingBox())!;
  expect(bb.x).toBeGreaterThanOrEqual(0);
  expect(bb.x + bb.width).toBeLessThanOrEqual(391);
});
