import { describe, expect, it } from 'vitest';
import { ASR_CPU_SEC_PER_LINE, formatMinutes, garbleAsrEstimate } from './garble-estimate';

describe('garble ASR time estimate (pc-run-fixes-5 #3)', () => {
  it('uses the PC measurement: ~12.5 s per line on CPU, +~15 min for 71 lines', () => {
    expect(ASR_CPU_SEC_PER_LINE).toBe(12.5);
    expect(garbleAsrEstimate(71)).toBe('≈12.5 s per line on CPU (medium) — for 71 lines +≈15 min on top of synthesis');
  });
  it('formats seconds, minutes and hours', () => {
    expect(formatMinutes(25)).toBe('25 s');
    expect(formatMinutes(887.5)).toBe('15 min');
    expect(formatMinutes(400 * 12.5)).toBe('1 h 23 min');
    expect(formatMinutes(7200)).toBe('2 h');
  });
  it('does not invent a GPU number', () => {
    expect(garbleAsrEstimate(71, 'cuda')).toMatch(/not measured|GPU/);
  });
});
