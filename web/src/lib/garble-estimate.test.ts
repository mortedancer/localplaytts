import { describe, expect, it } from 'vitest';
import { ASR_CPU_SEC_PER_LINE, formatMinutes, garbleAsrEstimate } from './garble-estimate';

describe('garble ASR time estimate (pc-run-fixes-5 #3)', () => {
  it('uses the PC measurement: ~12.5 s per line on CPU, +~15 min for 71 lines', () => {
    expect(ASR_CPU_SEC_PER_LINE).toBe(12.5);
    expect(garbleAsrEstimate(71)).toBe('≈12.5 с на реплику на CPU (medium) — на 71 реплик +≈15 мин к синтезу');
  });
  it('formats seconds, minutes and hours', () => {
    expect(formatMinutes(25)).toBe('25 с');
    expect(formatMinutes(887.5)).toBe('15 мин');
    expect(formatMinutes(400 * 12.5)).toBe('1 ч 23 мин');
    expect(formatMinutes(7200)).toBe('2 ч');
  });
  it('does not invent a GPU number', () => {
    expect(garbleAsrEstimate(71, 'cuda')).toMatch(/не замерено/);
  });
});
