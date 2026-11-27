/**
 * Zoom-aware snapping for clip drag and trim.
 * Threshold is in screen pixels (default 8) so it stays consistent at any zoom.
 */
export const SNAP_THRESHOLD_PX = 8;

export type SnapKind = 'clip-edge' | 'playhead' | 'zero' | 'grid';

export interface SnapCandidate {
  time: number;
  kind: SnapKind;
  clipId?: string;
  edge?: 'start' | 'end';
}

export interface SnapResult {
  time: number;
  target: SnapCandidate | null;
  snapped: boolean;
}

function asCandidate(raw: number | SnapCandidate): SnapCandidate {
  return typeof raw === 'number' ? { time: raw, kind: 'grid' } : raw;
}

/**
 * Snap `pointerTime` to the closest candidate within `thresholdPx` at the current zoom.
 * When `enabled` is false (toggle off, or Alt held), the pointer time is returned unchanged.
 * Closest-wins: if several candidates are inside the threshold, the nearest is chosen.
 */
export function snapTime(args: {
  candidates: Array<number | SnapCandidate>;
  pointerTime: number;
  pixelsPerSecond: number;
  thresholdPx?: number;
  enabled: boolean;
}): SnapResult {
  const { pointerTime, pixelsPerSecond, enabled } = args;
  const thresholdPx = args.thresholdPx ?? SNAP_THRESHOLD_PX;
  if (!enabled || !(pixelsPerSecond > 0)) {
    return { time: pointerTime, target: null, snapped: false };
  }
  const thresholdSec = thresholdPx / pixelsPerSecond;
  let best: SnapCandidate | null = null;
  let bestDist = Infinity;
  for (const raw of args.candidates) {
    const candidate = asCandidate(raw);
    const dist = Math.abs(candidate.time - pointerTime);
    if (dist <= thresholdSec && dist < bestDist) {
      best = candidate;
      bestDist = dist;
    }
  }
  if (!best) return { time: pointerTime, target: null, snapped: false };
  return { time: best.time, target: best, snapped: true };
}

export function gridTimes(from: number, to: number, gridSec: number): number[] {
  if (!(gridSec > 0) || to < from) return [];
  const start = Math.floor(from / gridSec) * gridSec;
  const out: number[] = [];
  for (let t = start; t <= to + 1e-9; t = Math.round((t + gridSec) * 1e6) / 1e6) {
    if (t >= from - 1e-9) out.push(t);
  }
  return out;
}

/** All snap targets: every clip edge (including other tracks), playhead, zero, grid. */
export function collectSnapCandidates(args: {
  clips: Array<{ id: string; start_time: number; duration: number }>;
  excludeIds?: Iterable<string>;
  playhead: number;
  gridSec: number;
  from?: number;
  to?: number;
}): SnapCandidate[] {
  const exclude = new Set(args.excludeIds ?? []);
  const out: SnapCandidate[] = [{ time: 0, kind: 'zero' }, { time: args.playhead, kind: 'playhead' }];
  for (const clip of args.clips) {
    if (exclude.has(clip.id)) continue;
    out.push({ time: clip.start_time, kind: 'clip-edge', clipId: clip.id, edge: 'start' });
    out.push({ time: clip.start_time + clip.duration, kind: 'clip-edge', clipId: clip.id, edge: 'end' });
  }
  const times = out.map((c) => c.time);
  const from = args.from ?? Math.min(0, ...times) - (args.gridSec || 0);
  const to = args.to ?? Math.max(0, ...times) + (args.gridSec || 0) * 4;
  if (args.gridSec > 0) {
    for (const t of gridTimes(from, to, args.gridSec)) {
      out.push({ time: t, kind: 'grid' });
    }
  }
  return out;
}

/**
 * While moving a clip, either edge may snap. Closest-wins across both edges.
 * Returns the snapped start and the target (guide should be drawn at `result.time`,
 * which is the edge that snapped — use `start` for the clip origin).
 */
export function snapClipMove(args: {
  start: number;
  duration: number;
  candidates: Array<number | SnapCandidate>;
  pixelsPerSecond: number;
  thresholdPx?: number;
  enabled: boolean;
}): SnapResult & { start: number } {
  const startSnap = snapTime({ ...args, pointerTime: args.start });
  const endSnap = snapTime({ ...args, pointerTime: args.start + args.duration });
  if (!startSnap.snapped && !endSnap.snapped) {
    return { time: args.start, start: Math.max(0, args.start), target: null, snapped: false };
  }
  const startDist = startSnap.snapped ? Math.abs(startSnap.time - args.start) : Infinity;
  const endDist = endSnap.snapped ? Math.abs(endSnap.time - (args.start + args.duration)) : Infinity;
  if (endDist < startDist) {
    const start = Math.max(0, endSnap.time - args.duration);
    return { ...endSnap, start };
  }
  const start = Math.max(0, startSnap.time);
  return { ...startSnap, start };
}
