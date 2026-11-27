/** Pure timeline geometry: px↔seconds, zoom-to-cursor, ruler steps, drag math. */
import { clamp } from '@/lib/format';

export const MIN_ZOOM = 2;
export const MAX_ZOOM = 400;
export const DEFAULT_ZOOM = 40;
export const RULER_STEPS = [0.1, 0.5, 1, 5, 10, 30] as const;

export function secToPx(sec: number, pxPerSec: number): number {
  return sec * pxPerSec;
}

export function pxToSec(px: number, pxPerSec: number): number {
  if (!pxPerSec) return 0;
  return px / pxPerSec;
}

/** Time under the cursor stays put when zoom changes. `pointerX` is offset inside the viewport. */
export function zoomToCursor(args: {
  pointerX: number;
  scrollLeft: number;
  oldZoom: number;
  newZoom: number;
}): { zoom: number; scrollLeft: number; timeUnderCursor: number } {
  const { pointerX, scrollLeft, oldZoom } = args;
  const zoom = clamp(args.newZoom, MIN_ZOOM, MAX_ZOOM);
  const timeUnderCursor = oldZoom > 0 ? (scrollLeft + pointerX) / oldZoom : 0;
  return {
    zoom,
    scrollLeft: Math.max(0, timeUnderCursor * zoom - pointerX),
    timeUnderCursor,
  };
}

/** Smallest step whose label spacing is at least `minLabelPx`. */
export function rulerStep(pxPerSec: number, minLabelPx = 72): number {
  for (const step of RULER_STEPS) {
    if (step * pxPerSec >= minLabelPx) return step;
  }
  return 30;
}

export function rulerMarks(durationSec: number, step: number): number[] {
  const end = Math.max(durationSec, step);
  const marks: number[] = [];
  // include 0 and one step past the end so the last label has a slot
  for (let t = 0; t <= end + 1e-9; t = Math.round((t + step) * 1e6) / 1e6) {
    marks.push(t);
  }
  return marks;
}

export function snapToGrid(time: number, gridSec: number): number {
  if (gridSec <= 0) return time;
  return Math.round(time / gridSec) * gridSec;
}

/** New clip start from pointer position minus the grab offset recorded at pointerdown. */
export function dragStartSec(contentX: number, grabOffsetPx: number, pxPerSec: number): number {
  return Math.max(0, pxToSec(contentX - grabOffsetPx, pxPerSec));
}

export function contentXFromClient(
  clientX: number,
  containerLeft: number,
  scrollLeft: number,
): number {
  return clientX - containerLeft + scrollLeft;
}

export function fitZoom(durationSec: number, viewWidthPx: number, paddingPx = 48): number {
  const usable = Math.max(80, viewWidthPx - paddingPx);
  const dur = Math.max(durationSec, 1);
  return clamp(usable / dur, MIN_ZOOM, MAX_ZOOM);
}
