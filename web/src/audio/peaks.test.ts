import { describe, expect, it } from 'vitest';
import { computePeaks, peaksToAmplitudes } from './peaks';

describe('computePeaks', () => {
  it('returns min/max pairs, buckets long', () => {
    const data = new Float32Array([0, 0.5, -1, 1, 0.25, -0.25, 0, 0]);
    const peaks = computePeaks(data, 2);
    expect(peaks.length).toBe(4);
    // first 4 samples: min -1, max 1
    expect(peaks[0]).toBeCloseTo(-1);
    expect(peaks[1]).toBeCloseTo(1);
  });

  it('mixes channels', () => {
    const l = new Float32Array([1, 1]);
    const r = new Float32Array([-1, -1]);
    const peaks = computePeaks([l, r], 1);
    expect(peaks[0]).toBeCloseTo(0);
    expect(peaks[1]).toBeCloseTo(0);
  });

  it('collapses to amplitudes', () => {
    const amps = peaksToAmplitudes(new Float32Array([-0.5, 0.2, 0, 1]));
    expect(amps).toHaveLength(2);
    expect(amps[0]).toBeCloseTo(0.5);
    expect(amps[1]).toBeCloseTo(1);
  });
});
