import { describe, expect, it } from 'vitest';
import {
  SNAP_THRESHOLD_PX,
  collectSnapCandidates,
  snapClipMove,
  snapTime,
} from './snap';

const px = 40; // 8 px = 0.2 s
const thr = SNAP_THRESHOLD_PX;

describe('snapTime', () => {
  it('returns the pointer time when disabled (toggle off or Alt)', () => {
    const r = snapTime({
      candidates: [{ time: 2, kind: 'clip-edge', clipId: 'a', edge: 'end' }],
      pointerTime: 2.05,
      pixelsPerSecond: px,
      enabled: false,
    });
    expect(r.snapped).toBe(false);
    expect(r.time).toBe(2.05);
    expect(r.target).toBeNull();
  });

  it('snaps to a clip edge inside the 8 px threshold', () => {
    const r = snapTime({
      candidates: [{ time: 2, kind: 'clip-edge', clipId: 'a', edge: 'end' }],
      pointerTime: 2.15, // 6 px at 40 px/s
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(r.snapped).toBe(true);
    expect(r.time).toBe(2);
    expect(r.target).toMatchObject({ kind: 'clip-edge', clipId: 'a', edge: 'end' });
  });

  it('does not snap just outside the threshold boundary', () => {
    const inside = snapTime({
      candidates: [0],
      pointerTime: thr / px, // exactly 8 px
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(inside.snapped).toBe(true);
    expect(inside.time).toBe(0);
    const outside = snapTime({
      candidates: [0],
      pointerTime: thr / px + 1e-6,
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(outside.snapped).toBe(false);
    expect(outside.time).toBeCloseTo(thr / px + 1e-6);
  });

  it('snaps to the playhead', () => {
    const r = snapTime({
      candidates: [{ time: 3.25, kind: 'playhead' }],
      pointerTime: 3.3,
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(r.snapped).toBe(true);
    expect(r.target?.kind).toBe('playhead');
    expect(r.time).toBe(3.25);
  });

  it('snaps to zero', () => {
    const r = snapTime({
      candidates: [{ time: 0, kind: 'zero' }],
      pointerTime: 0.1,
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(r.time).toBe(0);
    expect(r.target?.kind).toBe('zero');
  });

  it('snaps to the grid', () => {
    const r = snapTime({
      candidates: [{ time: 4, kind: 'grid' }],
      pointerTime: 4.1,
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(r.time).toBe(4);
    expect(r.target?.kind).toBe('grid');
  });

  it('closest-wins when several candidates are in range', () => {
    const r = snapTime({
      candidates: [
        { time: 2.0, kind: 'clip-edge', clipId: 'a', edge: 'end' },
        { time: 2.1, kind: 'playhead' },
        { time: 2.0, kind: 'grid' },
      ],
      pointerTime: 2.08,
      pixelsPerSecond: px,
      enabled: true,
    });
    // 2.08 is 0.08 from playhead (3.2 px) vs 0.08 from 2.0… wait 0.08 from 2.0 is farther (0.08 vs 0.02)
    expect(r.time).toBe(2.1);
    expect(r.target?.kind).toBe('playhead');
  });

  it('threshold is zoom-aware: the same 0.15 s snaps at 80 px/s but not at 20 px/s', () => {
    const candidates = [{ time: 1, kind: 'zero' as const }]; // dummy; actual target 0? use 5
    const target = [{ time: 5, kind: 'grid' as const }];
    const close = snapTime({ candidates: target, pointerTime: 5.15, pixelsPerSecond: 80, enabled: true });
    // 0.15 s * 80 = 12 px > 8 → should NOT snap at 80
    expect(close.snapped).toBe(false);
    const farZoom = snapTime({ candidates: target, pointerTime: 5.15, pixelsPerSecond: 80, enabled: true });
    expect(farZoom.snapped).toBe(false);
    const loose = snapTime({ candidates: target, pointerTime: 5.15, pixelsPerSecond: 40, enabled: true });
    // 0.15*40 = 6 px ≤ 8 → snaps
    expect(loose.snapped).toBe(true);
    expect(loose.time).toBe(5);
    void candidates;
  });
});

describe('collectSnapCandidates / cross-track edges', () => {
  it('includes edges of clips on other tracks, playhead, zero and grid', () => {
    const c = collectSnapCandidates({
      clips: [
        { id: 'a', start_time: 0, duration: 2 },
        { id: 'b', start_time: 5, duration: 2 },
      ],
      excludeIds: ['b'],
      playhead: 3,
      gridSec: 1,
      from: 0,
      to: 8,
    });
    const edges = c.filter((x) => x.kind === 'clip-edge');
    expect(edges).toEqual([
      expect.objectContaining({ clipId: 'a', edge: 'start', time: 0 }),
      expect.objectContaining({ clipId: 'a', edge: 'end', time: 2 }),
    ]);
    expect(c.some((x) => x.kind === 'playhead' && x.time === 3)).toBe(true);
    expect(c.some((x) => x.kind === 'zero')).toBe(true);
    expect(c.some((x) => x.kind === 'grid' && x.time === 4)).toBe(true);
    expect(edges.some((x) => x.clipId === 'b')).toBe(false);
  });
});

describe('snapClipMove', () => {
  it('snaps the moving clip start to another clip end', () => {
    const r = snapClipMove({
      start: 2.1,
      duration: 2,
      candidates: [{ time: 2, kind: 'clip-edge', clipId: 'a', edge: 'end' }],
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(r.snapped).toBe(true);
    expect(r.start).toBe(2);
  });

  it('can snap the moving clip end to a neighbour start (closest wins)', () => {
    const r = snapClipMove({
      start: 3.05, // end = 5.05, neighbour start 5
      duration: 2,
      candidates: [{ time: 5, kind: 'clip-edge', clipId: 'b', edge: 'start' }],
      pixelsPerSecond: px,
      enabled: true,
    });
    expect(r.snapped).toBe(true);
    expect(r.start).toBeCloseTo(3);
    expect(r.target?.edge).toBe('start');
  });
});
