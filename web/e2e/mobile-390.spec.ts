/**
 * §13.6 #1/#2 regression, the maintainer's exact flow (pc_run_2711c smoke6.mjs): the page is opened at
 * 1440×900, then setViewportSize(390×844), then «Голоса» and a character profile are opened with
 * «До утра» scene 1 data. scrollWidth stayed 390 while content was clipped (overflow hidden), so
 * every visible element's box is checked against the viewport. The footer must stay one line.
 */
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const API = process.env.E2E_API_URL || 'http://127.0.0.1:4940';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const H = { 'content-type': 'application/json' };
async function j(url: string, init?: RequestInit) { const r = await fetch(API + url, init); if (!r.ok) throw new Error(url + ' ' + r.status); return r.json(); }

async function clipped(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const W = window.innerWidth;
    const out: string[] = [];
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      const r = (el as HTMLElement).getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right <= W + 1 && r.left >= -1) continue;
      let p = el.parentElement, scroller = false;
      while (p) { const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll') { scroller = true; break; } p = p.parentElement; }
      if (scroller) continue;
      out.push(`${el.tagName.toLowerCase()}#${(el as HTMLElement).dataset.testid || ''} [${Math.round(r.left)}..${Math.round(r.right)}] «${(el.textContent || '').trim().slice(0, 30)}»`);
    }
    return out;
  });
}

test('390 px after a 1440 load: «Голоса», profile, project, voices wizard fit; footer one line', async ({ page }) => {
  const p = await j('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: 'До утра (390)' }) });
  const fd = new FormData();
  fd.append('file', new Blob([fs.readFileSync(path.join(HERE, 'fixtures', 'do_utra_scene1.txt'))]), 'do_utra_scene1.txt');
  fd.append('fmt', 'txt');
  expect((await fetch(`${API}/api/v1/projects/${p.id}/import`, { method: 'POST', body: fd })).ok).toBeTruthy();
  const chars = await j(`/api/v1/projects/${p.id}/characters`);
  const fedor = chars.find((c: { name: string }) => /Ф[ЁЕ]ДОР/i.test(c.name)) ?? chars[0];
  await j(`/api/v1/projects/${p.id}/characters/${fedor.id}`, { method: 'PATCH', headers: H, body: JSON.stringify({ voice_profile: { mode: 'custom_voice', qwen_speaker: 'Aiden' } }) });
  await page.goto(`/project/${p.id}`);
  await page.waitForLoadState('networkidle');
  await page.setViewportSize({ width: 390, height: 844 });
  const bad: Record<string, string[]> = {};
  for (const url of ['/voices', `/project/${p.id}/character/${fedor.id}`, `/project/${p.id}`, `/project/${p.id}/voices`,
    '/', '/import', '/queue', '/settings', '/settings?tab=general', '/settings?tab=modules', '/about', `/project/${p.id}/timeline`]) {
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.waitForTimeout(300);
    const c = await clipped(page);
    if (c.length) bad[url] = c.slice(0, 8);
    const footer = page.locator('footer.status-bar').first();
    if (await footer.count()) {
      const h = (await footer.boundingBox())!.height;
      if (h > 44) (bad[url] ??= []).push(`footer ${Math.round(h)} px`);
    }
  }
  expect(bad).toEqual({});
  await page.goto(`/project/${p.id}/timeline`, { waitUntil: 'networkidle' });
  await expect(page.getByTestId('timeline-mobile-note')).toBeVisible();
  await page.goto(`/project/${p.id}/character/${fedor.id}`, { waitUntil: 'networkidle' });
  await expect(page.getByTestId('save-profile')).toBeInViewport({ ratio: 1 });
  const modes = page.locator('.voice-modes [role="radio"], .voice-modes button');
  await modes.last().scrollIntoViewIfNeeded();
  await expect(modes.last()).toBeInViewport({ ratio: 1 });
});
