import type { MixerSettings, SnapMode } from './mixer';
import { DEFAULT_MIXER_SETTINGS, getClipEq, setClipEq } from './mixer';

export interface MixerUiState {
  settings: MixerSettings;
  selectedIds: string[];
  inspectorOpen: boolean;
  mixSettingsOpen: boolean;
}

export const initialMixerUi: MixerUiState = {
  settings: { ...DEFAULT_MIXER_SETTINGS, clip_fx: {} },
  selectedIds: [],
  inspectorOpen: true,
  mixSettingsOpen: false,
};

export type MixerUiAction =
  | { type: 'hydrate'; settings: MixerSettings }
  | { type: 'patchSettings'; patch: Partial<MixerSettings> }
  | { type: 'setSnap'; snap: SnapMode }
  | { type: 'setGrid'; grid_sec: number }
  | { type: 'setZoom'; zoom_px_per_sec: number }
  | { type: 'setCrossfade'; crossfade_ms: number }
  | { type: 'setFollow'; follow_playhead: boolean }
  | { type: 'setCollapsed'; collapsed_tracks: string[] }
  | { type: 'setEq'; clipId: string; eq: Partial<{ eq_low: number; eq_mid: number; eq_high: number }> }
  | { type: 'select'; ids: string[]; additive?: boolean }
  | { type: 'toggleInspector'; open?: boolean }
  | { type: 'toggleMixSettings'; open?: boolean };

export function mixerReducer(state: MixerUiState, action: MixerUiAction): MixerUiState {
  switch (action.type) {
    case 'hydrate':
      return { ...state, settings: { ...action.settings, clip_fx: { ...action.settings.clip_fx } } };
    case 'patchSettings':
      return { ...state, settings: { ...state.settings, ...action.patch } };
    case 'setSnap':
      return { ...state, settings: { ...state.settings, snap: action.snap } };
    case 'setGrid':
      return { ...state, settings: { ...state.settings, grid_sec: action.grid_sec } };
    case 'setZoom':
      return { ...state, settings: { ...state.settings, zoom_px_per_sec: action.zoom_px_per_sec } };
    case 'setCrossfade':
      return { ...state, settings: { ...state.settings, crossfade_ms: action.crossfade_ms } };
    case 'setFollow':
      return { ...state, settings: { ...state.settings, follow_playhead: action.follow_playhead } };
    case 'setCollapsed':
      return { ...state, settings: { ...state.settings, collapsed_tracks: action.collapsed_tracks } };
    case 'setEq':
      return { ...state, settings: setClipEq(state.settings, action.clipId, action.eq) };
    case 'select': {
      if (action.additive) {
        const set = new Set(state.selectedIds);
        for (const id of action.ids) {
          if (set.has(id)) set.delete(id);
          else set.add(id);
        }
        const selectedIds = Array.from(set);
        return { ...state, selectedIds, inspectorOpen: selectedIds.length > 0 ? true : state.inspectorOpen };
      }
      return { ...state, selectedIds: action.ids, inspectorOpen: action.ids.length > 0 ? true : state.inspectorOpen };
    }
    case 'toggleInspector':
      return { ...state, inspectorOpen: action.open ?? !state.inspectorOpen };
    case 'toggleMixSettings':
      return { ...state, mixSettingsOpen: action.open ?? !state.mixSettingsOpen };
    default:
      return state;
  }
}

export { getClipEq };
