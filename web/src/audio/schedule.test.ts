import { describe, expect, it } from 'vitest';
import { planPlay, projectDuration } from './schedule';
import type { EngineProject } from './types';
import type { Track } from '@/types/models';

function clip(id: string, start: number, duration: number, extra: Record<string, unknown> = {}) {
  return {
    id, track_id: 't1', name: id, start_time: start, duration,
    volume: 1, pan: 0, fade_in_ms: 0, fade_out_ms: 0,
    eq_low: 0, eq_mid: 0, eq_high: 0, line_id: null, color: '#fff',
    ...extra,
  };
}

function project(clips: ReturnType<typeof clip>[]): EngineProject {
  const track = {
    id: 't1', project_id: 'p', type: 'voice' as const, audio_path: null,
    volume: 1, pan: 0, start_time: 0, name: 'Voice', character_id: null,
    color: '#fff', muted: false, solo: false, clips,
  } satisfies Track;
  return { projectId: 'p', tracks: [track], mix: { master_volume: 1, ducking: false, ducking_db: -9 }, crossfade_ms: 40 };
}

describe('planPlay', () => {
  const p = project([clip('a', 0, 2), clip('b', 2, 2), clip('c', 5, 1)]);

  it('starts every clip from the beginning when play(0)', () => {
    const planned = planPlay(p, 0);
    expect(planned.map((x) => [x.clipId, x.when, x.offset, x.playDuration])).toEqual([
      ['a', 0, 0, 2],
      ['b', 2, 0, 2],
      ['c', 5, 0, 1],
    ]);
  });

  it('offsets into a clip that already started and skips finished ones', () => {
    const planned = planPlay(p, 2.5);
    expect(planned.map((x) => x.clipId)).toEqual(['b', 'c']);
    const b = planned.find((x) => x.clipId === 'b')!;
    expect(b.offset).toBeCloseTo(0.5);
    expect(b.when).toBeCloseTo(0);
    expect(b.playDuration).toBeCloseTo(1.5);
    const c = planned.find((x) => x.clipId === 'c')!;
    expect(c.offset).toBe(0);
    expect(c.when).toBeCloseTo(2.5);
  });

  it('respects an until bound (loop end)', () => {
    const planned = planPlay(p, 0, 3);
    expect(planned.map((x) => [x.clipId, x.playDuration])).toEqual([
      ['a', 2],
      ['b', 1],
    ]);
  });
});

describe('projectDuration', () => {
  it('is the end of the last clip', () => {
    expect(projectDuration(project([clip('a', 0, 2), clip('c', 5, 1)]))).toBe(6);
  });
});
