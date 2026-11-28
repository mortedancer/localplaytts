/**
 * pc-run-fixes-9 criterion 11: after a reload with an active ticket the card is back, polling
 * goes on past 60 s and no «Истекло время ожидания» appears; when the ticket is parsed the
 * Diff opens. Plus the card's actions (reparse / retry with a fresh confirmation / settle).
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/store/AppState', () => ({
  useAppState: () => ({ settings: { module_enabled: true, skip_confirm_below_tokens: 0, system_prompt_style: 'balanced' }, patchSettings: vi.fn() }),
}));

import XaiMarkupLauncher from './XaiMarkupLauncher';
import XaiTicketCard, { fmtElapsed } from './XaiTicketCard';

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const base = { id: 'tkt12345abcdef', project_id: 'p1', mode: 'full', estimated_cost: 0.444, elapsed_s: 5, est_wait_s: 1600 };

beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: false }); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('xAI ticket card', () => {
  it('reload with an active ticket: card again, polls past 60 s without giving up, then opens the Diff', async () => {
    let polls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/xai/tickets')) return json(200, [{ ...base, status: 'waiting', active: true, status_text: 'Ответ xAI ещё готовится, ждём', transport: 'chunks', chunk_total: 12, chunks_done: 3, chunk_index: 4 }]);
      if (url.endsWith('/xai/requests/tkt12345abcdef')) {
        polls += 1;
        const done = polls > 40;     // ~100 s of polling at 2.5 s
        return json(200, done
          ? { ...base, status: 'sent', active: false, status_text: 'done', transport: 'chunks', chunk_total: 12, chunks_done: 12, result: { diff: [] } }
          : { ...base, status: 'waiting', active: true, status_text: 'Ответ xAI ещё готовится, ждём', transport: 'chunks', chunk_total: 12, chunks_done: 3 + Math.floor(polls / 5), elapsed_s: 5 + polls * 2.5 });
      }
      return json(404, { detail: url });
    });
    vi.stubGlobal('fetch', fetchMock);
    render(
      <MemoryRouter initialEntries={['/project/p1']}>
        <Routes>
          <Route path="/project/p1" element={<XaiMarkupLauncher projectId="p1" lineIds={[]} mode="full" />} />
          <Route path="/project/p1/diff" element={<div data-testid="diff-page">diff</div>} />
        </Routes>
      </MemoryRouter>,
    );
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    expect(screen.getByTestId('xai-ticket-card')).toBeTruthy();
    expect(screen.getByTestId('xai-ticket-id').textContent).toBe('#tkt12345');
    expect(screen.getByTestId('xai-ticket-note').textContent).toContain('You can close this page');
    expect(screen.getByTestId('xai-ticket-chunks').textContent).toContain('of 12');
    await act(async () => { await vi.advanceTimersByTimeAsync(70_000); });   // past the old 60 s limit
    expect(polls).toBeGreaterThan(24);
    expect(screen.queryByText(/Истекло время ожидания/)).toBeNull();
    expect(screen.getByTestId('xai-ticket-card').getAttribute('data-status')).toBe('waiting');
    await act(async () => { await vi.advanceTimersByTimeAsync(40_000); });
    expect(screen.getByTestId('diff-page')).toBeTruthy();
  });

  it('unknown outcome: Russian text, possibly-charged row, retry needs a fresh confirmation', async () => {
    const calls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(`${init?.method || 'GET'} ${url}`);
      if (url.endsWith('/retry')) return json(409, { detail: 'confirmation required', request: { ...base, id: 'new1', status: 'pending_confirm', attempt: 2 } });
      if (url.endsWith('/new1/confirm')) return json(202, { ...base, id: 'new1', status: 'queued', attempt: 2, active: true });
      if (url.endsWith('/settle')) return json(200, { ...base, status: 'transport_error_unknown', spend_state: 'settled', possibly_spent_usd: 0 });
      return json(404, {});
    }));
    const onTicket = vi.fn();
    render(<XaiTicketCard ticket={{ ...base, status: 'transport_error_unknown', error: 'ReadTimeout: x', spend_state: 'possible', possibly_spent_usd: 0.44 }} onTicket={onTicket} onOpenDiff={vi.fn()} />);
    expect(screen.getByTestId('xai-ticket-status').textContent).toContain('The request may have been accepted and billed');
    expect(screen.getByTestId('xai-ticket-status').textContent).not.toContain('ReadTimeout');
    expect(screen.getByTestId('xai-ticket-maybe-spent').textContent).toMatch(/\$0\.440? may have been charged/);
    await act(async () => { fireEvent.click(screen.getByTestId('xai-ticket-retry')); await vi.advanceTimersByTimeAsync(1); });
    expect(calls.some((c) => c.includes('/confirm'))).toBe(false);          // nothing sent yet
    expect(screen.getByTestId('xai-ticket-retry-confirm').textContent).toContain('new paid request');
    await act(async () => { fireEvent.click(screen.getByTestId('xai-ticket-retry-ok')); await vi.advanceTimersByTimeAsync(1); });
    expect(onTicket).toHaveBeenCalledWith(expect.objectContaining({ id: 'new1', attempt: 2 }));
    await act(async () => { fireEvent.click(screen.getByTestId('xai-ticket-settle-0')); await vi.advanceTimersByTimeAsync(1); });
    expect(calls.some((c) => c.startsWith('POST') && c.endsWith('/settle'))).toBe(true);
  });

  it('parse error offers the free reparse', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(200, { ...base, status: 'sent', result: { diff: [] } })));
    const onTicket = vi.fn();
    render(<XaiTicketCard ticket={{ ...base, status: 'parse_error' }} onTicket={onTicket} onOpenDiff={vi.fn()} />);
    await act(async () => { fireEvent.click(screen.getByTestId('xai-ticket-reparse')); await vi.advanceTimersByTimeAsync(1); });
    expect(onTicket).toHaveBeenCalledWith(expect.objectContaining({ status: 'sent' }));
    expect(fmtElapsed(125)).toBe('2 min 05 s');
  });
  it('xai-degen-fix: a stopped part shows why, in the page language (ru here, en otherwise)', () => {
    const ticket = {
      ...base, status: 'partial', transport: 'chunks', chunk_total: 36, chunks_done: 35, chunks_failed: 1,
      error_en: 'Done 35 of 36 parts. Stopped: part 15 — xAI answer is unusable: the model degenerated (endless whitespace or repeats). The automatic retry failed too, so this part is stopped.',
      error_ru: 'Готово 35 из 36 частей. Остановлены: часть 15 — Ответ xAI непригоден: модель выродилась (бесконечные пробелы или повторы). Автоповтор тоже не помог, часть остановлена.',
      failed_parts: [{ chunk_index: 15, error_code: 'degenerate',
        error_en: 'xAI answer is unusable: the model degenerated (endless whitespace or repeats). The automatic retry failed too, so this part is stopped.',
        error_ru: 'Ответ xAI непригоден: модель выродилась (бесконечные пробелы или повторы). Автоповтор тоже не помог, часть остановлена.' }],
    };
    document.documentElement.lang = 'ru';
    const { unmount } = render(<XaiTicketCard ticket={ticket as never} onTicket={vi.fn()} onOpenDiff={vi.fn()} />);
    expect(screen.getByTestId('xai-ticket-status').textContent).toContain('Автоповтор тоже не помог');
    expect(screen.getByTestId('xai-ticket-failed-part').textContent).toContain('выродилась');
    unmount();
    document.documentElement.lang = 'en';
    render(<XaiTicketCard ticket={ticket as never} onTicket={vi.fn()} onOpenDiff={vi.fn()} />);
    expect(screen.getByTestId('xai-ticket-status').textContent).toContain('automatic retry failed too');
    expect(screen.getByTestId('xai-ticket-failed-part').textContent).toContain('degenerated');
    document.documentElement.lang = 'ru';
  });

  it('xai-degen-fix: failed_parse (a single request) is a failure with a Retry button', () => {
    document.documentElement.lang = 'en';
    render(<XaiTicketCard ticket={{ ...base, status: 'failed_parse', error_code: 'truncated', error_en: 'xAI answer is unusable: the answer was cut off (the JSON is not closed).', error_ru: 'x' } as never}
      onTicket={vi.fn()} onOpenDiff={vi.fn()} />);
    expect(screen.getByTestId('xai-ticket-status').textContent).toContain('cut off');
    expect(screen.getByTestId('xai-ticket-retry')).toBeInTheDocument();
    document.documentElement.lang = 'ru';
  });

  it('pc10 (review #5): an active card folds into a pill and unfolds', () => {
    render(<XaiTicketCard ticket={{ ...base, status: 'submitted', status_text: 'ждём xAI' } as never} onTicket={() => undefined} onOpenDiff={() => undefined} />);
    expect(screen.queryByTestId('xai-ticket-close')).toBeNull();          // active: cannot be closed
    fireEvent.click(screen.getByTestId('xai-ticket-fold'));
    const pill = screen.getByTestId('xai-ticket-folded');
    expect(pill).toHaveTextContent('xAI: ждём xAI');
    expect(screen.queryByTestId('xai-ticket-card')).toBeNull();
    fireEvent.click(pill);
    expect(screen.getByTestId('xai-ticket-card')).toBeInTheDocument();
  });
});
