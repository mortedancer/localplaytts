import { describe, expect, it } from 'vitest';
import { entryCost, monthSpend, modeShare, spendByDay } from './xai-spend';

describe('xai-spend', () => {
  it('prefers actual_cost and falls back to estimated_cost', () => {
    expect(entryCost({ actual_cost: 0, estimated_cost: 1.5 })).toBe(0);
    expect(entryCost({ actual_cost: null, estimated_cost: 0.25 })).toBe(0.25);
    expect(entryCost({ estimated_cost: 0.1 })).toBe(0.1);
  });

  it('groups spend by local day and mode', () => {
    const now = new Date('2026-11-27T12:00:00+03:00');
    const logs = [
      { timestamp: '2026-11-27T10:00:00+03:00', actual_cost: 0.11, mode: 'full' },
      { timestamp: '2026-11-27T11:00:00+03:00', estimated_cost: 0.07, mode: 'stress' },
      { timestamp: '2026-11-25T11:00:00+03:00', actual_cost: 9.99, mode: 'full' },
    ];
    const week = spendByDay(logs, 7, now);
    const today = week[week.length - 1];
    expect(today.usd).toBeCloseTo(0.18, 6);
    const share = modeShare(logs);
    expect(share.reduce((s, x) => s + x.usd, 0)).toBeCloseTo(10.17, 6);
    const month = monthSpend(logs, now);
    expect(month.total).toBeCloseTo(10.17, 6);
  });
});
