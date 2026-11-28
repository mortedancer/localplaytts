import { test, expect } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readIds } from './ids';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SHOTS = path.join(root, 'shots');

async function snap(page: import('@playwright/test').Page, file: string) {
  await page.waitForTimeout(250);
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  await page.screenshot({ path: path.join(SHOTS, file), fullPage: false, animations: 'disabled' });
  await expect(page).toHaveTitle(/ПьесаОзвучка|LocalPlayTTS/);
}

test.describe('desktop 1440x900 screenshots', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('dashboard', async ({ page }) => {
    await page.goto('/', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible();
    await expect(page.getByText('Вишнёвый сад').first()).toBeVisible({ timeout: 10_000 });
    await snap(page, 'dashboard.png');
  });

  test('dashboard-empty', async ({ page }) => {
    await page.goto('/?empty=1', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="dashboard-empty"]')).toBeVisible();
    await snap(page, 'dashboard-empty.png');
  });

  test('import', async ({ page }) => {
    await page.goto('/import', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible();
    await snap(page, 'import.png');
  });

  test('editor', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="editor"]')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('Доброе утро')).toBeVisible();
    await snap(page, 'editor.png');
  });

  test('editor-preview', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/preview`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="editor-preview"]')).toBeVisible({ timeout: 15_000 });
    await snap(page, 'editor-preview.png');
  });

  test('confirm', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}?confirm=1`, { waitUntil: 'networkidle' });
    await expect(page.getByTestId('xai-confirm-dialog')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('xai-confirm-dialog')).toContainText(/grok-4\.3/);
    await expect(page.getByTestId('xai-confirm-dialog')).toContainText(/1\.25|short context|cached|за 1M/i);
    await snap(page, 'confirm.png');
  });

  test('diff', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/diff`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible({ timeout: 15_000 });
    await snap(page, 'diff.png');
  });

  test('timeline', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/timeline`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="timeline"]')).toBeVisible({ timeout: 15_000 });
    // LUFS lives in the mix-settings popover (closed by default — same on 180ed9d)
    await page.getByTestId('header-settings').click();
    await expect(page.getByTestId('mix-settings')).toBeVisible();
    await expect(page.getByText('LUFS')).toBeVisible();
    await snap(page, 'timeline.png');
  });

  test('export', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/timeline`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="timeline"]')).toBeVisible({ timeout: 15_000 });
    await page.getByRole('button', { name: /Export/ }).click();
    await expect(page.getByTestId('export-dialog')).toBeVisible();
    await expect(page.getByText('Include audio in the ZIP')).toBeVisible();
    await expect(page.getByText('Include the markup service log')).toBeVisible();
    await snap(page, 'export.png');
  });

  test('character', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/character/${ids.characterId}`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="character"]')).toBeVisible({ timeout: 15_000 });
    await snap(page, 'character.png');
  });

  test('voice-modes', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}/character/${ids.characterId}`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="character"]')).toBeVisible({ timeout: 15_000 });
    // The mode chips are role=radio (same markup on 180ed9d); accessible name includes the tech label.
    await expect(page.getByRole('radio', { name: /CustomVoice/ })).toBeVisible();
    await expect(page.getByRole('radio', { name: /Base clone/ })).toBeVisible();
    await expect(page.getByRole('radio', { name: /VoiceDesign/ })).toBeVisible();
    await page.getByRole('radio', { name: /VoiceDesign/ }).click();
    await expect(page.getByTestId('char-desc')).toBeVisible();
    await snap(page, 'voice-modes.png');
  });

  test('voices', async ({ page }) => {
    await page.goto('/voices', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible();
    await snap(page, 'voices.png');
  });

  test('queue', async ({ page }) => {
    await page.goto('/queue', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible();
    await snap(page, 'queue.png');
  });

  test('settings', async ({ page }) => {
    await page.goto('/settings', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible();
    await expect(page.getByRole('button', { name: 'Free GPU memory' }).first()).toBeVisible();
    await snap(page, 'settings.png');
  });

  test('gpu-free', async ({ page }) => {
    await page.goto('/settings', { waitUntil: 'networkidle' });
    await expect(page.getByRole('button', { name: 'Free GPU memory' }).first()).toBeVisible();
    await page.getByRole('button', { name: 'Free GPU memory' }).first().click();
    await expect(page.getByText('no data').first()).toBeVisible({ timeout: 10_000 });
    await snap(page, 'gpu-free.png');
  });

  test('flow', async ({ page }) => {
    const ids = readIds();
    await page.addInitScript((id: string) => {
      localStorage.setItem('localplaytts.lastProjectId', id);
    }, ids.projectId);
    await page.goto('/about', { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen]').first()).toBeVisible();
    const hrefs = await page.locator('a').evaluateAll((els) => els.map((e) => e.getAttribute('href') || ''));
    expect(hrefs.some((h) => h.includes('/project/cherry'))).toBeFalsy();
    expect(hrefs.some((h) => h.includes(`/project/${ids.projectId}`))).toBeTruthy();
    await snap(page, 'flow.png');
  });
});

test.describe('phone portrait', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test('dashboard', async ({ page }) => {
    await page.goto('/', { waitUntil: 'networkidle' });
    await snap(page, 'dashboard-phone.png');
  });

  test('editor', async ({ page }) => {
    const ids = readIds();
    await page.goto(`/project/${ids.projectId}`, { waitUntil: 'networkidle' });
    await expect(page.locator('[data-screen="editor"]')).toBeVisible({ timeout: 15_000 });
    await snap(page, 'editor-phone.png');
  });

  test('settings', async ({ page }) => {
    await page.goto('/settings', { waitUntil: 'networkidle' });
    await expect(page.getByRole('button', { name: 'Free GPU memory' }).first()).toBeVisible();
    await snap(page, 'settings-phone.png');
  });
});
