import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import LimitDialog, { limitText } from './LimitDialog';
import { buildsDiffer } from './UpdateBanner';
import { readyCount } from '@/api/production';

const info = { stopped: true, done: 3, total: 5, usd: 0.0612, limit_usd: 0.07, remaining_ids: ['a', 'b'], remaining: 2, remaining_usd: 0.0061 };

describe('pc8 limit dialog, update banner, progress', () => {
  it('limit dialog says X of N, $ and the rest; buttons call back', () => {
    expect(limitText(info)).toBe('Job limit $0.07 reached: voiced 3 of 5, spent ≈ $0.061. 2 lines left ≈ $0.006.');
    const send = vi.fn(); const st = vi.fn();
    render(<LimitDialog info={info} onClose={() => undefined} onSendRest={send} onSettings={st} />);
    expect(screen.getByTestId('limit-send-rest')).toHaveTextContent('Send the remainder (≈ $0.006)');
    fireEvent.click(screen.getByTestId('limit-send-rest'));
    fireEvent.click(screen.getByTestId('limit-settings'));
    expect(send).toHaveBeenCalledOnce();
    expect(st).toHaveBeenCalledOnce();
  });
  it('banner only on a real build mismatch', () => {
    expect(buildsDiffer('abc1234', 'abc1234')).toBe(false);
    expect(buildsDiffer('abc1234', 'def5678')).toBe(true);
    expect(buildsDiffer('unknown', 'def5678')).toBe(false);
    expect(buildsDiffer('abc1234', undefined)).toBe(false);
  });
  it('N of M ready from line states', () => {
    expect(readyCount({ a: 'ready', b: 'synth', c: 'runpod_queue', d: 'ready' })).toEqual({ ready: 2, total: 4 });
  });
});
