import { describe, expect, it } from 'vitest';
import { createAudioEngine } from './engine';
import { FakeAudioContext } from './fakeContext';
import type { EngineProject } from './types';
import type { Track, TrackClip } from '@/types/models';

function clip(id: string, start: number, duration: number, tempo?: number): TrackClip {
  return { id, track_id: 't1', name: id, start_time: start, duration, volume: 1, pan: 0, fade_in_ms: 0, fade_out_ms: 0,
    eq_low: 0, eq_mid: 0, eq_high: 0, line_id: null, audio_path: `${id}.wav`, color: '#fff', tempo };
}
function project(clips: TrackClip[]): EngineProject {
  const track: Track = { id: 't1', project_id: 'p', type: 'voice', audio_path: null, volume: 1, pan: 0, start_time: 0,
    name: 'Голос', character_id: null, color: '#fff', muted: false, solo: false, clips };
  return { projectId: 'p', tracks: [track], mix: { master_volume: 1, ducking: false, ducking_db: -9 }, crossfade_ms: 0 };
}
function recordingFetch(urls: string[]): typeof fetch {
  return (async (input: RequestInfo | URL) => {
    urls.push(String(input));
    return new Response(new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]).buffer, { status: 200 });
  }) as unknown as typeof fetch;
}

describe('D3: playback rate with the pitch kept', () => {
  it('fetches stretched copies (?tempo=) and schedules at timeline time / rate', async () => {
    const ctx = new FakeAudioContext();
    const urls: string[] = [];
    const engine = createAudioEngine({ createContext: () => ctx, fetch: recordingFetch(urls), raf: () => 1, caf: () => {} });
    await engine.load(project([clip('b', 2, 2), clip('c', 5, 1)]));
    expect(urls.every((u) => !u.includes('tempo='))).toBe(true);
    await engine.setRate!(2);
    expect(engine.getRate!()).toBe(2);
    expect(urls.filter((u) => u.includes('tempo=2.0000'))).toHaveLength(2);
    await engine.play(2.3);
    const started = ctx.sources.filter((s) => s.started).map((s) => s.started!).sort((x, y) => x.when - y.when);
    expect(started).toHaveLength(2);
    expect(started[0].offset).toBeCloseTo(0.15); // 0.3 s of timeline into b = 0.15 s of the ×2 copy
    expect(started[1].when).toBeCloseTo(ctx.currentTime + 1.35); // (5 − 2.3) / 2
    // the playhead moves twice as fast in timeline seconds
    const t0 = ctx.currentTime;
    ctx.currentTime = t0 + 0.5;
    expect(engine.getSnapshot().position).toBeCloseTo(3.3);
  });

  it('a clip with its own export tempo (tempo view) is fetched at tempo × rate', async () => {
    const ctx = new FakeAudioContext();
    const urls: string[] = [];
    const engine = createAudioEngine({ createContext: () => ctx, fetch: recordingFetch(urls), raf: () => 1, caf: () => {} });
    await engine.setRate!(1.25);
    await engine.load(project([clip('a', 0, 1, 1.5), clip('n', 2, 1)]));
    expect(urls.some((u) => u.includes('/clips/a/') && u.includes('tempo=1.8750'))).toBe(true);
    expect(urls.some((u) => u.includes('/clips/n/') && u.includes('tempo=1.2500'))).toBe(true);
  });
});
