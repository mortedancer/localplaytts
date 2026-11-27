import { describe, expect, it } from 'vitest';
import { DEFAULT_MIXER_SETTINGS, getClipEq, readMixerSettings, writeMixerSettings } from './mixer';
import { initialMixerUi, mixerReducer } from './mixer-reducer';

describe('mixerReducer', () => {
  it('hydrates, patches snap/zoom/eq and selects clips', () => {
    let state = mixerReducer(initialMixerUi, { type: 'hydrate', settings: { ...DEFAULT_MIXER_SETTINGS, snap: 'none', zoom_px_per_sec: 40 } });
    expect(state.settings.snap).toBe('none');
    state = mixerReducer(state, { type: 'setSnap', snap: 'grid' });
    expect(state.settings.snap).toBe('grid');
    state = mixerReducer(state, { type: 'setZoom', zoom_px_per_sec: 80 });
    expect(state.settings.zoom_px_per_sec).toBe(80);
    state = mixerReducer(state, { type: 'setEq', clipId: 'c1', eq: { eq_low: 6 } });
    expect(getClipEq(state.settings, 'c1')).toEqual({ eq_low: 6, eq_mid: 0, eq_high: 0 });
    state = mixerReducer(state, { type: 'select', ids: ['c1'] });
    expect(state.selectedIds).toEqual(['c1']);
    expect(state.inspectorOpen).toBe(true);
    state = mixerReducer(state, { type: 'toggleInspector', open: false });
    expect(state.inspectorOpen).toBe(false);
  });
});

describe('readMixerSettings / writeMixerSettings', () => {
  it('persists snap so a reload can restore the toggle', () => {
    const mix = { settings: { other: true } };
    const next = { ...DEFAULT_MIXER_SETTINGS, snap: 'none' as const, grid_sec: 0.5, clip_fx: { a: { eq_low: 6, eq_mid: 0, eq_high: 0 } } };
    const body = writeMixerSettings(mix, next);
    expect(body.settings.other).toBe(true);
    const read = readMixerSettings(body);
    expect(read.snap).toBe('none');
    expect(read.grid_sec).toBe(0.5);
    expect(read.clip_fx.a.eq_low).toBe(6);
  });
});
