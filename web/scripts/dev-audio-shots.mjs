import { chromium } from 'playwright';
import fs from 'node:fs';

const WEB = process.env.WEB || 'http://127.0.0.1:4911';
const API = process.env.API || 'http://127.0.0.1:4910';
const OUT = process.env.OUT || '/workspace/drama/ui_plan/after/audio';
fs.mkdirSync(OUT, { recursive: true });

const j = async (r) => { const t = await r.text(); if (!r.ok) throw new Error(r.status + ' ' + t); return JSON.parse(t); };
const H = { 'Content-Type': 'application/json' };

let projects = await j(await fetch(`${API}/api/v1/projects`));
let p = projects.find((x) => x.name === 'The Cherry Orchard (audit)');
let pid = p?.id;
if (!pid) {
  const created = await j(await fetch(`${API}/api/v1/projects`, { method: 'POST', headers: H, body: JSON.stringify({ name: 'The Cherry Orchard (audit)' }) }));
  pid = created.id;
  const SCRIPT = `Scene 1\nРаневская: Пришёл... Наконец-то ты пришёл.\nГаев: Да, сестра. Видишь, жизнь-то как поворачивается.\nРаневская: Я так устала, Леонид... Так устала.\nЛопахин: Имение продаётся. Нужно решить.\nВаря: Как же так... Destination же мы?\n`;
  await j(await fetch(`${API}/api/v1/projects/${pid}/import`, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ text: SCRIPT, fmt: 'txt' }) }));
  const job = await j(await fetch(`${API}/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) }));
  for (let i = 0; i < 200; i++) {
    const s = await j(await fetch(`${API}/api/v1/jobs/${job.id}`));
    if (['done','error','cancelled'].includes(s.status)) { console.log('job', s.status); break; }
    await new Promise((r) => setTimeout(r, 200));
  }
}
fs.writeFileSync('/tmp/ui-audio-logs/pid.txt', pid);
console.log('pid', pid);

const browser = await chromium.launch({ channel: 'chrome' });
for (const w of [1280, 1920]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: w === 1920 ? 1080 : 800 }, locale: 'en-US' });
  const page = await ctx.newPage();
  await page.goto(`${WEB}/dev/audio/${pid}`, { waitUntil: 'networkidle' }).catch(() => {});
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/dev-audio_${w}.png` });
  const listen = page.getByRole('button', { name: 'Listen' }).first();
  if (await listen.count()) {
    // just show the mini player (don't need sound for the still)
  }
  await page.screenshot({ path: `${OUT}/line-player_${w}.png` });
  await page.getByRole('button', { name: 'Export' }).click();
  await page.getByTestId('export-dialog').waitFor({ timeout: 5000 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/export-dialog_${w}.png` });
  await page.keyboard.press('Escape').catch(() => {});
  await ctx.close();
}
await browser.close();
console.log('dev shots done');
