// Usage (from web/): node scripts/ui-shots.mjs <webBase> <apiBase> <outDir>  — seeds a mock-TTS project, shoots all routes at 1280 and 1920, tries timeline play.
// Usage: node audit_shots.mjs <webBase> <apiBase> <outDir>
import { chromium } from 'playwright';
import fs from 'node:fs';
const [WEB, API, OUT] = process.argv.slice(2);
fs.mkdirSync(OUT, { recursive: true });
const j = async (r) => { const t = await r.text(); if (!r.ok) throw new Error(r.status + ' ' + t); return JSON.parse(t); };
const H = { 'Content-Type': 'application/json' };
let projects = await j(await fetch(`${API}/api/v1/projects`));
let pid = projects.find((p) => p.name === 'The Cherry Orchard (audit)')?.id;
if (!pid) {
  const p = await j(await fetch(`${API}/api/v1/projects`, { method: 'POST', headers: H, body: JSON.stringify({ name: 'The Cherry Orchard (audit)' }) }));
  pid = p.id;
  const SCRIPT = `Scene 1\nРаневская: Пришёл... Наконец-то ты пришёл.\nГаев: Да, сестра. Видишь, жизнь-то как поворачивается.\nРаневская: Я так устала, Леонид... Так устала.\nЛопахин: Имение продаётся. Нужно решить.\nВаря: Как же так... Destination же мы?\n`;
  await j(await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ text: SCRIPT, fmt: 'txt' }) }));
  const job = await j(await fetch(`${API}/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) }));
  for (let i = 0; i < 200; i++) { const s = await j(await fetch(`${API}/api/v1/jobs/${job.id}`)); if (['done','error','cancelled'].includes(s.status)) { console.log('job', s.status); break; } await new Promise((r) => setTimeout(r, 200)); }
}
const chars = await j(await fetch(`${API}/api/v1/projects/${pid}/characters`));
const routes = [
  ['dashboard', '/'], ['dashboard-empty', '/?empty=1'], ['import', '/import'], ['voices', '/voices'], ['queue', '/queue'],
  ['settings', '/settings'], ['about', '/about'], ['editor', `/project/${pid}`], ['editor-preview', `/project/${pid}/preview`],
  ['diff', `/project/${pid}/diff`], ['timeline', `/project/${pid}/timeline`], ['character', `/project/${pid}/character/${chars[0]?.id}`],
];
const browser = await chromium.launch({ channel: 'chrome' });
for (const w of [1280, 1920]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: w === 1920 ? 1080 : 800 }, locale: 'en-US' });
  const page = await ctx.newPage();
  for (const [name, path] of routes) {
    await page.goto(WEB + path, { waitUntil: 'networkidle' }).catch(() => {});
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${OUT}/${name}_${w}.png` });
    if (name === 'timeline') {
      const sw = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
      console.log('timeline scrollWidth/innerWidth', w, sw);
      const btn = page.getByRole('button', { name: /Play/ }).first();
      if (await btn.count()) { await btn.click(); await page.waitForTimeout(2000); await page.screenshot({ path: `${OUT}/timeline-playing2s_${w}.png` }); }
      console.log('playhead after 2s:', await page.getByTestId('mix-playhead').textContent().catch(() => '?'));
    }
  }
  await ctx.close();
}
await browser.close();
console.log('pid', pid);
