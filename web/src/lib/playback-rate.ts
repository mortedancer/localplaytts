/** D3: app-wide playback speed for listening (editor mini-player, voice editor, timeline).
 *  The pitch is kept: HTMLMediaElement.preservesPitch for single files, server-stretched copies
 *  (ffmpeg atempo) for the timeline mix. Remembered in localStorage. */
import { useSyncExternalStore } from 'react';

export const PLAYBACK_RATES = [1, 1.25, 1.5, 2] as const;
const KEY = 'localplaytts.playbackRate';
const listeners = new Set<() => void>();

function read(): number {
  try {
    const v = Number(localStorage.getItem(KEY));
    return (PLAYBACK_RATES as readonly number[]).includes(v) ? v : 1;
  } catch {
    return 1;
  }
}
let current = typeof window === 'undefined' ? 1 : read();

export function getPlaybackRate(): number {
  return current;
}
export function setPlaybackRate(r: number): void {
  const v = (PLAYBACK_RATES as readonly number[]).includes(r) ? r : 1;
  if (v === current) return;
  current = v;
  try { localStorage.setItem(KEY, String(v)); } catch { /* private mode */ }
  listeners.forEach((l) => l());
}
export function subscribePlaybackRate(l: () => void): () => void {
  listeners.add(l);
  return () => { listeners.delete(l); };
}
export function usePlaybackRate(): number {
  return useSyncExternalStore(subscribePlaybackRate, getPlaybackRate, () => 1);
}

/** Apply the rate to a media element with the pitch kept (all vendor spellings). */
export function applyRate(el: HTMLMediaElement | null | undefined, rate: number): void {
  if (!el) return;
  const m = el as HTMLMediaElement & { preservesPitch?: boolean; mozPreservesPitch?: boolean; webkitPreservesPitch?: boolean };
  m.preservesPitch = true;
  m.mozPreservesPitch = true;
  m.webkitPreservesPitch = true;
  try { el.playbackRate = rate; el.defaultPlaybackRate = rate; } catch { /* jsdom */ }
}

export function rateLabel(r: number): string {
  return `×${String(r).replace('.', ',')}`;
}
