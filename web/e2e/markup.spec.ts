import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import fs from 'node:fs';
import { API } from './ids';

const SAMPLE = `АКТ I. Вишнёвый сад
Сцена 1. Детская
Лопахин: Поезд пришёл, слава богу.
Дуняша: Почти два. Уже светло.
Аня: Я так устала от дороги.
Раневская: Детская моя, милый дом.
`;

const samplePath = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures', 'cherry.txt');

test.beforeAll(async () => {
  fs.mkdirSync(path.dirname(samplePath), { recursive: true });
  fs.writeFileSync(samplePath, SAMPLE, 'utf8');
  const res = await fetch(`${API}/api/v1/settings`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      xai_enabled: true,
      xai_confirm_threshold_usd: 10,
      xai_confirm_threshold_tokens: 10_000_000,
    }),
  });
  if (!res.ok) throw new Error(`failed to enable xAI module: ${res.status}`);
});

async function importPlay(page: Page): Promise<string> {
  await page.goto('/import');
  await page.getByTestId('import-name').fill('Вишнёвый сад');
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-file').setInputFiles(samplePath);
  await expect(page.getByTestId('preview-characters')).toContainText('Лопахин');
  await expect(page.getByTestId('preview-characters')).toContainText('Дуняша');
  await expect(page.getByTestId('preview-characters')).toContainText('Аня');
  await expect(page.getByTestId('preview-characters')).toContainText('Раневская');
  const tags = page.getByTestId('preview-characters').locator('.tag');
  await expect(tags).toHaveCount(4);
  await page.getByTestId('import-next').click();
  await page.getByLabel(/Local parse/).click();
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-create').click();
  await page.waitForURL(/\/project\/[^/]+$/);
  const id = page.url().split('/project/')[1].split(/[?#]/)[0];
  return id;
}

test('import file preview shows 4 characters', async ({ page }) => {
  await page.goto('/import');
  await page.getByTestId('import-name').fill('Вишнёвый сад');
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-file').setInputFiles(samplePath);
  const tags = page.getByTestId('preview-characters').locator('.tag');
  await expect(tags).toHaveCount(4);
});

test('Авторазметка confirm dialog leads to a diff, partial accept updates markup_source', async ({ page }) => {
  const projectId = await importPlay(page);
  await expect(page.getByTestId('xai-markup-launch')).toBeEnabled();
  await page.getByTestId('xai-markup-launch').click();
  await expect(page.getByTestId('xai-confirm-dialog')).toBeVisible();
  await expect(page.getByTestId('xai-est-cost')).toBeVisible();
  await page.getByTestId('xai-confirm-submit').click();
  await page.waitForURL(new RegExp(`/project/${projectId}/diff\\?request=`));
  await expect(page.locator('.diff-table tr').first()).toBeVisible();
  const rows = page.locator('.side-changes .change-item');
  await expect(rows).toHaveCount(await rows.count());
  const count = await rows.count();
  expect(count).toBeGreaterThanOrEqual(3);
  // Accept first two, leave the third unchecked (and uncheck extras)
  for (let i = 0; i < count; i++) {
    const box = rows.nth(i).locator('input[type=checkbox]');
    if (i < 2) await box.check();
    else await box.uncheck();
  }
  await page.getByRole('button', { name: 'Accept selected' }).click();
  await expect(page.getByTestId('diff-done')).toBeVisible();
  const lines = await (await fetch(`${API}/api/v1/projects/${projectId}/lines`)).json() as Array<{ markup_source: string }>;
  const xai = lines.filter((l) => l.markup_source === 'xai');
  const other = lines.filter((l) => l.markup_source !== 'xai');
  expect(xai.length).toBe(2);
  expect(other.length).toBeGreaterThanOrEqual(1);
});

test('settings tab query switches panes', async ({ page }) => {
  await page.goto('/settings?tab=xai');
  await expect(page.getByTestId('settings-tab-xai')).toBeVisible();
  await expect(page.getByTestId('xai-key-input')).toBeVisible();
  await page.goto('/settings?tab=modules');
  await expect(page.getByTestId('settings-tab-modules')).toBeVisible();
  await expect(page.getByTestId('module-xai')).toBeVisible();
  await expect(page.getByTestId('module-ffmpeg')).toBeVisible();
  await expect(page.getByTestId('settings-tab-xai')).toHaveCount(0);
});

const vishnevyPath = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  'tests',
  'fixtures',
  'source_vishnevy_sad_fragment.txt',
);

test('replay fixture: import → confirm → diff → accept assigns characters', async ({ page }) => {
  expect(fs.existsSync(vishnevyPath)).toBeTruthy();
  await page.goto('/import');
  await page.getByTestId('import-name').fill('Вишнёвый сад (replay)');
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-file').setInputFiles(vishnevyPath);
  const tags = page.getByTestId('preview-characters').locator('.tag');
  await expect(tags).toHaveCount(3);
  await expect(page.getByTestId('preview-characters')).toContainText('Лопахин');
  await expect(page.getByTestId('preview-characters')).toContainText('Дуняша');
  await expect(page.getByTestId('preview-characters')).toContainText('Епиходов');
  await page.getByTestId('import-next').click();
  await page.getByLabel(/Auto-formatting with xAI/).click();
  await page.getByTestId('import-next').click();
  await page.getByTestId('import-create').click();
  await expect(page.getByTestId('xai-confirm-dialog')).toBeVisible();
  await page.getByTestId('xai-confirm-submit').click();
  await page.waitForURL(/\/project\/[^/]+\/diff\?request=/);
  await expect(page.locator('.diff-table tr').first()).toBeVisible();
  const projectId = page.url().split('/project/')[1].split('/')[0];
  await page.getByRole('button', { name: 'Accept all' }).click();
  await expect(page.getByTestId('diff-done')).toBeVisible();

  const chars = await (await fetch(`${API}/api/v1/projects/${projectId}/characters`)).json() as Array<{ id: string; name: string }>;
  const names = new Set(chars.map((c) => c.name));
  expect([...names].sort()).toEqual(['Дуняша', 'Епиходов', 'Лопахин']);
  const byName = Object.fromEntries(chars.map((c) => [c.name, c.id]));

  const lines = await (await fetch(`${API}/api/v1/projects/${projectId}/lines`)).json() as Array<{
    original_text: string;
    marked_text: string | null;
    character_id: string | null;
    markup_source: string;
    line_type: string;
  }>;
  expect(lines.length).toBe(20);
  const yPoydu = lines.find((l) => (l.original_text || '').startsWith('Я пойду'));
  expect(yPoydu, '«Я пойду» should be imported').toBeTruthy();
  expect(yPoydu!.character_id).toBe(byName['Епиходов']);

  const typo = lines.find((l) => (l.original_text || '').includes('присовокупить'));
  expect(typo).toBeTruthy();
  expect(typo!.marked_text || '').not.toContain('присвоокуп');
  expect(typo!.character_id).toBe(byName['Епиходов']);

  const cue = /^(Дуняша|Лопахин|Епиходов)\s*\./;
  for (const line of lines) {
    const spoken = line.marked_text || '';
    expect(spoken).not.toMatch(cue);
    expect(spoken.toLowerCase()).not.toContain('[emotion:');
    expect(spoken.toLowerCase()).not.toContain('[stage_direction:');
    if (line.markup_source === 'xai' && line.line_type !== 'stage_direction') {
      // The protect path keeps the imported line_type (dialogue) for stage-like
      // lines that have no speaker; same on 180ed9d. They correctly have no character.
      const stageLike = /входит/i.test(line.original_text || '') || /\[stage_direction/i.test(line.marked_text || '');
      if (!stageLike) expect(line.character_id).toBeTruthy();
    }
  }
});

test('switching ?request= drops the previous Diff «Принято строк» panel (pc-run-fixes-3 #1)', async ({ page }) => {
  const projectId = await importPlay(page);
  const mk = async () => {
    const r = await fetch(`${API}/api/v1/projects/${projectId}/xai/requests`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'full', scope: 'project', confirm: true }),
    });
    expect(r.ok).toBeTruthy();
    return (await r.json()) as { id: string };
  };
  const first = await mk();
  const second = await mk();
  await page.goto(`/project/${projectId}/diff?request=${first.id}`);
  await expect(page.locator('.diff-table tr').first()).toBeVisible();
  await page.getByRole('button', { name: 'Accept all' }).click();
  await expect(page.getByTestId('diff-done')).toBeVisible();
  // In-app navigation (as after «Дорасширить»): same component, new ?request=.
  await page.evaluate((url) => {
    window.history.pushState({}, '', url);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, `/project/${projectId}/diff?request=${second.id}`);
  await expect(page).toHaveURL(new RegExp(`request=${second.id}`));
  await expect(page.locator('.diff-table tr').first()).toBeVisible();
  await expect(page.getByTestId('diff-done')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Accept all' })).toBeEnabled();
});
