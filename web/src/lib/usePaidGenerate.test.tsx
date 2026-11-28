import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';

const enqueueGenerate = vi.fn().mockResolvedValue({ id: 'job-1', total_count: 3 });
const estimateGenerate = vi.fn();
vi.mock('@/api/production', async () => {
  const actual = await vi.importActual<typeof import('@/api/production')>('@/api/production');
  return { ...actual, enqueueGenerate: (...a: unknown[]) => enqueueGenerate(...a), estimateGenerate: (...a: unknown[]) => estimateGenerate(...a) };
});
import { usePaidGenerate } from './usePaidGenerate';

function Harness() {
  const g = usePaidGenerate();
  const [res, setRes] = useState('—');
  return (
    <div>
      <button type="button" onClick={() => void g.run('p', 'scene', ['s1'], false, true, 'Voice the whole scene').then((j) => setRes(j ? j.id : 'cancelled'))}>go</button>
      <span data-testid="res">{res}</span>
      {g.dialog}
    </div>
  );
}

describe('pc7: «The whole scene» on runpod_fish — count and price first, one confirm', () => {
  it('paid: shows jobs and price; OK sends the token; cancel sends nothing', async () => {
    estimateGenerate.mockResolvedValue({ paid: true, jobs: 3, usd_total: 0.0123, usd_each: 0.004, lines: 4, paid_lines: 3, free_lines: 1, needs_confirm: true, confirm_token: 'tok-1' });
    render(<Harness />);
    fireEvent.click(screen.getByText('go'));
    expect(await screen.findByTestId('gen-confirm-jobs')).toHaveTextContent('3 lines');
    expect(screen.getByTestId('gen-confirm-usd')).toHaveTextContent('$0.012');
    expect(enqueueGenerate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('gen-confirm-cancel'));
    await waitFor(() => expect(screen.getByTestId('res')).toHaveTextContent('cancelled'));
    expect(enqueueGenerate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('go'));
    fireEvent.click(await screen.findByTestId('gen-confirm-ok'));
    await waitFor(() => expect(enqueueGenerate).toHaveBeenCalledWith('p', 'scene', ['s1'], false, true, 'tok-1'));
  });

  it('pc8 nit: 1 line / 2–4 lines / 5+ lines (and 11–14 lines)', async () => {
    const cases: Array<[number, string]> = [[1, '1 line'], [2, '2 lines'], [4, '4 lines'], [5, '5 lines'], [11, '11 lines'], [21, '21 line'], [22, '22 lines']];
    for (const [n, text] of cases) {
      estimateGenerate.mockResolvedValue({ paid: true, jobs: n, usd_total: 0.01, usd_each: 0.01, lines: n, paid_lines: n, free_lines: 0, needs_confirm: true, confirm_token: 't' });
      const { unmount } = render(<Harness />);
      fireEvent.click(screen.getByText('go'));
      expect(await screen.findByTestId('gen-confirm-jobs')).toHaveTextContent(text);
      fireEvent.click(screen.getByTestId('gen-confirm-cancel'));
      unmount();
    }
  });

  it('free run starts without a dialog', async () => {
    enqueueGenerate.mockClear();
    estimateGenerate.mockResolvedValue({ paid: false, jobs: 0, usd_total: 0, lines: 2, paid_lines: 0, free_lines: 2, needs_confirm: false });
    render(<Harness />);
    fireEvent.click(screen.getByText('go'));
    await waitFor(() => expect(enqueueGenerate).toHaveBeenCalledWith('p', 'scene', ['s1'], false, true, undefined));
    expect(screen.queryByTestId('gen-confirm')).toBeNull();
  });

  it('pc8: one paid line asks too; a 428 opens the dialog again; skipped lines are listed', async () => {
    const { ApiError } = await import('@/api/base');
    enqueueGenerate.mockReset();
    enqueueGenerate
      .mockRejectedValueOnce(new ApiError(428, 'need confirm', { detail: { need_confirm: true } }))
      .mockResolvedValueOnce({ id: 'job-2', total_count: 1 });
    estimateGenerate.mockReset();
    estimateGenerate
      .mockResolvedValueOnce({ paid: true, jobs: 1, usd_total: 0.058, usd_each: 0.003, lines: 2, paid_lines: 1, free_lines: 0, needs_confirm: true, confirm_token: 'old', cold_start: true, limit_usd: 1, skipped: [{ line_id: 'x', reason: 'nothing to speak — synthesis skipped', text: '(pause)' }] })
      .mockResolvedValueOnce({ paid: true, jobs: 1, usd_total: 0.061, usd_each: 0.003, lines: 2, paid_lines: 1, free_lines: 0, needs_confirm: true, confirm_token: 'new', cold_start: true, limit_usd: 1 });
    render(<Harness />);
    fireEvent.click(screen.getByText('go'));
    expect(await screen.findByTestId('gen-confirm-jobs')).toHaveTextContent('1 line');
    expect(screen.getByTestId('gen-confirm-cold')).toHaveTextContent(/yes|да|cold/);
    expect(screen.getByTestId('gen-confirm-skipped')).toHaveTextContent('nothing to speak');
    fireEvent.click(screen.getByTestId('gen-confirm-ok'));
    expect(await screen.findByTestId('gen-confirm-again')).toBeInTheDocument();   // 428 → asked again
    expect(screen.getByTestId('gen-confirm-usd')).toHaveTextContent('$0.061');
    fireEvent.click(screen.getByTestId('gen-confirm-ok'));
    await waitFor(() => expect(screen.getByTestId('res')).toHaveTextContent('job-2'));
    expect(enqueueGenerate).toHaveBeenLastCalledWith('p', 'scene', ['s1'], false, true, 'new');
  });

  it('pc8 nit: only stage directions / empty text — a skipped message, nothing is sent', async () => {
    enqueueGenerate.mockClear();
    estimateGenerate.mockResolvedValue({
      paid: false, jobs: 0, usd_total: 0, usd_each: 0, lines: 2, paid_lines: 0, free_lines: 0, needs_confirm: false,
      skipped: [
        { line_id: 'a', reason: 'nothing to speak — synthesis skipped', text: '[stage_direction: уходит]' },
        { line_id: 'b', reason: 'nothing to speak — synthesis skipped', text: '' },
      ],
    });
    render(<Harness />);
    fireEvent.click(screen.getByText('go'));
    expect(await screen.findByTestId('gen-skipped-all-text')).toHaveTextContent('Every selected line was skipped; nothing was sent.');
    expect(screen.getByTestId('gen-skipped-all')).toHaveTextContent('nothing to speak');
    expect(enqueueGenerate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('gen-skipped-all-ok'));
    await waitFor(() => expect(screen.getByTestId('res')).toHaveTextContent('cancelled'));
    expect(enqueueGenerate).not.toHaveBeenCalled();
    expect(screen.queryByTestId('gen-skipped-all')).toBeNull();
  });
});
