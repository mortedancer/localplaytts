/**
 * pc-run-fixes-7 D3 UI: listening speed ×1/1.25/1.5/2 (pitch kept: the timeline fetches
 * server-stretched copies, single players use preservesPitch) and the export tempo on the
 * project (export dialog), scene (scene editor) and line (line panel; marked lines in bulk) levels.
 */
import { test, expect } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };
async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

let pid = '';
test.beforeAll(async () => {
  pid = (await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Темп ${Date.now() % 100000}` }) })).id;
  const fd = new FormData();
  fd.set('text', 'Сцена 1\nАнна: Доброе утро, как спалось?\nБорис: Отлично, спасибо.\nАнна: Чайник вскипел.\n');
  fd.set('fmt', 'txt');
  await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  await j(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [] }) });
  await expect.poll(async () => (await j<Array<{ status: string }>>(`/api/v1/projects/${pid}/lines`)).every((l) => l.status === 'ready'), { timeout: 30_000 }).toBe(true);
});

test('speed ×1.5 in the editor and the timeline; scene / line / project export tempo', async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto(`/project/${pid}`);
  await expect(page.getByTestId('scene-tempo-bar')).toBeVisible();
  await page.getByTestId('editor-rate-1.5').click();
  await expect(page.getByTestId('editor-rate')).toHaveAttribute('data-rate', '1.5');
  expect(await page.evaluate(() => localStorage.getItem('localplaytts.playbackRate'))).toBe('1.5');
  // scene tempo
  await page.getByTestId('scene-tempo').selectOption('1.25');
  await expect.poll(async () => Object.values((await j<{ scenes: Record<string, number> }>(`/api/v1/projects/${pid}/tempo`)).scenes)).toEqual([1.25]);
  // line tempo: two marked lines at once
  const lines = await j<Array<{ id: string; character_id: string | null }>>(`/api/v1/projects/${pid}/lines`);
  const speech = lines.filter((l) => l.character_id);
  await page.getByTestId(`line-play-${speech[0].id}`).click();
  await page.getByTestId('line-tempo').selectOption('1.5');
  await expect.poll(async () => (await j<{ lines: Record<string, number> }>(`/api/v1/projects/${pid}/tempo`)).lines[speech[0].id]).toBe(1.5);
  // project tempo in the export dialog, with the timing estimate
  // the timeline fetches pitch-preserved ×1.5 copies of the clips — already on load (the rate
  // 1.5 is remembered), so listen before the navigation (pc8: was racy and failed at b454b5f too)
  const stretched = page.waitForRequest((r) => /\/clips\/[^/]+\/audio\?.*tempo=1\.5000/.test(r.url()), { timeout: 15_000 });
  await page.goto(`/project/${pid}/timeline`);
  await expect(page.getByTestId('timeline-rate')).toHaveAttribute('data-rate', '1.5');
  await stretched;
  await page.getByTestId('timeline-rate-1').click();
  await page.getByTestId('timeline-rate-1.5').click();
  // the export-tempo view: read-only, clips shorter
  const before = Number(await page.locator('.clip').first().getAttribute('data-duration'));
  await page.getByTestId('timeline-tempo-view').check();
  await expect(page.getByTestId('timeline-tempo-note')).toBeVisible();
  await expect.poll(async () => Number(await page.locator('.clip').first().getAttribute('data-duration'))).toBeLessThan(before);
  await page.getByTestId('timeline-tempo-view').uncheck();
  await page.goto(`/project/${pid}`);
  await page.getByTestId('editor-export').click();
  await expect(page.getByTestId('export-tempo')).toBeVisible();
  await page.getByTestId('export-tempo-project').selectOption('2');
  await expect(page.getByTestId('export-tempo-timing')).toContainText('→');
  expect((await j<{ project: number }>(`/api/v1/projects/${pid}/tempo`)).project).toBe(2);
  await page.evaluate(() => localStorage.setItem('localplaytts.playbackRate', '1'));
});
