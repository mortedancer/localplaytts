/**
 * pc-run-fixes-9: xAI calls as persistent tickets, end to end against the mock xAI transport
 * (LOCALPLAYTTS_XAI_TRANSPORT=mock, XAI_OFFLINE=1 — no live call possible).
 *  - price dialog shows chunks + wait estimate + «можно закрыть страницу»;
 *  - a slow deferred answer (mock delay) shows the ticket card, survives a page reload and opens
 *    the Diff when parsed;
 *  - the maintainer's 390 flow (load at 1440, then setViewportSize 390): nothing clipped;
 *  - unknown outcome (connection reset after the POST): «могли списать», retry needs a new
 *    confirmation, settle «не списано».
 * Screenshots go to /workspace/drama/ui_plan/pc9_shots/.
 */
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';

const API = process.env.E2E_API_URL || 'http://127.0.0.1:5070';
const SHOTS = process.env.PC9_SHOTS || '/workspace/drama/ui_plan/pc9_shots';
const H = { 'content-type': 'application/json' };
async function j(url: string, init?: RequestInit) { const r = await fetch(API + url, init); if (!r.ok) throw new Error(url + ' ' + r.status + ' ' + await r.text()); return r.json(); }
async function patchSettings(body: Record<string, unknown>) { await j('/api/v1/settings', { method: 'PATCH', headers: H, body: JSON.stringify(body) }); }

const SAMPLE = `АКТ I. Вишнёвый сад
Сцена 1. Детская
Лопахин: Поезд пришёл, слава богу.
Дуняша: Почти два. Уже светло.
Аня: Я так устала от дороги.
Раневская: Детская моя, милый дом.
`;

async function project(name: string, text: string): Promise<string> {
  const p = await j('/api/v1/projects', { method: 'POST', headers: H, body: JSON.stringify({ name }) });
  const fd = new FormData();
  fd.append('text', text);
  fd.append('fmt', 'txt');
  const r = await fetch(`${API}/api/v1/projects/${p.id}/import`, { method: 'POST', body: fd });
  if (!r.ok) throw new Error('import ' + r.status);
  return p.id;
}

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

async function launch(page: Page, pid: string) {
  await page.goto(`/project/${pid}`, { waitUntil: 'networkidle' });
  await expect(page.getByTestId('xai-markup-launch')).toBeEnabled();
  await page.getByTestId('xai-markup-launch').click();
  await expect(page.getByTestId('xai-confirm-dialog')).toBeVisible();
}

const shot = (page: Page, name: string) => page.screenshot({ path: `${SHOTS}/${name}.png` });

test.beforeAll(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  await patchSettings({ xai_enabled: true, xai_confirm_threshold_usd: 10, xai_confirm_threshold_tokens: 10_000_000,
    xai_poll_initial_s: 0.5, xai_poll_max_s: 1, xai_mock_delay_s: null, xai_mock_fail_submit: false });
});
test.afterAll(async () => {
  await patchSettings({ xai_mock_delay_s: null, xai_mock_fail_submit: false, xai_poll_initial_s: 2, xai_poll_max_s: 30 });
});

test('price dialog: chunks, wait estimate, may-close note (1440 and 390)', async ({ page }) => {
  const lines = Array.from({ length: 100 }, (_, i) => `${i % 2 ? 'Аня' : 'Лопахин'}: Реплика номер ${i + 1}, довольно длинная, чтобы оценка была заметной.`).join('\n');
  const pid = await project('Длинная сцена (pc9)', `Сцена 1. Сад\n${lines}\n`);
  await launch(page, pid);
  await expect(page.getByTestId('xai-confirm-chunks')).toContainText('2');
  await expect(page.getByTestId('xai-confirm-wait-time')).not.toHaveText('');
  await expect(page.getByTestId('xai-confirm-wait-note')).toContainText('закрыть');
  await shot(page, '01_price_dialog_1440');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  expect(await clipped(page)).toEqual([]);
  await shot(page, '02_price_dialog_390');
  await page.getByTestId('xai-confirm-submit').scrollIntoViewIfNeeded();
  await expect(page.getByTestId('xai-confirm-submit')).toBeInViewport();
  await page.getByRole('button', { name: 'Отмена' }).click();
  await expect(page.getByTestId('xai-confirm-dialog')).toHaveCount(0);
});

test('slow answer: ticket card, survives reload, Diff opens when parsed; one paid call', async ({ page }) => {
  await patchSettings({ xai_mock_delay_s: 8 });
  const pid = await project('Вишнёвый сад (pc9 ticket)', SAMPLE);
  await launch(page, pid);
  await page.getByTestId('xai-confirm-submit').click();
  const card = page.getByTestId('xai-ticket-card');
  await expect(card).toBeVisible();
  await expect(card).toHaveAttribute('data-status', /queued|sending|submitted|waiting/);
  await expect(page.getByTestId('xai-ticket-note')).toContainText('Можно закрыть страницу');
  await expect(page.getByTestId('xai-ticket-id')).toContainText('#');
  await shot(page, '03_ticket_card_waiting_1440');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(card).toBeVisible();
  await expect(card).toHaveAttribute('data-status', /submitted|waiting|received/);
  await shot(page, '04_ticket_card_after_reload_1440');
  await page.waitForURL(new RegExp(`/project/${pid}/diff\\?request=`), { timeout: 40_000 });
  await expect(page.locator('.diff-table tr').first()).toBeVisible();
  await shot(page, '05_diff_after_ticket_1440');
  const tickets = await j(`/api/v1/projects/${pid}/xai/tickets`);
  expect(tickets.length).toBe(1);
  expect(tickets[0].status).toBe('sent');
  expect(tickets[0].xai_request_id).toBeTruthy();
  expect(tickets[0].raw_saved).toBe(true);
  expect(tickets[0].attempt ?? 1).toBe(1);
  await patchSettings({ xai_mock_delay_s: null });
});

test("the maintainer's 390 flow: card loaded at 1440 still fits at 390", async ({ page }) => {
  await patchSettings({ xai_mock_delay_s: 8 });
  const pid = await project('Вишнёвый сад (pc9 390)', SAMPLE);
  await launch(page, pid);
  await page.getByTestId('xai-confirm-submit').click();
  await expect(page.getByTestId('xai-ticket-card')).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  expect(await clipped(page)).toEqual([]);
  const box = (await page.getByTestId('xai-ticket-card').boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  await shot(page, '06_ticket_card_390');
  await page.waitForURL(new RegExp(`/project/${pid}/diff\\?request=`), { timeout: 40_000 });
  await patchSettings({ xai_mock_delay_s: null });
});

test('unknown outcome: «могли списать», no automatic resend, retry needs a new confirmation, settle', async ({ page }) => {
  await patchSettings({ xai_mock_fail_submit: true });
  const pid = await project('Вишнёвый сад (pc9 unknown)', SAMPLE);
  await launch(page, pid);
  await page.getByTestId('xai-confirm-submit').click();
  const card = page.getByTestId('xai-ticket-card');
  await expect(card).toHaveAttribute('data-status', 'transport_error_unknown', { timeout: 20_000 });
  await expect(page.getByTestId('xai-ticket-status')).toContainText('мог быть принят');
  await expect(page.getByTestId('xai-ticket-maybe-spent')).toContainText('могли списать');
  await page.getByTestId('xai-ticket-check').click();      // no request_id → only console.x.ai can tell
  await expect(page.getByTestId('xai-ticket-console')).toBeVisible();
  await shot(page, '07_unknown_outcome_1440');
  const usage = await j(`/api/v1/projects/${pid}/xai/usage`);
  expect(usage.possibly_spent_usd).toBeGreaterThan(0);
  // nothing was resent automatically
  await page.waitForTimeout(2500);
  let tickets = await j(`/api/v1/projects/${pid}/xai/tickets`);
  expect(tickets.length).toBe(1);
  await page.getByTestId('xai-ticket-retry').click();
  await expect(page.getByTestId('xai-ticket-retry-confirm')).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  expect(await clipped(page)).toEqual([]);
  await shot(page, '08_unknown_outcome_retry_390');
  tickets = await j(`/api/v1/projects/${pid}/xai/tickets`);
  // «Повторить» only prepares a new estimated ticket waiting for a fresh confirmation — nothing sent
  expect(tickets.length).toBe(2);
  const fresh = tickets.find((t: { id: string }) => t.id !== tickets.find((x: { status: string }) => x.status === 'transport_error_unknown').id);
  expect(fresh.status).toBe('pending_confirm');
  expect(fresh.attempt).toBe(2);
  expect(fresh.xai_request_id ?? null).toBeNull();
  expect(fresh.sent_at ?? null).toBeNull();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByTestId('xai-ticket-settle-0').click();
  await expect(page.getByTestId('xai-ticket-maybe-spent')).toHaveCount(0);
  const after = await j(`/api/v1/projects/${pid}/xai/usage`);
  expect(after.possibly_spent_usd).toBe(0);
  await patchSettings({ xai_mock_fail_submit: false });
});
