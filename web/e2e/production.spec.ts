import { test, expect } from '@playwright/test';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const API = process.env.E2E_API_URL || 'http://127.0.0.1:4940';

async function j(path: string, init?: RequestInit) {
  const r = await fetch(API + path, init);
  const t = await r.text();
  if (!r.ok) throw new Error(r.status + ' ' + t);
  return t ? JSON.parse(t) : undefined;
}

test.describe('production stream', () => {
  test('Раневская has 2 lines and the name is visible', async ({ page }) => {
    const demo = await j('/api/v1/demo/cherry-orchard', { method: 'POST' });
    await page.goto(`/project/${demo.id}`);
    await expect(page.getByTestId('char-count-Раневская')).toHaveText('2 строки')  // pc-run-fixes-6: «строка» is declined now;
    await expect(page.getByTestId('editor-line-character').first()).toHaveText('Раневская');
  });

  test('rebuild a line, then it becomes ready with a new updated_at', async ({ page }) => {
    const demo = await j('/api/v1/demo/cherry-orchard', { method: 'POST' });
    const lines = await j(`/api/v1/projects/${demo.id}/lines`);
    const line = lines[0];
    const before = line.updated_at;
    // updated_at has 1 s resolution: demo creation + mock rebuild can land in the same second.
    await page.waitForTimeout(1100);
    await page.goto(`/project/${demo.id}`);
    await page.getByTestId(`editor-line-${line.id}`).click();
    await page.getByTestId(`line-menu-${line.id}`).click();
    await page.getByTestId('menu-rebuild').click();
    await expect.poll(async () => (await j(`/api/v1/projects/${demo.id}/lines/${line.id}`)).status, { timeout: 20000 }).toBe('ready');
    const after = await j(`/api/v1/projects/${demo.id}/lines/${line.id}`);
    expect(after.updated_at).not.toBe(before);
    await expect(page.getByTestId(`line-status-${line.id}`)).toBeVisible();
  });

  test('pause keeps the job queued, resume finishes it', async ({ page, request }) => {
    const demo = await j('/api/v1/demo/cherry-orchard', { method: 'POST' });
    await request.post(`${API}/api/v1/queue/pause`);
    const lines = await j(`/api/v1/projects/${demo.id}/lines`);
    const job = await j(`/api/v1/projects/${demo.id}/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: 'line', target_ids: [lines[0].id], force: true }),
    });
    await page.waitForTimeout(400);
    const mid = await j(`/api/v1/jobs/${job.id}`);
    expect(mid.status).toBe('queued');
    await page.goto('/queue');
    await expect(page.getByTestId('queue-resume')).toBeVisible();
    await page.getByTestId('queue-resume').click();
    await expect.poll(async () => (await j(`/api/v1/jobs/${job.id}`)).status, { timeout: 20000 }).toBe('done');
  });

  test('upload a 5s reference, profile shows the file and a play control', async ({ page }) => {
    const demo = await j('/api/v1/demo/cherry-orchard', { method: 'POST' });
    const chars = await j(`/api/v1/projects/${demo.id}/characters`);
    const ch = chars.find((c: { name: string }) => c.name === 'Раневская') || chars[0];
    const dir = '/tmp/prod-e2e';
    mkdirSync(dir, { recursive: true });
    const wav = path.join(dir, 'ref5s.wav');
    execFileSync('ffmpeg', ['-y', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=5', '-ac', '1', '-ar', '24000', wav], { stdio: 'ignore' });
    await page.goto(`/project/${demo.id}/character/${ch.id}`);
    // pc-run-fixes-6: the upload belongs to «Голос по образцу» and is shown in that mode only.
    await page.getByTestId('mode-clone').click();
    await page.getByTestId('char-ref-file').setInputFiles(wav);
    await expect(page.getByTestId('char-ref-path')).toBeVisible({ timeout: 15000 });
    const play = page.getByTestId('char-ref-player-play');
    await expect(play).toBeVisible();
    // ui-integration: real useClipPlayer — metadata loads, play enables and actually plays.
    await expect(play).toBeEnabled({ timeout: 15000 });
    await play.click();
    await expect(play).toHaveAttribute('title', 'Пауза', { timeout: 5000 });
    await expect.poll(async () => page.getByTestId('char-ref-player-time').innerText(), { timeout: 5000 }).not.toMatch(/^0?0:00[.,]00 /);
  });
});
