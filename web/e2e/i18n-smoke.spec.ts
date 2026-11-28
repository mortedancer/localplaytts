import { test, expect } from '@playwright/test';
import { e2eLocale } from './i18n';
import { readIds } from './ids';

/**
 * SPEC §3.5: default en project plus a ru smoke — dashboard, language switch,
 * and one editor dialog.
 */
test.describe('i18n smoke', () => {
  test('dashboard and settings language switch', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByTestId('dashboard').or(page.getByTestId('dashboard-empty'))).toBeVisible({ timeout: 20_000 });
    await expect(page).toHaveTitle(/LocalPlayTTS/);
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');

    await page.goto('/settings?tab=general');
    await expect(page.getByTestId('settings-tab-general')).toBeVisible({ timeout: 15_000 });
    const sw = page.getByTestId('ui-locale-switch');
    await expect(sw).toBeVisible();

    // Missing ui_locale defaults to en; Playwright's browser locale does not override it.
    await expect(page.getByTestId('ui-locale-en')).toBeChecked();
    await expect(sw).toContainText('Interface language');

    await page.getByTestId('ui-locale-ru').click();
    await expect(page.getByTestId('ui-locale-ru')).toBeChecked();
    await expect(sw).toContainText('Язык интерфейса');
    await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
    await expect(page).toHaveTitle(/ПьесаОзвучка|LocalPlayTTS/);

    await page.getByTestId('ui-locale-en').click();
    await expect(page.getByTestId('ui-locale-en')).toBeChecked();
    await expect(sw).toContainText('Interface language');
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  });

  test('editor add-scenes dialog follows the UI locale', async ({ page }, info) => {
    const loc = e2eLocale(info);
    const ids = readIds();

    await page.goto('/settings?tab=general');
    await expect(page.getByTestId('ui-locale-switch')).toBeVisible({ timeout: 15_000 });
    await page.getByTestId(`ui-locale-${loc}`).click();
    await expect(page.getByTestId(`ui-locale-${loc}`)).toBeChecked();

    await page.goto(`/project/${ids.projectId}`);
    await expect(page.getByTestId('add-scenes-open')).toBeVisible({ timeout: 20_000 });
    await page.getByTestId('add-scenes-open').click();
    const dialog = page.getByTestId('add-scenes');
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    if (loc === 'ru') {
      await expect(dialog).toContainText(/Добавить сцен/);
    } else {
      await expect(dialog).toContainText(/Add scenes/);
    }
  });
});
