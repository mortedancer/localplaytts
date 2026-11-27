import { describe, expect, it } from 'vitest';
import {
  contentXFromClient,
  dragStartSec,
  fitZoom,
  pxToSec,
  rulerStep,
  secToPx,
  snapToGrid,
  zoomToCursor,
} from './timeline-math';

describe('px↔sec', () => {
  it('round-trips', () => {
    expect(secToPx(2.5, 40)).toBe(100);
    expect(pxToSec(100, 40)).toBe(2.5);
    expect(pxToSec(8, 40)).toBeCloseTo(0.2);
  });
  it('guards zero zoom', () => {
    expect(pxToSec(10, 0)).toBe(0);
  });
});

describe('zoomToCursor', () => {
  it('keeps the time under the cursor after zoom', () => {
    // cursor at 200 px in a view scrolled 100 px, zoom 40 → time = 7.5 s
    const before = zoomToCursor({ pointerX: 200, scrollLeft: 100, oldZoom: 40, newZoom: 40 });
    expect(before.timeUnderCursor).toBeCloseTo(7.5);
    const after = zoomToCursor({ pointerX: 200, scrollLeft: 100, oldZoom: 40, newZoom: 80 });
    expect(after.timeUnderCursor).toBeCloseTo(7.5);
    expect((after.scrollLeft + 200) / after.zoom).toBeCloseTo(7.5);
    expect(after.zoom).toBe(80);
  });
});

describe('rulerStep', () => {
  it('picks an adaptive step so labels do not collide', () => {
    // 0.1 * 400 = 40 < 72, so 0.5 * 400 = 200
    expect(rulerStep(400)).toBe(0.5);
    expect(rulerStep(80)).toBe(1); // 0.5*80=40 < 72, 1*80=80
    expect(rulerStep(40)).toBe(5); // 1*40=40 < 72, 5*40=200
    expect(rulerStep(8)).toBe(10); // 5*8=40 < 72, 10*8=80
    expect(rulerStep(2)).toBe(30);
  });
});

describe('snapToGrid / drag', () => {
  it('snaps to the nearest grid step', () => {
    expect(snapToGrid(2.4, 1)).toBe(2);
    expect(snapToGrid(2.6, 1)).toBe(3);
    expect(snapToGrid(1.24, 0.5)).toBeCloseTo(1.0);
  });
  it('uses the grab point, not the cursor as the clip origin', () => {
    // pointer at content x=120, grabbed 20 px into a clip, 40 px/s → start = 2.5 s
    expect(dragStartSec(120, 20, 40)).toBeCloseTo(2.5);
    expect(contentXFromClient(500, 200, 40)).toBe(340);
  });
  it('fitZoom fills the view', () => {
    expect(fitZoom(10, 448, 48)).toBeCloseTo(40);
  });
});
