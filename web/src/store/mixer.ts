/**
 * [ui-base contract] Mixer UI settings persisted in mix.settings (JSON column,
 * PATCH /api/v1/projects/{pid}/mixes {settings}). Owner: stream 02 (ui-timeline);
 * stream 01 reads clip_fx EQ for playback and render.
 *
 * DB has no EQ columns: EQ lives in mix.settings.clip_fx[clipId].
 * volume/pan/fades stay on the clip row (PATCH /clips/{id}).
 */
import type { Mix } from '@/types/models';

export type SnapMode = 'none' | 'grid' | 'clips';

export interface ClipEq { eq_low: number; eq_mid: number; eq_high: number }

export interface MixerSettings {
  version: 1;
  snap: SnapMode;
  grid_sec: number; // 0.1 | 0.5 | 1 | 5
  crossfade_ms: number; // 0..500
  zoom_px_per_sec: number; // 2..400
  follow_playhead: boolean;
  collapsed_tracks: string[];
  clip_fx: Record<string, ClipEq>;
}

export const DEFAULT_MIXER_SETTINGS: MixerSettings = {
  version: 1,
  snap: 'grid',
  grid_sec: 1,
  crossfade_ms: 40,
  zoom_px_per_sec: 40,
  follow_playhead: true,
  collapsed_tracks: [],
  clip_fx: {},
};

/** Pure: tolerant parse of mix.settings.mixer. */
export function readMixerSettings(mix: Pick<Mix, 'settings'> | null | undefined): MixerSettings {
  const raw = (mix?.settings as Record<string, unknown> | undefined)?.mixer as Partial<MixerSettings> | undefined;
  return { ...DEFAULT_MIXER_SETTINGS, ...(raw || {}), clip_fx: { ...(raw?.clip_fx || {}) } };
}

/** Pure: produce the PATCH body for /mixes, preserving foreign keys in settings. */
export function writeMixerSettings(mix: Pick<Mix, 'settings'>, next: MixerSettings): { settings: Record<string, unknown> } {
  return { settings: { ...((mix.settings as Record<string, unknown>) || {}), mixer: next } };
}


export function isSnapEnabled(snap: SnapMode | undefined): boolean {
  return snap != null && snap !== 'none';
}

export function getClipEq(settings: MixerSettings, clipId: string): ClipEq {
  return settings.clip_fx[clipId] ?? { eq_low: 0, eq_mid: 0, eq_high: 0 };
}

export function setClipEq(settings: MixerSettings, clipId: string, eq: Partial<ClipEq>): MixerSettings {
  const prev = getClipEq(settings, clipId);
  return {
    ...settings,
    clip_fx: { ...settings.clip_fx, [clipId]: { ...prev, ...eq } },
  };
}
