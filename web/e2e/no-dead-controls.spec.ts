/**
 * ui-integration — step 9 «пустышки» (05_integration_e2e.md).
 * Every visible button / [role=button] / select / input on every route must either be disabled with a
 * non-empty title, or do something observable after a click/change: network request, DOM change,
 * URL change, sound (media play / AudioBufferSource.start), download, file chooser, clipboard write,
 * or a confirm()/prompt() (answered «cancel»). Destructive controls are NOT clicked: they must carry
 * a `data-action` attribute (handler marker) — see DESTRUCTIVE below.
 */
import { test, expect, type Page } from '@playwright/test';
import { API } from './ids';

const H = { 'Content-Type': 'application/json' };

/** Text / test-id patterns of destructive controls: never clicked, must expose data-action. */
const DESTRUCTIVE = [
  /удалить|удаление|delete|deletion/i, /^(сбросить|clear) audio/i, /отменить все|cancel all/i,
];
const DESTRUCTIVE_TESTID = [/delete/i, /-del-/i, /mass-reset/, /queue-cancel-all/, /job-cancel-/, /menu-reset/];

type Ctl = {
  path: string; key: string; tag: string; type: string; text: string; testid: string;
  disabled: boolean; readOnly: boolean; title: string; action: string | null; active: boolean; checked: boolean; value: string;
};

const PROBE = `(() => {
  const w = window;
  if (w.__probe) return;
  const p = w.__probe = { net: 0, mut: 0, snd: 0, clip: 0, dlg: 0, blob: 0 };
  const of = w.fetch.bind(w);
  w.fetch = (...a) => { p.net++; return of(...a); };
  const oo = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (...a) { p.net++; return oo.apply(this, a); };
  const op = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function (...a) { p.snd++; return op.apply(this, a); };
  if (w.AudioBufferSourceNode) { const os = AudioBufferSourceNode.prototype.start; AudioBufferSourceNode.prototype.start = function (...a) { p.snd++; return os.apply(this, a); }; }
  w.confirm = () => { p.dlg++; return false; };
  w.prompt = () => { p.dlg++; return null; };
  w.alert = () => { p.dlg++; };
  const ou = URL.createObjectURL; URL.createObjectURL = (...a) => { p.blob++; return ou(...a); };
  try { const oc = navigator.clipboard.writeText.bind(navigator.clipboard); navigator.clipboard.writeText = (t) => { p.clip++; return oc(t).catch(() => {}); }; } catch (e) {}
  const start = () => new MutationObserver((m) => { p.mut += m.length; }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();`;

const ENUM = () => {
  const out: any[] = [];
  const sel = 'button, [role=button], select, input, textarea';
  const xpath = (el: Element): string => {
    const parts: string[] = [];
    let n: Element | null = el;
    while (n && n.nodeType === 1 && n !== document.documentElement) {
      let i = 1; let s = n.previousElementSibling;
      while (s) { if (s.tagName === n.tagName) i++; s = s.previousElementSibling; }
      parts.unshift(`${n.tagName.toLowerCase()}[${i}]`);
      n = n.parentElement;
    }
    return '/html/' + parts.join('/');
  };
  document.querySelectorAll(sel).forEach((el) => {
    const e = el as HTMLInputElement;
    const r = e.getBoundingClientRect();
    const st = getComputedStyle(e);
    if (e.type === 'hidden' || r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) === 0) return;
    const text = (e.innerText || e.getAttribute('aria-label') || e.getAttribute('placeholder') || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 60);
    const testid = e.getAttribute('data-testid') || '';
    out.push({
      path: xpath(e), tag: e.tagName.toLowerCase(), type: (e.getAttribute('type') || '').toLowerCase(), text, testid,
      key: testid ? 't:' + testid : e.tagName.toLowerCase() + ':' + text + ':' + (e.getAttribute('aria-label') || e.getAttribute('name') || ''),
      disabled: Boolean(e.disabled) || e.getAttribute('aria-disabled') === 'true', readOnly: Boolean(e.readOnly), title: (e.getAttribute('title') || '').trim(),
      action: e.getAttribute('data-action'), active: e.getAttribute('aria-pressed') === 'true' || e.getAttribute('aria-selected') === 'true' || e.hasAttribute('aria-current') || /(^|\s)(active|on|primary)(\s|$)/.test(e.className || ''), checked: Boolean(e.checked), value: String(e.value ?? ''),
    });
  });
  return out;
};

async function j<T = any>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(API + path, init);
  const t = await res.text();
  if (!res.ok) throw new Error(`${res.status} ${path} ${t.slice(0, 200)}`);
  return (t ? JSON.parse(t) : {}) as T;
}

let pid = '';
let cid = '';
let settingsBefore: Record<string, unknown> = {};

test.beforeAll(async () => {
  settingsBefore = await j('/api/v1/settings');
  await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify({ xai_enabled: true }) });
  const p = await j<any>('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name: 'Пустышки (e2e)' }) });
  pid = p.id;
  await j(`/api/v1/projects/${pid}/import`, {
    method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ text: 'Сцена 1. Сад\nАнна: Доброе утро, сегодня тихо.\nБорис: Пойдём к реке, пока все спят.\nАнна: Подожди меня у калитки.\n', fmt: 'txt' }),
  });
  const job = await j<any>(`/api/v1/projects/${pid}/generate`, { method: 'POST', headers: H, body: JSON.stringify({ scope: 'project', target_ids: [], force: true }) });
  for (let i = 0; i < 100; i++) { const s = await j<any>(`/api/v1/jobs/${job.id}`); if (s.status === 'done') break; await new Promise((r) => setTimeout(r, 100)); }
  cid = (await j<any[]>(`/api/v1/projects/${pid}/characters`))[0].id;
});

test.afterAll(async () => {
  // Restore global state the clicks may have changed (settings toggles, paused queue).
  const keep: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(settingsBefore)) if (v === null || ['string', 'number', 'boolean'].includes(typeof v)) keep[k] = v;
  await fetch(API + '/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify(keep) }).catch(() => {});
  const st = await j<any>('/api/v1/queue/state').catch(() => ({ paused: false }));
  if (st.paused) await fetch(API + '/api/v1/queue/resume', { method: 'POST' });
});

const ROUTES: Array<[string, () => string]> = [
  ['dashboard', () => '/'],
  ['dashboard-empty', () => '/?empty=1'],
  ['import', () => '/import'],
  ['voices', () => '/voices'],
  ['queue', () => '/queue'],
  ['settings-xai', () => '/settings?tab=xai'],
  ['settings-general', () => '/settings?tab=general'],
  ['settings-modules', () => '/settings?tab=modules'],
  ['about', () => '/about'],
  ['editor', () => `/project/${pid}`],
  ['editor-preview', () => `/project/${pid}/preview`],
  ['diff', () => `/project/${pid}/diff`],
  ['timeline', () => `/project/${pid}/timeline`],
  ['character', () => `/project/${pid}/character/${cid}`],
];

async function open(page: Page, url: string) {
  await page.goto(url, { waitUntil: 'networkidle' }).catch(() => {});
  await page.waitForTimeout(250);
  await page.evaluate(() => { const p = (window as any).__probe; p.net = 0; p.mut = 0; p.snd = 0; p.clip = 0; p.dlg = 0; p.blob = 0; });
}

function isDestructive(c: Ctl): boolean {
  return DESTRUCTIVE.some((re) => re.test(c.text)) || DESTRUCTIVE_TESTID.some((re) => re.test(c.testid));
}

for (const [name, url] of ROUTES) {
  test(`no dead controls: ${name}`, async ({ page }) => {
    test.setTimeout(600_000);
    await page.addInitScript(PROBE);
    let extra = 0;
    page.on('download', () => { extra++; });
    page.on('filechooser', () => { extra++; });
    page.on('popup', () => { extra++; });
    page.on('dialog', (d) => { extra++; void d.dismiss(); });

    await open(page, url());
    const all: Ctl[] = await page.evaluate(ENUM);
    expect(all.length, `${name}: no controls found`).toBeGreaterThan(0);
    const dead: string[] = [];
    const report: string[] = [];
    const seen = new Set<string>();

    for (const c of all) {
      if (seen.has(c.key) && !c.testid) continue; // repeated identical rows (list items) — check the first
      seen.add(c.key);
      const label = `${c.tag}${c.type ? '[' + c.type + ']' : ''} «${c.text}»${c.testid ? ' #' + c.testid : ''}`;
      if (c.disabled) {
        if (!c.title) dead.push(`${label}: disabled without title`);
        report.push(`disabled | ${label} | ${c.title}`);
        continue;
      }
      if (c.readOnly) {
        if (!c.title) dead.push(`${label}: read-only field without title`);
        report.push(`read-only (display) | ${label} | ${c.title}`);
        continue;
      }
      if (isDestructive(c)) {
        if (!c.action) dead.push(`${label}: destructive control without data-action`);
        report.push(`destructive (not clicked) | ${label} | data-action=${c.action}`);
        continue;
      }
      await open(page, url());
      const before = page.url();
      const loc = page.locator(`xpath=${c.path}`);
      if (!(await loc.count()) || !(await loc.isVisible().catch(() => false))) { report.push(`unstable (skipped) | ${label}`); continue; }
      extra = 0;
      const h = await loc.elementHandle();
      if (!h) { report.push(`unstable (skipped) | ${label}`); continue; }
      let how = 'click';
      let valueKept = false;
      try {
        if (c.tag === 'select') {
          how = 'select';
          const opts = await loc.locator('option').evaluateAll((os) => os.map((o) => (o as HTMLOptionElement).value));
          const next = opts.find((v) => v !== c.value);
          if (next === undefined) { report.push(`single-option select | ${label}`); continue; }
          await loc.selectOption(next);
          await page.waitForTimeout(150);
          valueKept = (await h.evaluate((el) => (el as HTMLSelectElement).value)) === next;
        } else if ((c.tag === 'input' && !['checkbox', 'radio', 'button', 'submit', 'file', 'range'].includes(c.type)) || c.tag === 'textarea') {
          how = 'type';
          const v = c.type === 'number' ? String((Number(c.value) || 0) + 1) : (c.value || '') + 'ё';
          await loc.fill(v);
          await page.waitForTimeout(150);
          valueKept = (await h.evaluate((el) => (el as HTMLInputElement).value)) === v;
        } else if (c.tag === 'input' && c.type === 'range') {
          how = 'range';
          const v = await loc.evaluate((el: HTMLInputElement) => {
            const min = Number(el.min || 0), max = Number(el.max || 100);
            const step = Number(el.step) || 1;
            const cur = Number(el.value);
            const next = cur + step <= max ? cur + step : cur - step;
            const d = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
            d?.set?.call(el, String(next));
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            return String(next);
          });
          await page.waitForTimeout(150);
          valueKept = Number(await h.evaluate((el) => (el as HTMLInputElement).value)) === Number(v);
        } else if (c.tag === 'input' && (c.type === 'checkbox' || c.type === 'radio')) {
          how = 'toggle';
          await loc.click({ timeout: 5000 });
          await page.waitForTimeout(150);
          valueKept = (await h.evaluate((el) => (el as HTMLInputElement).checked)) !== c.checked;
        } else {
          await loc.click({ timeout: 5000 });
        }
      } catch (e) {
        report.push(`not interactable (skipped) | ${label} | ${(e as Error).message.split('\n')[0]}`);
        continue;
      }
      await page.waitForTimeout(450);
      const p = await page.evaluate(() => ({ ...(window as any).__probe })).catch(() => ({ net: 0, mut: 0, snd: 0, clip: 0, dlg: 0, blob: 0 }));
      const urlChanged = page.url() !== before;
      const effects = [
        p.net && 'network', p.mut && 'dom', urlChanged && 'url', p.snd && 'sound', p.clip && 'clipboard',
        p.dlg && 'confirm', p.blob && 'blob', extra && 'download/filechooser', valueKept && 'state',
      ].filter(Boolean);
      if (!effects.length && ((how === 'click' && c.active) || (how === 'toggle' && c.type === 'radio' && c.checked))) {
        report.push(`active state (idempotent) | ${label}`);
        continue;
      }
      if (!effects.length) dead.push(`${label}: ${how} had no effect`);
      report.push(`${effects.length ? 'works' : 'DEAD'} | ${label} | ${how} → ${effects.join(',') || '—'}`);
    }
    console.log(`[controls:${name}]\n` + report.join('\n'));
    expect(dead, `${name}: dead controls`).toEqual([]);
  });
}
