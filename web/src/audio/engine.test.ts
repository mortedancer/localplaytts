import { describe, expect, it } from 'vitest';
import { createAudioEngine } from './engine';
import { FakeAudioContext, fakeFetch404, fakeFetchOk } from './fakeContext';
import type { EngineProject } from './types';
import type { Track, TrackClip } from '@/types/models';

function clip(id: string, start: number, duration: number, path = `${id}.wav`): TrackClip {
  return {
    id, track_id: 't1', name: id, start_time: start, duration,
    volume: 1, pan: 0, fade_in_ms: 0, fade_out_ms: 0,
    eq_low: 0, eq_mid: 0, eq_high: 0, line_id: null, audio_path: path, color: '#fff',
  };
}

function project(clips: TrackClip[], extra?: Partial<EngineProject>): EngineProject {
  const track: Track = {
    id: 't1', project_id: 'p', type: 'voice', audio_path: null,
    volume: 1, pan: 0, start_time: 0, name: 'Voice', character_id: null,
    color: '#fff', muted: false, solo: false, clips,
  };
  return { projectId: 'p', tracks: [track], mix: { master_volume: 1, ducking: false, ducking_db: -9 }, crossfade_ms: 40, ...extra };
}

function engineWith(ctx: FakeAudioContext, fetch = fakeFetchOk()) {
  return createAudioEngine({
    createContext: () => ctx,
    fetch,
    raf: () => 1,
    caf: () => {},
  });
}

describe('WebAudioEngine scheduler', () => {
  it('starts intersecting clips with the right offset on play(from)', async () => {
    const ctx = new FakeAudioContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 2), clip('b', 2, 2), clip('c', 5, 1)]));
    await engine.play(2.5);
    const started = ctx.sources
      .filter((s) => s.started)
      .map((s) => s.started!)
      .sort((x, y) => x.when - y.when);
    expect(started).toHaveLength(2);
    // b starts immediately (when ≈ currentTime) with offset 0.5
    expect(started[0].offset).toBeCloseTo(0.5);
    expect(started[0].when).toBeCloseTo(ctx.currentTime);
    // c starts 2.5 s later, offset 0
    expect(started[1].offset).toBeCloseTo(0);
    expect(started[1].when).toBeCloseTo(ctx.currentTime + 2.5);
  });

  it('reads position from context.currentTime, not from a timer', async () => {
    const ctx = new FakeAudioContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 4)]));
    await engine.play(0);
    expect(engine.getSnapshot().position).toBeCloseTo(0);
    ctx.currentTime = 1.75;
    expect(engine.getSnapshot().position).toBeCloseTo(1.75);
  });

  it('pause freezes the position; stop returns to 0', async () => {
    const ctx = new FakeAudioContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 4)]));
    await engine.play(0);
    ctx.currentTime = 1.2;
    engine.pause();
    const paused = engine.getSnapshot().position;
    expect(paused).toBeCloseTo(1.2);
    ctx.currentTime = 3;
    expect(engine.getSnapshot().position).toBeCloseTo(paused);
    engine.stop();
    expect(engine.getSnapshot().position).toBe(0);
    expect(engine.getSnapshot().status).toBe('ready');
  });

  it('marks 404 clips as missing and still plays the rest', async () => {
    const ctx = new FakeAudioContext();
    const engine = engineWith(ctx, fakeFetch404(new Set(['missing'])));
    await engine.load(project([clip('ok', 0, 2), clip('missing', 2, 2)]));
    await engine.play(0);
    expect(engine.getSnapshot().missing).toContain('missing');
    expect(engine.getSnapshot().missing).not.toContain('ok');
    expect(ctx.sources.length).toBe(1);
  });

  it('applies live volume to a playing node via setTargetAtTime', async () => {
    const ctx = new FakeAudioContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 2)]));
    await engine.play(0);
    engine.setClipFx('a', { volume: 0.3 });
    const events = ctx.gains.flatMap((g) => g.gain.events).filter((e) => e.type === 'target' && e.value === 0.3);
    expect(events.length).toBeGreaterThan(0);
  });

  it('returns cached min/max peaks after decode', async () => {
    const ctx = new FakeAudioContext();
    const engine = engineWith(ctx);
    await engine.load(project([clip('a', 0, 2)]));
    expect(engine.getPeaks('a', 8)).toBeNull(); // not decoded until a context exists and play/decode runs
    await engine.play(0);
    const peaks = engine.getPeaks('a', 8);
    expect(peaks).not.toBeNull();
    expect(peaks!.length).toBe(16);
    expect(engine.getPeaks('a', 8)).toBe(peaks); // cached
  });

  it('ui-integration: decodes peaks off-line before any AudioContext exists', async () => {
    const ctx = new FakeAudioContext();
    const offline = new FakeAudioContext();
    let created = 0;
    const engine = createAudioEngine({
      createContext: () => { created++; return ctx; },
      createOfflineContext: () => offline,
      fetch: fakeFetchOk(),
      raf: () => 1,
      caf: () => {},
    });
    let emitted = 0;
    engine.subscribe(() => { emitted++; });
    await engine.load(project([clip('a', 0, 2)]));
    const peaks = engine.getPeaks('a', 8);
    expect(peaks).not.toBeNull();
    expect(peaks!.length).toBe(16);
    expect(created).toBe(0); // no gesture-bound context was created
    expect(emitted).toBeGreaterThan(0);
  });
});
