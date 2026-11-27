/**
 * Test-only no-op engine (moved out of engine.ts in ui-integration so it is not part of
 * the production bundle). Import it only from *.test.ts / e2e helpers.
 */
import type { AudioEngine, EngineProject, EngineSnapshot } from '../types';

export class NullAudioEngine implements AudioEngine {
  private snap: EngineSnapshot = { status: 'idle', position: 0, duration: 0, loop: null, missing: [], error: null };
  private listeners = new Set<() => void>();
  private emit() { this.listeners.forEach((l) => l()); }
  async load(p: EngineProject) {
    let d = 0;
    for (const t of p.tracks) for (const c of t.clips) d = Math.max(d, c.start_time + c.duration);
    this.snap = { ...this.snap, status: 'ready', duration: d };
    this.emit();
  }
  async play() { /* replaced by WebAudioEngine */ }
  pause() { /* replaced */ }
  stop() { this.seek(0); }
  seek(s: number) { this.snap = { ...this.snap, position: Math.max(0, s) }; this.emit(); }
  setLoop(loop: { start: number; end: number } | null) { this.snap = { ...this.snap, loop }; this.emit(); }
  setClipFx() { /* replaced */ }
  setTrack() { /* replaced */ }
  setMaster() { /* replaced */ }
  async previewClip() { /* replaced */ }
  getPeaks() { return null; }
  getMeters() { return { l: -Infinity, r: -Infinity }; }
  getSnapshot() { return this.snap; }
  subscribe(l: () => void) { this.listeners.add(l); return () => { this.listeners.delete(l); }; }
  dispose() { this.listeners.clear(); }
}

