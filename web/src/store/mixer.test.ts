import { describe, it, expect } from 'vitest';
import { readMixerSettings, writeMixerSettings, DEFAULT_MIXER_SETTINGS } from './mixer';

describe('mixer settings contract', () => {
  it('defaults when empty', () => {
    expect(readMixerSettings({ settings: {} })).toEqual(DEFAULT_MIXER_SETTINGS);
  });
  it('round-trips and keeps foreign keys', () => {
    const mix = { settings: { other: 1 } };
    const next = { ...DEFAULT_MIXER_SETTINGS, crossfade_ms: 120, clip_fx: { c1: { eq_low: 2, eq_mid: 0, eq_high: -1 } } };
    const body = writeMixerSettings(mix, next);
    expect(body.settings.other).toBe(1);
    expect(readMixerSettings(body)).toEqual(next);
  });
});
