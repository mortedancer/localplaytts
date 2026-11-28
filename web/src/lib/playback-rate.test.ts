import { describe, expect, it } from 'vitest';
import { applyRate, getPlaybackRate, setPlaybackRate } from './playback-rate';

describe('playback rate (D3)', () => {
  it('only the presets, remembered, applied with preservesPitch', () => {
    setPlaybackRate(1.5);
    expect(getPlaybackRate()).toBe(1.5);
    expect(localStorage.getItem('localplaytts.playbackRate')).toBe('1.5');
    setPlaybackRate(3);
    expect(getPlaybackRate()).toBe(1);
    const el = document.createElement('audio') as HTMLAudioElement & { preservesPitch?: boolean };
    applyRate(el, 1.25);
    expect(el.preservesPitch).toBe(true);
    expect(el.playbackRate).toBe(1.25);
  });
});
