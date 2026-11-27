/** Playback planner: which clips start, and at what offset, when play(from) is called. */

import { effectiveFades, type ClipSpan, type EffectiveFades } from './fades';
import type { EngineProject } from './types';

export interface PlannedClip {
  clipId: string;
  trackId: string;
  /** Seconds after play() starts (0 = immediately). */
  when: number;
  /** Offset into the clip (and its audio buffer), seconds. */
  offset: number;
  /** How long to play from that offset. */
  playDuration: number;
  start: number;
  duration: number;
  fades: EffectiveFades;
}

export function clipsFromProject(project: EngineProject): ClipSpan[] {
  const out: ClipSpan[] = [];
  for (const tr of project.tracks) {
    for (const c of tr.clips ?? []) {
      out.push({
        id: c.id,
        trackId: tr.id,
        start: c.start_time,
        duration: c.duration,
        fadeInMs: c.fade_in_ms ?? 0,
        fadeOutMs: c.fade_out_ms ?? 0,
      });
    }
  }
  return out;
}

export function projectDuration(project: EngineProject): number {
  let d = 0;
  for (const tr of project.tracks) {
    for (const c of tr.clips ?? []) d = Math.max(d, c.start_time + c.duration);
    if ((!tr.clips || tr.clips.length === 0) && tr.audio_path) {
      // unknown; leave to engine after decode
    }
  }
  return d;
}

/**
 * Clips that intersect [from, ∞) (or [from, loop.end) when looping a range).
 * Offset is how far into the clip to start; when is delay from the play() instant.
 */
export function planPlay(
  project: EngineProject,
  from: number,
  until?: number,
): PlannedClip[] {
  const spans = clipsFromProject(project);
  const fades = effectiveFades(spans, project.crossfade_ms ?? 0);
  const out: PlannedClip[] = [];
  const startAt = Math.max(0, from);
  const endAt = until ?? Infinity;
  for (const c of spans) {
    const clipEnd = c.start + c.duration;
    const overlapStart = Math.max(c.start, startAt);
    const overlapEnd = Math.min(clipEnd, endAt);
    if (overlapEnd <= overlapStart || c.duration <= 0) continue;
    const offset = overlapStart - c.start;
    const when = overlapStart - startAt;
    const playDuration = overlapEnd - overlapStart;
    out.push({
      clipId: c.id,
      trackId: c.trackId,
      when,
      offset,
      playDuration,
      start: c.start,
      duration: c.duration,
      fades: fades.get(c.id)!,
    });
  }
  return out;
}

export function voiceSpans(project: EngineProject): Array<{ start: number; end: number }> {
  const spans: Array<{ start: number; end: number }> = [];
  for (const tr of project.tracks) {
    if ((tr.type || 'voice') !== 'voice') continue;
    for (const c of tr.clips ?? []) {
      spans.push({ start: c.start_time, end: c.start_time + c.duration });
    }
  }
  return spans;
}

export function trackAudible(
  trackId: string,
  tracks: EngineProject['tracks'],
): boolean {
  const track = tracks.find((t) => t.id === trackId);
  if (!track) return false;
  if (track.muted) return false;
  const anySolo = tracks.some((t) => t.solo);
  if (anySolo && !track.solo) return false;
  return true;
}
