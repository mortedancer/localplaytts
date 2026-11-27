import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useClipPlayer } from './useClipPlayer';

class FakeMedia {
  src = '';
  currentTime = 0;
  duration = 7;
  paused = true;
  preload = '';
  private listeners: Record<string, Array<() => void>> = {};
  addEventListener(type: string, cb: () => void) {
    (this.listeners[type] ??= []).push(cb);
  }
  removeEventListener(type: string, cb: () => void) {
    this.listeners[type] = (this.listeners[type] ?? []).filter((x) => x !== cb);
  }
  play() {
    this.paused = false;
    FakeMedia.playing.add(this);
    return Promise.resolve();
  }
  pause() {
    this.paused = true;
    FakeMedia.playing.delete(this);
  }
  load() {
    (this.listeners.loadedmetadata ?? []).forEach((cb) => cb());
  }
  removeAttribute() { this.src = ''; }
  static playing = new Set<FakeMedia>();
}

describe('useClipPlayer', () => {
  beforeEach(() => {
    FakeMedia.playing.clear();
    vi.stubGlobal('Audio', FakeMedia);
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => setTimeout(() => cb(0), 16) as unknown as number);
    vi.stubGlobal('cancelAnimationFrame', (id: number) => clearTimeout(id));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('plays and reports position/duration', async () => {
    const { result } = renderHook(() => useClipPlayer('/a.wav'));
    expect(result.current.playing).toBe(false);
    await act(async () => { result.current.toggle(); });
    expect(result.current.playing).toBe(true);
    expect(result.current.duration).toBe(7);
    await act(async () => { result.current.seek(2); });
    expect(result.current.position).toBe(2);
  });

  it('stops the previous instance when another starts', async () => {
    const a = renderHook(() => useClipPlayer('/a.wav'));
    const b = renderHook(() => useClipPlayer('/b.wav'));
    await act(async () => { a.result.current.toggle(); });
    expect(a.result.current.playing).toBe(true);
    await act(async () => { b.result.current.toggle(); });
    expect(b.result.current.playing).toBe(true);
    expect(a.result.current.playing).toBe(false);
    expect(FakeMedia.playing.size).toBe(1);
  });
});
