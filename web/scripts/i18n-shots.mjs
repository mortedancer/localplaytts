/**
 * en + ru screenshots at 390 and 1440 for SPEC §5 / commit 6.
 * Output: /workspace/drama/ui_plan/i18n_shots/<page>_<en|ru>_<390|1440>.png
 *
 * Expects API + vite preview already running:
 *   PLAYWRIGHT_BASE_URL (web), E2E_API_URL (api)
 */
import { chromium } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const BASE = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:5181';
const API = process.env.E2E_API_URL || 'http://127.0.0.1:5180';
const OUT = process.env.I18N_SHOTS_DIR || '/workspace/drama/ui_plan/i18n_shots';
const LOCALES = ['en', 'ru'];
const VIEWPORTS = [
  { w: 1440, h: 900 },
  { w: 390, h: 844 },
];
const H = { 'Content-Type': 'application/json' };

mkdirSync(OUT, { recursive: true });

async function json(res) {
  const text = await res.text();
  if (!res.ok) throw new Error(`${res.status} ${res.url}: ${text}`);
  return JSON.parse(text);
}

async function seed() {
  const existing = await json(await fetch(`${API}/api/v1/projects`));
  for (const p of existing) {
    await fetch(`${API}/api/v1/projects/${p.id}?hard=true&confirm=true`, { method: 'DELETE' });
  }
  const project = await json(await fetch(`${API}/api/v1/projects`, {
    method: 'POST', headers: H, body: JSON.stringify({ name: 'Вишнёвый сад' }),
  }));
  const pid = project.id;
  await json(await fetch(`${API}/api/v1/projects/${pid}/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      text: 'Сцена 1\nАнна: Доброе утро, Иван. Сегодня тихий день.\nИван: Привет, Анна. Пойдём в сад.\nАнна: Хорошо, я скоро буду.\n',
      name: 'Вишнёвый сад',
    }),
  }));
  const chars = await json(await fetch(`${API}/api/v1/projects/${pid}/characters`));
  const characterId = (Array.isArray(chars) ? chars : chars.characters || [])[0]?.id;
  return { projectId: pid, characterId };
}

async function setUiLocale(page, loc) {
  await page.addInitScript((locale) => {
    localStorage.setItem('localplaytts.ui_locale', locale);
  }, loc);
  // Persist on the server too so LocaleProvider does not snap back to settings.ui_locale=en.
  await fetch(`${API}/api/v1/settings`, {
    method: 'PATCH', headers: H, body: JSON.stringify({ ui_locale: loc }),
  });
}

async function metrics(page) {
  return page.evaluate(() => {
    const doc = document.documentElement;
    const vw = doc.clientWidth;
    const clipped = [];
    let scrollStrip = 0;
    for (const el of document.querySelectorAll('button, a.btn, .btn, [role="button"]')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
      if (!(r.right > vw + 1 || r.left < -1)) continue;
      // inside a deliberate horizontal scroller (header-actions strip)? reachable by swipe
      let strip = false;
      for (let p = el.parentElement; p; p = p.parentElement) {
        const ox = getComputedStyle(p).overflowX;
        if (ox === 'auto' || ox === 'scroll') { strip = true; break; }
      }
      if (strip) { scrollStrip++; continue; }
      clipped.push({
        testid: el.getAttribute('data-testid') || '',
        text: (el.textContent || '').trim().slice(0, 80),
        r: { l: Math.round(r.left), t: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) },
      });
    }
    return {
      scrollWidth: doc.scrollWidth,
      clientWidth: doc.clientWidth,
      hScroll: doc.scrollWidth > doc.clientWidth + 1,
      scrollStrip,
      clipped,
    };
  });
}

async function snap(page, name, loc, w) {
  await page.waitForTimeout(250);
  await page.evaluate(async () => { await document.fonts.ready; });
  const file = `${name}_${loc}_${w}.png`;
  const dest = path.join(OUT, file);
  await page.screenshot({ path: dest, fullPage: false, animations: 'disabled' });
  const m = await metrics(page);
  return { file, dest, ...m };
}

const report = [];

const browser = await chromium.launch({ channel: 'chrome' });
const ids = await seed();

for (const loc of LOCALES) {
  for (const { w, h } of VIEWPORTS) {
    const ctx = await browser.newContext({
      viewport: { width: w, height: h },
      locale: loc === 'ru' ? 'ru-RU' : 'en-US',
      timezoneId: 'Europe/Moscow',
      deviceScaleFactor: 1,
      isMobile: w <= 390,
      hasTouch: w <= 390,
    });
    const page = await ctx.newPage();
    await setUiLocale(page, loc);

    const pages = [
      { name: 'dashboard', url: '/', wait: '[data-testid="dashboard"], [data-testid="dashboard-empty"]' },
      { name: 'settings', url: '/settings?tab=general', wait: '[data-testid="ui-locale-switch"]' },
      { name: 'editor', url: `/project/${ids.projectId}`, wait: '[data-screen="editor"]' },
      { name: 'queue', url: '/queue', wait: '[data-screen], [data-testid="queue"]' },
      { name: 'voices', url: '/voices', wait: '[data-screen], [data-testid="voices"]' },
    ];
    if (ids.characterId) {
      pages.push({ name: 'voices_character', url: `/project/${ids.projectId}/character/${ids.characterId}`, wait: '[data-screen="character"]' });
    }

    for (const p of pages) {
      await page.goto(BASE + p.url, { waitUntil: 'networkidle', timeout: 30_000 });
      await page.waitForSelector(p.wait, { timeout: 20_000 });
      report.push({ loc, w, page: p.name, ...(await snap(page, p.name, loc, w)) });
    }

    // Price / ticket dialog if the editor confirm hook is still present.
    try {
      await page.goto(`${BASE}/project/${ids.projectId}?confirm=1`, { waitUntil: 'networkidle', timeout: 20_000 });
      const dlg = page.getByTestId('xai-confirm-dialog');
      if (await dlg.isVisible({ timeout: 5000 }).catch(() => false)) {
        report.push({ loc, w, page: 'confirm', ...(await snap(page, 'confirm', loc, w)) });
      } else {
        report.push({ loc, w, page: 'confirm', skipped: 'dialog not visible' });
      }
    } catch (e) {
      report.push({ loc, w, page: 'confirm', skipped: String(e).slice(0, 200) });
    }

    await ctx.close();
  }
}

await browser.close();
const summaryPath = path.join(OUT, 'shot_metrics.json');
writeFileSync(summaryPath, JSON.stringify(report, null, 2));
const problems = report.filter((r) => r.hScroll || (r.clipped && r.clipped.length));
console.log(JSON.stringify({ out: OUT, count: report.filter((r) => r.file).length, problems }, null, 2));
if (problems.length) {
  console.error('WARN: horizontal scroll or clipped buttons in some shots');
}
