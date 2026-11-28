/**
 * [ui-base contract] Audio engine interface. Implementation: stream 01 (ui-audio).
 * Consumers: stream 02 (timeline), stream 04 (editor mini-player, voices, character).
 * Do NOT change signatures without updating docs in /workspace/drama/ui_plan.
 */
import type { Mix, Track, TrackClip } from '@/types/models';

/** Per-clip DSP params; EQ is in dB (-12..+12), fades in ms. */
export interface ClipFx {
  volume: number; // linear gain, 1 = 0 dB
  pan: number; // -1..1
  fade_in_ms: number;
  fade_out_ms: number;
  eq_low: number;
  eq_mid: number;
  eq_high: number;
}

export interface MeterLevels {
  /** peak dBFS per channel, -Infinity when silent */
  l: number;
  r: number;
}

export type EngineStatus = 'idle' | 'loading' | 'ready' | 'playing' | 'paused' | 'error';

export interface EngineSnapshot {
  status: EngineStatus;
  /** seconds on the project timeline */
  position: number;
  /** seconds, max(clip.start+clip.duration) */
  duration: number;
  loop: { start: number; end: number } | null;
  /** clip ids whose audio failed to load (404 / decode error) */
  missing: string[];
  error: string | null;
}

/** What the engine needs to schedule playback. Built from ProjectDetail. */
export interface EngineProject {
  projectId: string;
  tracks: Track[]; // with clips; muted/solo/volume/pan honoured
  mix: Pick<Mix, 'master_volume' | 'ducking' | 'ducking_db'>;
  crossfade_ms: number;
}

export interface AudioEngine {
  /** (Re)load project: fetch+decode changed clips, keep cache for unchanged ones. */
  load(project: EngineProject): Promise<void>;
  play(from?: number): Promise<void>;
  pause(): void;
  stop(): void; // pause + seek(0)
  seek(seconds: number): void;
  setLoop(range: { start: number; end: number } | null): void;
  /** Live update while playing (sliders): no reload, applied within one audio frame. */
  setClipFx(clipId: string, fx: Partial<ClipFx>): void;
  setTrack(trackId: string, patch: Partial<Pick<Track, 'volume' | 'pan' | 'muted' | 'solo'>>): void;
  setMaster(volume: number): void;
  /** Play one clip alone (audition), from its start. */
  previewClip(clipId: string): Promise<void>;
  /** Peaks for drawing real waveforms, min/max pairs, `buckets` long. null until decoded. */
  getPeaks(clipId: string, buckets: number): Float32Array | null;
  getMeters(): MeterLevels;
  getSnapshot(): EngineSnapshot;
  /** Stable between animation frames; for useSyncExternalStore. Optional on test fakes. */
  getPublishedSnapshot?(): EngineSnapshot;
  /** D3: playback speed (×1 / 1.25 / 1.5 / 2) with the pitch kept — the clips are fetched as
   *  stretched copies (?tempo=) and scheduled at timeline time / rate. Positions stay in
   *  timeline seconds. Optional for fakes. */
  setRate?(rate: number): Promise<void>;
  getRate?(): number;
  /** called on status change and ~every animation frame while playing */
  subscribe(listener: () => void): () => void;
  dispose(): void;
}

/** Simple single-file player for the editor mini-player / voices / character reference. */
export interface ClipPlayerApi {
  src: string | null;
  playing: boolean;
  position: number;
  duration: number;
  toggle(): void;
  seek(seconds: number): void;
}

export type { Track, TrackClip };
