import { describe, expect, it } from 'vitest';
import {
  combinedPanGains,
  curveAt,
  effectiveFades,
  fadeCurveSamples,
  fadeGain,
  panGains,
  type ClipSpan,
} from './fades';

describe('fade envelope', () => {
  it('is 0 at the start of a linear fade-in and 1 after it', () => {
    expect(fadeGain(0, 1, 0.2, 0, 'linear')).toBeCloseTo(0);
    expect(fadeGain(0.1, 1, 0.2, 0, 'linear')).toBeCloseTo(0.5);
    expect(fadeGain(0.5, 1, 0.2, 0, 'linear')).toBeCloseTo(1);
  });

  it('is 0 at the end of a linear fade-out', () => {
    expect(fadeGain(1, 1, 0, 0.2, 'linear')).toBeCloseTo(0);
    expect(fadeGain(0.9, 1, 0, 0.2, 'linear')).toBeCloseTo(0.5);
  });

  it('uses a sine curve for equal-power', () => {
    const mid = fadeGain(0.1, 1, 0.2, 0, 'equal-power');
    expect(mid).toBeCloseTo(Math.sin(0.5 * Math.PI / 2));
    expect(curveAt(1, 'equal-power')).toBeCloseTo(1);
    const samples = fadeCurveSamples(5, 'equal-power', 'in');
    expect(samples[0]).toBeCloseTo(0);
    expect(samples[4]).toBeCloseTo(1);
  });
});

describe('pan product', () => {
  it('hard-left silences the right channel', () => {
    const [l, r] = panGains(-1);
    expect(l).toBeCloseTo(1);
    expect(r).toBeCloseTo(0);
  });
  it('multiplies clip and track pans instead of picking one', () => {
    const [l, r] = combinedPanGains(-1, -1);
    expect(l).toBeCloseTo(1);
    expect(r).toBeCloseTo(0);
    // A mistaken `track.pan || clip.pan` for two -1 values would still be -1 (ok),
    // but +1 * -1 must not equal a single pan of 0.
    const [l2, r2] = combinedPanGains(0.5, 0.5);
    const [cL, cR] = panGains(0.5);
    const [tL, tR] = panGains(0.5);
    expect(l2).toBeCloseTo(cL * tL);
    expect(r2).toBeCloseTo(cR * tR);
    const [orL] = panGains(0.5);
    expect(l2).not.toBeCloseTo(orL);
  });
});

describe('crossfade of neighbouring clips', () => {
  const clips: ClipSpan[] = [
    { id: 'a', trackId: 't', start: 0, duration: 2, fadeInMs: 0, fadeOutMs: 0 },
    { id: 'b', trackId: 't', start: 2, duration: 2, fadeInMs: 0, fadeOutMs: 0 },
    { id: 'c', trackId: 'other', start: 1.9, duration: 2, fadeInMs: 0, fadeOutMs: 0 },
  ];

  it('applies equal-power fades of crossfade_ms when clips abut', () => {
    const map = effectiveFades(clips, 40);
    const a = map.get('a')!;
    const b = map.get('b')!;
    expect(a.fadeOut).toBeCloseTo(0.04);
    expect(a.fadeOutCurve).toBe('equal-power');
    expect(b.fadeIn).toBeCloseTo(0.04);
    expect(b.fadeInCurve).toBe('equal-power');
    // Different track — no crossfade with a/b.
    expect(map.get('c')!.fadeIn).toBe(0);
  });

  it('uses the overlap when clips overlap by less than crossfade_ms', () => {
    const overlap: ClipSpan[] = [
      { id: 'a', trackId: 't', start: 0, duration: 2, fadeInMs: 0, fadeOutMs: 0 },
      { id: 'b', trackId: 't', start: 1.98, duration: 2, fadeInMs: 0, fadeOutMs: 0 },
    ];
    const map = effectiveFades(overlap, 80);
    expect(map.get('a')!.fadeOut).toBeCloseTo(0.02, 5);
    expect(map.get('b')!.fadeIn).toBeCloseTo(0.02, 5);
  });

  it('does nothing when the gap is wider than crossfade_ms', () => {
    const gap: ClipSpan[] = [
      { id: 'a', trackId: 't', start: 0, duration: 1, fadeInMs: 0, fadeOutMs: 0 },
      { id: 'b', trackId: 't', start: 2, duration: 1, fadeInMs: 0, fadeOutMs: 0 },
    ];
    const map = effectiveFades(gap, 40);
    expect(map.get('a')!.fadeOut).toBe(0);
    expect(map.get('b')!.fadeIn).toBe(0);
  });
});
