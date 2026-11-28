/**
 * React #185 (Maximum update depth exceeded) on timeline play start.
 *
 * useSyncExternalStore re-reads getSnapshot after commit (and twice in dev).
 * If getSnapshot allocates a new object whenever AudioContext.currentTime has
 * moved — which it does as soon as playback starts — React force-rerenders
 * synchronously until it hits the max update depth.
 *
 * getPublishedSnapshot() stays referentially stable until the animation frame
 * publishes a new clock, which is what useAudioEngine now reads.
 */
import { useSyncExternalStore } from 'react';
import { act, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { createAudioEngine } from './engine';
import { FakeAudioContext, fakeFetchOk } from './fakeContext';
import type { AudioEngine, EngineProject } from './types';
import type { Track, TrackClip } from '@/types/models';

function clip(id: string, start: number, duration: number): TrackClip {
  return {
    id, track_id: 't1', name: id, start_time: start, duration,
    volume: 1, pan: 0, fade_in_ms: 0, fade_out_ms: 0,
    eq_low: 0, eq_mid: 0, eq_high: 0, line_id: null, audio_path: `${id}.wav`, color: '#fff',
  };
}

function project(clips: TrackClip[]): EngineProject {
  const track: Track = {
    id: 't1', project_id: 'p', type: 'voice', audio_path: null,
    volume: 1, pan: 0, start_time: 0, name: 'Голос', character_id: null,
    color: '#fff', muted: false, solo: false, clips,
  };
  return { projectId: 'p', tracks: [track], mix: { master_volume: 1, ducking: false, ducking_db: -9 }, crossfade_ms: 40 };
}

/** currentTime advances on every read — the hostile clock at play() / resume(). */
function hostileContext() {
  const ctx = new FakeAudioContext();
  let t = 0;
  Object.defineProperty(ctx, 'currentTime', {
    configurable: true,
    get() { t += 0.0005; return t; },
    set(v: number) { t = v; },
  });
  return ctx;
}

function engineWith(ctx: FakeAudioContext, raf: (cb: FrameRequestCallback) => number = () => 1) {
  return createAudioEngine({
    createContext: () => ctx,
    fetch: fakeFetchOk(),
    raf,
    caf: () => {},
  });
}

/** Mirrors React 18's checkIfSnapshotChanged + forceStoreRerender loop. */
function nestedSyncReads(getSnap: () => object, limit = 50): number {
  let prev = getSnap();
  let n = 0;
  while (n < limit) {
    const next = getSnap();
    if (Object.is(prev, next)) return n;
    prev = next;
    n += 1;
  }
  return n;
}

function Probe({ engine, mode }: { engine: AudioEngine; mode: 'live' | 'published' }) {
  const snap = useSyncExternalStore(
    (l) => engine.subscribe(l),
    () => (mode === 'published' ? engine.getPublishedSnapshot!() : engine.getSnapshot()),
  );
  return <div data-testid="pos">{snap.position}</div>;
}

describe('useSyncExternalStore snapshot purity (React #185)', () => {
  it('live getSnapshot() is not stable when currentTime moves between reads — the #185 cause', async () => {
    const ctx = hostileContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 30)]));
    await engine.play(0);
    const updates = nestedSyncReads(() => engine.getSnapshot());
    expect(updates).toBe(50);
    engine.dispose();
  });

  it('getPublishedSnapshot() stays referentially stable until the animation frame publishes', async () => {
    const ctx = hostileContext();
    const frames: FrameRequestCallback[] = [];
    const engine = engineWith(ctx, (cb) => {
      frames.push(cb);
      return frames.length;
    });
    await engine.load(project([clip('a', 0, 30)]));
    await engine.play(0);
    const first = engine.getPublishedSnapshot!();
    expect(nestedSyncReads(() => engine.getPublishedSnapshot!()!)).toBe(0);
    expect(engine.getPublishedSnapshot!()).toBe(first);
    // The live clock has moved, but React must not see a new object yet.
    expect(engine.getSnapshot().position).toBeGreaterThan(first.position);
    expect(engine.getPublishedSnapshot!()).toBe(first);

    const pending = frames.slice();
    frames.length = 0;
    pending.forEach((cb) => cb(0));
    const published = engine.getPublishedSnapshot!();
    expect(published).not.toBe(first);
    expect(published.position).toBeGreaterThan(first.position);
    expect(nestedSyncReads(() => engine.getPublishedSnapshot!()!)).toBe(0);
    engine.dispose();
  });

  it('a useSyncExternalStore subscriber of getPublishedSnapshot does not loop on a ticking clock', async () => {
    const ctx = hostileContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 30)]));
    await engine.play(0);
    expect(() => {
      render(<Probe engine={engine} mode="published" />);
    }).not.toThrow();
    engine.dispose();
  });

  it('a useSyncExternalStore subscriber of the live getSnapshot hits the max update depth', async () => {
    const ctx = hostileContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 30)]));
    await engine.play(0);
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(() => {
      act(() => {
        render(<Probe engine={engine} mode="live" />);
      });
    }).toThrow(/Maximum update depth exceeded|Too many re-renders/i);
    spy.mockRestore();
    engine.dispose();
  });
});
