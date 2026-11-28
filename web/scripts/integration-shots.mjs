// ui-integration final shots + horizontal-overflow check.
// Usage (from web/): node scripts/integration-shots.mjs <webBase> <apiBase> <outDir>
// Seeds a mock-TTS project (2 scenes), shoots every section and key states at 1280 and 1920, and checks
// document.documentElement.scrollWidth <= innerWidth on every route at 1280/1366/1440/1600/1920.
import { chromium } from 'playwright';
import fs from 'node:fs';

const [WEB, API, OUT] = process.argv.slice(2);
fs.mkdirSync(OUT, { recursive: true });
const H = { 'Content-Type': 'application/json' };
const j = async (p, init) => { const r = await fetch(API + p, init); const t = await r.text(); if (!r.ok) throw new Error(r.status + ' ' + p + ' ' + t); return t ? JSON.parse(t) : {}; };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ xai_enabled: true, xai_confirm_threshold_usd: 10, xai_confirm_threshold_tokens: 10000000 }) });
const p = await j('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: 'The Cherry Orchard (финал)' }) });
const pid = p.id;
const SCRIPT = 'Scene 1. Детская\nРаневская: Детская, милая моя, прекрасная комната… Я тут спала, когда была маленькой.\nГаев: Поезд опоздал на два часа. Каково? Каковы порядки?\nВаря: Солнышко ты моё, весна моя! Как я рада!\nЛопахин: Пришёл поезд, слава богу. Который час?\nScene 2. Гостиная\nРаневская: Неужели это я сижу? Мне хочется прыгать, размахивать руками.\nГаев: А здесь без тебя няня умерла.\nВаря: Мамочка, я так рада, что вы приехали.\nЛопахин: Мне сейчас, в пятом часу утра, в Харьков ехать.\n';
await j(`/api/v1/projects/${pid}/import`, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ text: SCRIPT, fmt: 'txt' }) });
const job = await j(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) });
for (let i = 0; i < 300; i++) { const s = await j(`/api/v1/jobs/${job.id}`); if (['done', 'error', 'cancelled'].includes(s.status)) break; await wait(200); }
// A real (mock-transport) xAI request so the Diff screen has content.
const xr = await j(`/api/v1/projects/${pid}/xai/requests`, { method: 'POST', headers: H, body: JSON.stringify({ mode: 'full', confirm: true }) });
const rid = xr.id || xr.request?.id;
const chars = await j(`/api/v1/projects/${pid}/characters`);

const routes = [
  ['dashboard', '/'], ['dashboard-empty', '/?empty=1'], ['import', '/import'], ['voices', '/voices'], ['queue', '/queue'],
  ['settings', '/settings?tab=xai'], ['settings-general', '/settings?tab=general'], ['settings-modules', '/settings?tab=modules'],
  ['about', '/about'], ['editor', `/project/${pid}`], ['editor-preview', `/project/${pid}/preview`],
  ['diff', `/project/${pid}/diff?request=${rid}`], ['timeline', `/project/${pid}/timeline`], ['character', `/project/${pid}/character/${chars[0].id}`],
];
const overflow = [];
const browser = await chromium.launch({ channel: 'chrome' });
for (const w of [1280, 1366, 1440, 1600, 1920]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: w >= 1600 ? 1080 : 800 }, locale: 'en-US' });
  const page = await ctx.newPage();
  const shoot = [1280, 1920].includes(w);
  for (const [name, path] of routes) {
    await page.goto(WEB + path, { waitUntil: 'networkidle' }).catch(() => {});
    await page.waitForTimeout(500);
    const [sw, iw] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    overflow.push({ width: w, route: name, scrollWidth: sw, innerWidth: iw, ok: sw <= iw });
    if (shoot) await page.screenshot({ path: `${OUT}/${name}_${w}.png` });
  }
  if (shoot) {
    // States: timeline playing 2 s, inspector, export dialog; editor xAI confirm; queue paused; import step 2/3.
    await page.goto(WEB + `/project/${pid}/timeline`, { waitUntil: 'networkidle' });
    await page.waitForTimeout(800);
    await page.getByTestId('transport-play').click();
    await page.waitForTimeout(2000);
    console.log('playhead after 2s', w, await page.getByTestId('mix-playhead').innerText());
    await page.screenshot({ path: `${OUT}/timeline-playing2s_${w}.png` });
    await page.getByTestId('transport-play').click();
    await page.locator('[data-testid^="clip-"][data-start]').first().click();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${OUT}/timeline-inspector_${w}.png` });
    await page.getByTestId('export-btn').click();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${OUT}/export-dialog_${w}.png` });
    await page.goto(WEB + `/project/${pid}`, { waitUntil: 'networkidle' });
    await page.waitForTimeout(400);
    await page.locator('[data-testid^="editor-line-"][data-character]').first().click();
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${OUT}/editor-line-player_${w}.png` });
    await page.getByTestId('xai-markup-launch').first().click().catch(() => {});
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${OUT}/editor-xai-confirm_${w}.png` });
    await page.goto(WEB + '/import', { waitUntil: 'networkidle' });
    await page.getByTestId('import-name').fill('New play');
    await page.getByTestId('import-next').click();
    await page.getByTestId('import-text').fill(SCRIPT).catch(() => {});
    await page.waitForTimeout(900);
    await page.screenshot({ path: `${OUT}/import-preview_${w}.png` });
  }
  await ctx.close();
}
await browser.close();
fs.writeFileSync(`${OUT}/overflow.json`, JSON.stringify(overflow, null, 2));
const bad = overflow.filter((o) => !o.ok);
console.log('overflow checks', overflow.length, 'bad', bad.length, JSON.stringify(bad));
console.log('pid', pid);
process.exit(bad.length ? 2 : 0);
