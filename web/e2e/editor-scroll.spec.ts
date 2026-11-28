import { test, expect } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };

async function j<T = Record<string, unknown>>(p: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + p, init);
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

test('editor scroll stays put while the mock queue runs', async ({ page, request }) => {
  test.setTimeout(90_000);
  const pid = (await j<{ id: string }>('/api/v1/projects', {
    method: 'POST', headers: H, body: JSON.stringify({ name: `Скролл ${Date.now() % 100000}` }),
  })).id;
  const text = Array.from({ length: 40 }, (_, i) => `КИРА: Реплика номер ${i + 1}. Длинная строка, чтобы список прокручивался.`).join('\n');
  const fd = new FormData();
  fd.set('text', text);
  expect((await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', body: fd })).ok).toBeTruthy();

  await page.goto(`/project/${pid}`);
  const list = page.getByTestId('line-list');
  const rows = list.locator('.line-row');
  await expect(rows).toHaveCount(40);
  await list.evaluate((el) => { (el as HTMLElement).style.maxHeight = '240px'; });
  // Reproduce the bug: the first queued line is selected, then the user scrolls away.
  await rows.first().click();
  await page.waitForTimeout(400);
  await list.evaluate((el) => {
    const node = el as HTMLElement;
    node.scrollTop = Math.floor((node.scrollHeight - node.clientHeight) / 2);
  });
  const start = await list.evaluate((el) => (el as HTMLElement).scrollTop);
  expect(start).toBeGreaterThan(40);

  const readTop = () => list.evaluate((el) => (el as HTMLElement).scrollTop);
  const assertHeld = async () => {
    const top = await readTop();
    expect(top, `scrollTop moved: ${start} → ${top}`).toBe(start);
  };

  await request.post(`${API}/api/v1/queue/pause`);
  try {
    const job = await j<{ id: string }>(`/api/v1/projects/${pid}/generate`, {
      method: 'POST', headers: H,
      body: JSON.stringify({ scope: 'project', target_ids: [], force: true }),
    });
    // At least one in-place status reload while lines are queued.
    await expect.poll(async () => {
      await assertHeld();
      const lines = await j<Array<{ status: string }>>(`/api/v1/projects/${pid}/lines`);
      return lines.some((l) => l.status === 'queued' || l.status === 'generating');
    }, { timeout: 15_000 }).toBe(true);
    await page.waitForTimeout(1800);
    await assertHeld();

    await request.post(`${API}/api/v1/queue/resume`);
    await expect.poll(async () => {
      await assertHeld();
      return (await j<{ status: string }>(`/api/v1/jobs/${job.id}`)).status;
    }, { timeout: 45_000 }).toBe('done');
    await assertHeld();
  } finally {
    await request.post(`${API}/api/v1/queue/resume`).catch(() => undefined);
  }
});
