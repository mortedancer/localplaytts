/**
 * pc-run-fixes-7 D8: «Добавить сцены в проект» keeps voiced scenes and takes; replace needs an
 * explicit confirm with a warning of what will be deleted.
 */
import { test, expect } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };
async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}
type L = { id: string; audio_path: string | null; scene_id: string; status: string };

test('append scenes after scene 1, existing takes survive; replace is guarded', async ({ page }) => {
  test.setTimeout(90_000);
  const pid = (await j<{ id: string }>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: `Сцены ${Date.now() % 100000}` }) })).id;
  const fd = new FormData();
  fd.set('text', 'Сцена 1\nКИРА: Это румяна, Федь.\nФЁДОР: Пудру.\n\nСцена 2\nКИРА: Утро.\n');
  await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  await j(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [] }) });
  await expect.poll(async () => (await j<L[]>(`/api/v1/projects/${pid}/lines`)).every((l) => l.status === 'ready'), { timeout: 30_000 }).toBe(true);
  const before = await j<L[]>(`/api/v1/projects/${pid}/lines`);
  const scenes = await j<Array<{ id: string; title: string }>>(`/api/v1/projects/${pid}/scenes`);

  await page.goto(`/project/${pid}`);
  await page.getByTestId('add-scenes-open').click();
  await page.getByTestId('add-scenes-text').fill('Сцена 3\nКИРА: Ты опять не спишь?\nЛЕНА: Я пошла.\n');
  await page.getByTestId('add-scenes-check').click();
  await expect(page.getByTestId('add-scenes-matched')).toContainText('КИРА');
  await expect(page.getByTestId('add-scenes-new')).toContainText('ЛЕНА');
  await page.getByTestId('add-scenes-after').selectOption(scenes[0].id);
  // replace shows what would be lost and stays disabled until confirmed
  await page.getByTestId('add-scenes-mode-replace').check();
  await expect(page.getByTestId('add-scenes-replace-warn')).toContainText('voiced 3');
  await expect(page.getByTestId('add-scenes-apply')).toBeDisabled();
  await page.getByTestId('add-scenes-mode-append').check();
  await page.getByTestId('add-scenes-apply').click();
  await expect(page.getByTestId('add-scenes')).toHaveCount(0);
  await expect(page.getByTestId('editor-toast')).toContainText('Existing scenes and takes were left unchanged');

  const titles = (await j<Array<{ title: string }>>(`/api/v1/projects/${pid}/scenes`)).map((s) => s.title);
  expect(titles).toEqual(['Сцена 1', 'Сцена 3', 'Сцена 2']);
  const after = await j<L[]>(`/api/v1/projects/${pid}/lines`);
  for (const b of before) expect(after.find((a) => a.id === b.id)?.audio_path).toBe(b.audio_path);
  // the API refuses a silent replace of a voiced project
  const r = await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd });
  expect(r.status).toBe(409);
});
