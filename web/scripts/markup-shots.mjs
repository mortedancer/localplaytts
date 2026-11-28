import { chromium } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const WEB = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:4931';
const API = process.env.E2E_API_URL || 'http://127.0.0.1:4930';
const OUT = process.env.SHOT_DIR || '/workspace/drama/ui_plan/after/markup';
fs.mkdirSync(OUT, { recursive: true });

const SAMPLE = `АКТ I. The Cherry Orchard
Scene 1. Детская
Лопахин: Поезд пришёл, слава богу.
Дуняша: Почти два. Уже светло.
Аня: Я так устала от дороги.
Раневская: Детская моя, милый дом.
`;

const sample = '/tmp/cherry-shot.txt';
fs.writeFileSync(sample, SAMPLE, 'utf8');

await fetch(`${API}/api/v1/settings`, {
  method: 'PATCH',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ xai_enabled: true, xai_confirm_threshold_usd: 10, xai_confirm_threshold_tokens: 10_000_000 }),
});

const browser = await chromium.launch({ channel: 'chrome', args: ['--disable-dev-shm-usage'] });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, locale: 'en-US' });

async function shot(name) {
  const sw = await page.evaluate(() => document.documentElement.scrollWidth);
  const iw = await page.evaluate(() => window.innerWidth);
  if (sw > iw) console.warn(`H-SCROLL ${name}: scrollWidth=${sw} innerWidth=${iw}`);
  else console.log(`ok ${name} scrollWidth=${sw}`);
  await page.screenshot({ path: path.join(OUT, name), fullPage: true });
}

await page.goto(`${WEB}/import`);
await page.getByTestId('import-name').fill('The Cherry Orchard');
await page.locator('textarea.field').first().fill('Parse ролей для постановки.');
await shot('import_step1.png');

await page.getByTestId('import-next').click();
await page.getByTestId('import-file').setInputFiles(sample);
await page.getByTestId('preview-characters').locator('.tag').first().waitFor();
await shot('import_step2.png');

await page.getByTestId('import-next').click();
await page.getByText('How the text is parsed and prepared').waitFor();
await shot('import_step3.png');

await page.getByTestId('import-next').click();
await page.getByText('Character voices').waitFor();
await shot('import_step4.png');

await page.getByTestId('import-create').click();
await page.waitForURL(/\/project\/[^/]+$/);
const projectId = page.url().split('/project/')[1].split(/[?#]/)[0];

await page.getByTestId('xai-markup-launch').click();
await page.getByTestId('xai-confirm-dialog').waitFor();
await shot('xai_confirm.png');

await page.getByTestId('xai-confirm-submit').click();
await page.waitForURL(/\/diff\?request=/);
await page.locator('.diff-table tr').first().waitFor();
await shot('diff.png');

await page.goto(`${WEB}/settings?tab=xai`);
await page.getByTestId('settings-tab-xai').waitFor();
await shot('settings_xai.png');

await page.goto(`${WEB}/settings?tab=general`);
await page.getByTestId('settings-tab-general').waitFor();
await shot('settings_general.png');

await page.goto(`${WEB}/settings?tab=modules`);
await page.getByTestId('settings-tab-modules').waitFor();
await shot('settings_modules.png');

// Confirm no page-level horizontal scroll at 1920 as well (files stay 1280).
await page.setViewportSize({ width: 1920, height: 800 });
for (const route of [`${WEB}/import`, `${WEB}/settings?tab=xai`, `${WEB}/project/${projectId}/diff`]) {
  await page.goto(route);
  await page.waitForTimeout(300);
  const sw = await page.evaluate(() => document.documentElement.scrollWidth);
  const iw = await page.evaluate(() => window.innerWidth);
  if (sw > iw) console.warn(`H-SCROLL 1920 ${route}: scrollWidth=${sw} innerWidth=${iw}`);
  else console.log(`ok 1920 ${route} scrollWidth=${sw}`);
}

await browser.close();
console.log('shots written to', OUT, 'project', projectId);
