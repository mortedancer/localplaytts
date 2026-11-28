import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import type { ChangeEvent, PointerEvent as ReactPointerEvent, WheelEvent as ReactWheelEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { rememberProject } from '@/lib/last-project';
import { api } from '@/api/client';
import {
  addTrack, deleteClip, deleteTrack, relayoutTracks, uploadTrackClip, addClip, waitJob,
} from '@/api/timeline';
import type { Mix, ProjectDetail, Track, TrackClip } from '@/types/models';
import { useAudioEngine } from '@/audio/useEngine';
import type { ClipFx } from '@/audio/types';
import ExportDialog from '@/components/ExportDialog';
import { IPlus } from '@/components/Icons';
import { dbToLinear } from '@/lib/format';
import { DEFAULT_ZOOM, MIN_ZOOM, MAX_ZOOM, contentXFromClient, fitZoom, zoomToCursor } from '@/lib/timeline-math';
import { collectSnapCandidates, snapClipMove, snapTime } from '@/timeline/snap';
import {
  getClipEq, isSnapEnabled, readMixerSettings, writeMixerSettings,
  type SnapMode,
} from '@/store/mixer';
import { initialMixerUi, mixerReducer } from '@/store/mixer-reducer';
import { createUndoStack } from '@/store/undo';
import TransportBar from '@/components/timeline/TransportBar';
import TrackHeader from '@/components/timeline/TrackHeader';
import Ruler from '@/components/timeline/Ruler';
import Lane from '@/components/timeline/Lane';
import Playhead, { SnapGuide } from '@/components/timeline/Playhead';
import Inspector from '@/components/timeline/Inspector';
import SfxImportDialog from '@/components/timeline/SfxImportDialog';
import { replaceCueFile } from '@/api/timeline';
import MasterBar from '@/components/timeline/MasterBar';
import MixSettingsPopover from '@/components/timeline/MixSettingsPopover';
import PlaybackRateControl from '@/components/PlaybackRateControl';
import { usePlaybackRate } from '@/lib/playback-rate';
import { getTempo, setTempo, tempoLabel, type TempoState } from '@/api/tempo';
import BulkBar from '@/components/timeline/BulkBar';
import { usePaidGenerate } from '@/lib/usePaidGenerate';
import { listActiveJobs } from '@/api/production';
import { t as tu } from '@/i18n';

const TRACK_COLORS: Record<string, string> = {
  music: '#c4a5e8', sfx: '#e8a54a', atmosphere: '#4ecdc4', voice: '#8b7cf7',
};
const MIN_DUR = 0.05;
const DEBOUNCE_MS = 300;

function clipTitle(clip: TrackClip, detail: ProjectDetail): string {
  if (!clip.line_id) return clip.name || tu('s.f1e2f4beb5');
  const line = detail.lines.find((l) => l.id === clip.line_id);
  const char = line?.character_id ? detail.characters.find((c) => c.id === line.character_id) : null;
  const raw = (line?.original_text || line?.marked_text || '').replace(/\[[^\]]*\]|<[^>]+>/g, ' ');
  const words = raw.trim().split(/\s+/).filter(Boolean).slice(0, 6).join(' ');
  const name = char?.name || clip.name || tu('s.56715c97d0');
  return words ? `${name}: ${words}` : name;
}

function allClips(tracks: Track[]): TrackClip[] {
  return tracks.flatMap((t) => (t.clips || []).map((c) => ({ ...c, track_id: t.id, color: c.color || t.color })));
}

function findClip(tracks: Track[], id: string): { track: Track; clip: TrackClip } | null {
  for (const track of tracks) {
    const clip = (track.clips || []).find((c) => c.id === id);
    if (clip) return { track, clip };
  }
  return null;
}

function durationOf(tracks: Track[]): number {
  let max = 0;
  for (const t of tracks) for (const c of t.clips || []) max = Math.max(max, (c.start_time || 0) + (c.duration || 0));
  return max;
}

function applyClip(detail: ProjectDetail, clipId: string, patch: Partial<TrackClip> & { track_id?: string }): ProjectDetail {
  const found = findClip(detail.tracks, clipId);
  if (!found) return detail;
  const nextTrackId = patch.track_id ?? found.track.id;
  const updated = { ...found.clip, ...patch, track_id: nextTrackId };
  return {
    ...detail,
    tracks: detail.tracks.map((t) => {
      const clips = (t.clips || []).filter((c) => c.id !== clipId);
      if (t.id === nextTrackId) return { ...t, clips: [...clips, updated] };
      return { ...t, clips };
    }),
  };
}

function applyTrack(detail: ProjectDetail, trackId: string, patch: Partial<Track>): ProjectDetail {
  return { ...detail, tracks: detail.tracks.map((t) => (t.id === trackId ? { ...t, ...patch } : t)) };
}

type DragMode = 'move' | 'trim-start' | 'trim-end' | 'fade-in' | 'fade-out';
type DragState = {
  mode: DragMode;
  grabOffsetPx: number;
  ids: string[];
  origins: Record<string, { start: number; duration: number; fade_in_ms: number; fade_out_ms: number; track_id: string }>;
  live: Record<string, { start: number; duration: number; fade_in_ms?: number; fade_out_ms?: number; track_id?: string }>;
  snapAt: number | null;
};

export default function Timeline() {
  const { id = '' } = useParams();
  const { engine, snap } = useAudioEngine();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [ui, dispatch] = useReducer(mixerReducer, initialMixerUi);
  const history = useMemo(() => createUndoStack(), []);
  const [, bump] = useState(0);
  const refreshHist = () => bump((n) => n + 1);
  const [exportOpen, setExportOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [addMenu, setAddMenu] = useState(false);
  const [sfxOpen, setSfxOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [trackMenu, setTrackMenu] = useState<string | null>(null);
  const [ctx, setCtx] = useState<{ x: number; y: number; clipId: string } | null>(null);
  const [confirm, setConfirm] = useState<{ ids: string[]; label: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [meters, setMeters] = useState({ l: -Infinity, r: -Infinity, hl: -Infinity, hr: -Infinity });
  const scrollRef = useRef<HTMLDivElement>(null);
  const headsRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const pendingType = useRef<'music' | 'sfx' | 'atmosphere'>('music');
  const skipMixWrite = useRef(true);
  const lastLoadKey = useRef('');
  const settingsRef = useRef(ui.settings);
  settingsRef.current = ui.settings;
  const detailRef = useRef(detail);
  detailRef.current = detail;
  const dragRef = useRef(drag);
  dragRef.current = drag;

  // pc7: «Open in the timeline» from the scene editor → only that scene's lines
  const [search, setSearch] = useSearchParams();
  const sceneFilter = search.get('scene');
  const paidGen = usePaidGenerate();
  const [band, setBand] = useState<{ x0: number; y0: number; x1: number; y1: number; additive: boolean; base: string[] } | null>(null);
  const bandRef = useRef(band);
  bandRef.current = band;

  // D3: listening speed (pitch kept) + the read-only «at export tempo» view
  const rate = usePlaybackRate();
  useEffect(() => { void engine.setRate?.(rate); }, [engine, rate]);
  const [tempoView, setTempoView] = useState(false);
  const [tempoInfo, setTempoInfo] = useState<TempoState | null>(null);
  useEffect(() => {
    if (!id) return;
    getTempo(id).then(setTempoInfo).catch(() => setTempoInfo(null));
  }, [id, tempoView]);
  const tempoActive = tempoView && !!tempoInfo?.layout;

  const baseTracks = useMemo(() => {
    if (!detail) return [];
    if (tempoActive && tempoInfo?.layout) {
      const L = tempoInfo.layout;
      return detail.tracks.map((t) => ({
        ...t,
        clips: (t.clips || []).map((c) => {
          const w = L[c.id];
          return w ? { ...c, start_time: w.start, duration: w.duration, tempo: w.tempo,
            fade_in_ms: Math.round(c.fade_in_ms / (w.tempo || 1)), fade_out_ms: Math.round(c.fade_out_ms / (w.tempo || 1)) } : c;
        }),
      }));
    }
    if (!drag) return detail.tracks;
    return detail.tracks.map((t) => ({
      ...t,
      clips: (t.clips || []).map((c) => {
        const live = drag.live[c.id];
        return live ? { ...c, start_time: live.start, duration: live.duration, fade_in_ms: live.fade_in_ms ?? c.fade_in_ms, fade_out_ms: live.fade_out_ms ?? c.fade_out_ms, track_id: live.track_id ?? c.track_id } : c;
      }).filter((c) => (drag.live[c.id]?.track_id ?? c.track_id) === t.id)
        .concat(
          allClips(detail.tracks)
            .filter((c) => drag.live[c.id]?.track_id && drag.live[c.id]!.track_id !== c.track_id && drag.live[c.id]!.track_id === t.id)
            .map((c) => {
              const live = drag.live[c.id]!;
              return { ...c, start_time: live.start, duration: live.duration, track_id: live.track_id! };
            }),
        ),
    }));
  }, [detail, drag, tempoActive, tempoInfo]);
  const sceneLineIds = useMemo(() => {
    if (!detail || !sceneFilter) return null;
    return new Set(detail.lines.filter((l) => l.scene_id === sceneFilter).map((l) => l.id));
  }, [detail, sceneFilter]);
  const tracks = useMemo(() => {
    if (!sceneLineIds) return baseTracks;
    // voice clips of other scenes are hidden; music / SFX / atmosphere stay (they span scenes)
    // SFX cues imported for another scene are hidden as well
    return baseTracks.map((t) => ({ ...t, clips: (t.clips || []).filter((c) => (c.line_id ? sceneLineIds.has(c.line_id) : !c.meta?.anchor?.scene_id || c.meta.anchor.scene_id === sceneFilter)) }));
  }, [baseTracks, sceneLineIds, sceneFilter]);
  const sceneTitle = sceneFilter ? detail?.scenes.find((x) => x.id === sceneFilter)?.title : null;
  const sceneFitDone = useRef<string | null>(null);

  const dur = useMemo(() => Math.max(durationOf(tracks), 1), [tracks]);
  const zoom = ui.settings.zoom_px_per_sec || DEFAULT_ZOOM;
  const playing = snap.status === 'playing';
  const selectedId = ui.selectedIds[0] ?? null;
  const selected = selectedId ? findClip(tracks, selectedId) : null;

  const reloadRef = useRef<(() => Promise<void>) | null>(null);
  const reload = useCallback(async () => {
    if (!id) return;
    const next = await api.getProject(id);
    setDetail(next);
    const settings = readMixerSettings(next.mix);
    dispatch({ type: 'hydrate', settings });
    skipMixWrite.current = true;
  }, [id]);
  reloadRef.current = reload;

  useEffect(() => {
    if (id) rememberProject(id);
    void reload();
  }, [id, reload]);

  // Persist mixer settings (snap, zoom, eq, …) with debounce.
  useEffect(() => {
    if (!detail || !id) return;
    if (skipMixWrite.current) { skipMixWrite.current = false; return; }
    const handle = window.setTimeout(() => {
      const d = detailRef.current;
      if (!d) return;
      void api.updateMix(id, writeMixerSettings(d.mix, settingsRef.current)).then((mix) => {
        setDetail((cur) => (cur ? { ...cur, mix } : cur));
      });
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [ui.settings, id, detail?.mix.id]);

  // Load the engine only when the clip layout / audio set changes — not on every fader tweak.
  useEffect(() => {
    if (!detail) return;
    const base = tempoActive ? baseTracks : detail.tracks;
    const src = sceneLineIds ? base.map((t) => ({ ...t, clips: (t.clips || []).filter((c) => !c.line_id || sceneLineIds.has(c.line_id)) })) : base;
    const key = JSON.stringify({
      pid: detail.project.id,
      xf: ui.settings.crossfade_ms,
      tv: tempoActive,
      t: src.map((tr) => [tr.id, (tr.clips || []).map((c) => [c.id, c.start_time, c.duration, c.audio_path, c.track_id, c.tempo ?? 1, c.muted ? 1 : 0])]),
    });
    if (key === lastLoadKey.current) return;
    lastLoadKey.current = key;
    void engine.load({
      projectId: detail.project.id,
      tracks: src,
      mix: { master_volume: detail.mix.master_volume, ducking: detail.mix.ducking, ducking_db: detail.mix.ducking_db },
      crossfade_ms: ui.settings.crossfade_ms,
    });
  }, [detail, engine, ui.settings.crossfade_ms, tempoActive, baseTracks, sceneLineIds]);

  // pc7: a scene opened from the editor — zoom to its lines and scroll there once
  useEffect(() => {
    if (!sceneFilter || !detail || sceneFitDone.current === sceneFilter) return;
    const clips = tracks.flatMap((t) => (t.clips || []).filter((c) => c.line_id));
    const el = scrollRef.current;
    if (!clips.length || !el) return;
    sceneFitDone.current = sceneFilter;
    const from = Math.min(...clips.map((c) => c.start_time));
    const to = Math.max(...clips.map((c) => c.start_time + c.duration));
    const z = fitZoom(to - from + 1, el.clientWidth || 800);
    dispatch({ type: 'setZoom', zoom_px_per_sec: z });
    requestAnimationFrame(() => { if (scrollRef.current) scrollRef.current.scrollLeft = Math.max(0, from * z - 24); });
  }, [sceneFilter, detail, tracks]);

  // Meters + peak hold.
  useEffect(() => {
    let raf = 0;
    let hl = -Infinity, hr = -Infinity, holdUntil = 0;
    const tick = () => {
      const m = engine.getMeters();
      const now = performance.now();
      if (m.l > hl || m.r > hr) holdUntil = now + 800;
      if (m.l > hl) hl = m.l;
      if (m.r > hr) hr = m.r;
      if (now > holdUntil) { hl = m.l; hr = m.r; }
      setMeters({ l: m.l, r: m.r, hl, hr });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [engine]);

  // Follow playhead.
  useEffect(() => {
    if (!ui.settings.follow_playhead || snap.status !== 'playing') return;
    const el = scrollRef.current;
    if (!el) return;
    const x = snap.position * zoom;
    if (x > el.scrollLeft + el.clientWidth * 0.85) {
      el.scrollLeft = Math.max(0, x - el.clientWidth * 0.2);
    }
  }, [snap.position, snap.status, ui.settings.follow_playhead, zoom]);

  function syncScroll(from: 'lanes' | 'heads') {
    const a = scrollRef.current, b = headsRef.current;
    if (!a || !b) return;
    if (from === 'lanes') b.scrollTop = a.scrollTop;
    else a.scrollTop = b.scrollTop;
  }

  const togglePlay = useCallback(() => {
    if (engine.getSnapshot().status === 'playing') engine.pause();
    else void engine.play();
  }, [engine]);

  const seekTo = useCallback((sec: number) => {
    engine.seek(Math.max(0, sec));
  }, [engine]);

  const setZoom = (next: number, pointerX?: number) => {
    const el = scrollRef.current;
    const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, next));
    if (el && pointerX != null) {
      const res = zoomToCursor({ pointerX, scrollLeft: el.scrollLeft, oldZoom: zoom, newZoom: z });
      dispatch({ type: 'setZoom', zoom_px_per_sec: res.zoom });
      requestAnimationFrame(() => { if (scrollRef.current) scrollRef.current.scrollLeft = res.scrollLeft; });
    } else {
      dispatch({ type: 'setZoom', zoom_px_per_sec: z });
    }
  };

  const pushCmd = (label: string, undo: () => void | Promise<void>, redo: () => void | Promise<void>) => {
    history.push({ label, undo, redo });
    refreshHist();
  };

  async function commitClip(clipId: string, before: Partial<TrackClip> & { track_id: string }, after: Partial<TrackClip> & { track_id: string }, label: string) {
    if (!id || !detail) return;
    setDetail((d) => (d ? applyClip(d, clipId, after) : d));
    await api.updateClip(id, { id: clipId, ...after });
    engine.setClipFx(clipId, after as Partial<ClipFx>);
    pushCmd(label, async () => {
      setDetail((d) => (d ? applyClip(d, clipId, before) : d));
      await api.updateClip(id, { id: clipId, ...before });
    }, async () => {
      setDetail((d) => (d ? applyClip(d, clipId, after) : d));
      await api.updateClip(id, { id: clipId, ...after });
    });
  }

  const fxTimer = useRef<number>(0);
  const fxPending = useRef<{ clipId: string; trackId: string; patch: Partial<TrackClip> } | null>(null);
  const sliderUndo = useRef<{ clipId: string; before: Partial<TrackClip> } | null>(null);
  function liveClipPatch(clipId: string, patch: Partial<TrackClip>, persist: boolean) {
    if (!detail || !id) return;
    const found = findClip(detail.tracks, clipId);
    if (!found) return;
    setDetail((d) => (d ? applyClip(d, clipId, patch) : d));
    engine.setClipFx(clipId, {
      volume: patch.volume ?? found.clip.volume,
      pan: patch.pan ?? found.clip.pan,
      fade_in_ms: patch.fade_in_ms ?? found.clip.fade_in_ms,
      fade_out_ms: patch.fade_out_ms ?? found.clip.fade_out_ms,
      ...getClipEq(ui.settings, clipId),
    });
    if (!persist) return;
    // ui-integration: merge pending slider edits per clip so a fade change within the debounce
    // window no longer drops a just-made volume/pan change (one shared timer used to keep only the last field).
    const pending = fxPending.current;
    if (pending && pending.clipId !== clipId) {
      window.clearTimeout(fxTimer.current);
      void api.updateClip(id, { id: pending.clipId, track_id: pending.trackId, ...pending.patch });
      fxPending.current = null;
    }
    const merged = { ...(fxPending.current?.patch ?? {}), ...patch };
    fxPending.current = { clipId, trackId: found.track.id, patch: merged };
    window.clearTimeout(fxTimer.current);
    fxTimer.current = window.setTimeout(() => {
      const p = fxPending.current;
      fxPending.current = null;
      if (p) void api.updateClip(id, { id: p.clipId, track_id: p.trackId, ...p.patch });
    }, DEBOUNCE_MS);
  }


  const onWheel = (e: ReactWheelEvent) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const el = scrollRef.current;
    if (!el) return;
    const pointerX = e.clientX - el.getBoundingClientRect().left;
    const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
    setZoom(zoom * factor, pointerX);
  };

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const handler = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const pointerX = e.clientX - el.getBoundingClientRect().left;
      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      const current = settingsRef.current.zoom_px_per_sec || DEFAULT_ZOOM;
      const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current * factor));
      const res = zoomToCursor({ pointerX, scrollLeft: el.scrollLeft, oldZoom: current, newZoom: next });
      dispatch({ type: 'setZoom', zoom_px_per_sec: res.zoom });
      el.scrollLeft = res.scrollLeft;
    };
    el.addEventListener('wheel', handler, { passive: false });
    return () => el.removeEventListener('wheel', handler);
  }, []);


  const startDrag = (e: ReactPointerEvent, clip: TrackClip, track: Track, mode: DragMode) => {
    e.preventDefault();
    e.stopPropagation();
    if (tempoActive) return; // the export-tempo view is read-only (positions are computed)
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    const el = scrollRef.current;
    if (!el) return;
    const x = contentXFromClient(e.clientX, el.getBoundingClientRect().left, el.scrollLeft);
    const ids = ui.selectedIds.includes(clip.id) && mode === 'move' ? ui.selectedIds.slice() : [clip.id];
    const origins: DragState['origins'] = {};
    for (const cid of ids) {
      const f = findClip(tracks, cid);
      if (!f) continue;
      origins[cid] = { start: f.clip.start_time, duration: f.clip.duration, fade_in_ms: f.clip.fade_in_ms, fade_out_ms: f.clip.fade_out_ms, track_id: f.track.id };
    }
    origins[clip.id] = { start: clip.start_time, duration: clip.duration, fade_in_ms: clip.fade_in_ms, fade_out_ms: clip.fade_out_ms, track_id: track.id };
    setDrag({
      mode,
      grabOffsetPx: x - clip.start_time * zoom,
      ids: Object.keys(origins),
      origins,
      live: Object.fromEntries(Object.entries(origins).map(([k, v]) => [k, { start: v.start, duration: v.duration, fade_in_ms: v.fade_in_ms, fade_out_ms: v.fade_out_ms, track_id: v.track_id }])),
      snapAt: null,
    });
    const additive = e.shiftKey || e.ctrlKey || e.metaKey;
    if (!ui.selectedIds.includes(clip.id) && !additive) dispatch({ type: 'select', ids: [clip.id] });
  };

  // pc7: click = select only this; Shift/Ctrl/⌘ = add / remove; after a group drag the selection stays
  const dragMoved = useRef(false);
  const clickClip = (e: React.MouseEvent, clip: TrackClip) => {
    e.stopPropagation();
    const additive = e.shiftKey || e.ctrlKey || e.metaKey;
    if (additive) dispatch({ type: 'select', ids: [clip.id], additive: true });
    else if (!dragMoved.current) dispatch({ type: 'select', ids: [clip.id] });
    dragMoved.current = false;
  };

  // pc7: rubber-band selection on the empty lane area (mouse / pen; touch keeps scrolling)
  const startBand = (e: ReactPointerEvent) => {
    if (e.button !== 0 || e.pointerType === 'touch') return;
    const t = e.target as HTMLElement;
    if (t.closest('.clip') || t.closest('.ruler') || t.closest('button') || t.closest('.bulk-bar')) return;
    const host = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const x = e.clientX - host.left, y = e.clientY - host.top;
    const additive = e.shiftKey || e.ctrlKey || e.metaKey;
    setBand({ x0: x, y0: y, x1: x, y1: y, additive, base: additive ? ui.selectedIds.slice() : [] });
  };
  useEffect(() => {
    if (!band) return;
    const host = scrollRef.current?.querySelector('.timeline-content') as HTMLElement | null;
    const move = (e: PointerEvent) => {
      const b = bandRef.current;
      if (!b || !host) return;
      const r = host.getBoundingClientRect();
      setBand({ ...b, x1: e.clientX - r.left, y1: e.clientY - r.top });
    };
    const up = () => {
      const b = bandRef.current;
      setBand(null);
      if (!b || !host) return;
      const small = Math.abs(b.x1 - b.x0) < 4 && Math.abs(b.y1 - b.y0) < 4;
      if (small) { if (!b.additive) dispatch({ type: 'select', ids: [] }); return; }
      const r = host.getBoundingClientRect();
      const L = r.left + Math.min(b.x0, b.x1), R = r.left + Math.max(b.x0, b.x1);
      const T = r.top + Math.min(b.y0, b.y1), B = r.top + Math.max(b.y0, b.y1);
      const hit: string[] = [];
      host.querySelectorAll<HTMLElement>('.clip[data-clip-id]').forEach((el) => {
        const c = el.getBoundingClientRect();
        if (c.right >= L && c.left <= R && c.bottom >= T && c.top <= B) hit.push(el.dataset.clipId!);
      });
      dispatch({ type: 'select', ids: Array.from(new Set([...b.base, ...hit])) });
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
    };
  }, [band !== null]); // eslint-disable-line react-hooks/exhaustive-deps

  // pc7: bulk actions on the selection — one undo step each
  const selectedClips = useMemo(() => ui.selectedIds.map((cid) => findClip(detail?.tracks ?? [], cid)).filter(Boolean) as { track: Track; clip: TrackClip }[], [ui.selectedIds, detail]);
  const selectedLineIds = useMemo(() => Array.from(new Set(selectedClips.map((x) => x.clip.line_id).filter(Boolean) as string[])), [selectedClips]);
  function fxOf(c: TrackClip): Partial<ClipFx> {
    return { volume: c.muted ? 0 : c.volume, pan: c.pan, fade_in_ms: c.fade_in_ms, fade_out_ms: c.fade_out_ms, ...getClipEq(ui.settings, c.id) };
  }
  async function bulkPatch(label: string, make: (c: TrackClip) => Partial<TrackClip> | null) {
    if (!id || !detail) return;
    const selLines = new Set(selectedClips.map((x) => x.clip.line_id).filter(Boolean) as string[]);
    const items = selectedClips.map(({ clip, track }) => {
      const after = make(clip);
      // a cue anchored to a selected line follows that line on the server — don't move it twice
      if (after && 'start_time' in after && clip.meta?.anchor?.line_id && selLines.has(clip.meta.anchor.line_id)) return null;
      if (!after) return null;
      const before: Partial<TrackClip> = {};
      for (const k of Object.keys(after) as (keyof TrackClip)[]) (before as Record<string, unknown>)[k] = clip[k];
      return { id: clip.id, track_id: track.id, before, after };
    }).filter(Boolean) as { id: string; track_id: string; before: Partial<TrackClip>; after: Partial<TrackClip> }[];
    if (!items.length) return;
    const apply = async (which: 'before' | 'after') => {
      setDetail((d) => {
        let next = d;
        for (const it of items) if (next) next = applyClip(next, it.id, it[which]);
        return next;
      });
      for (const it of items) {
        const cur = findClip(detailRef.current?.tracks ?? [], it.id)?.clip;
        if (cur) engine.setClipFx(it.id, fxOf({ ...cur, ...it[which] } as TrackClip));
      }
      await Promise.all(items.map((it) => api.updateClip(id, { id: it.id, track_id: it.track_id, ...it[which] })));
      const cues = (detailRef.current?.tracks ?? []).some((t) => (t.clips || []).some((c) => c.meta?.anchor));
      if (cues && items.some((it) => 'start_time' in it.after && findClip(detailRef.current?.tracks ?? [], it.id)?.clip.line_id)) await reloadRef.current?.();
    };
    await apply('after');
    pushCmd(label, () => apply('before'), () => apply('after'));
  }
  const bulkGain = (db: number) => void bulkPatch(tu('t.ede4fdeef3', { p0: db > 0 ? '+' : '', p1: db }), (c) => ({ volume: Math.min(4, Math.max(0, (c.volume ?? 1) * dbToLinear(db))) }));
  const bulkFades = (fin: number | null, fout: number | null) => void bulkPatch(tu('s.e30bf3ec6b'), (c) => {
    const p: Partial<TrackClip> = {};
    if (fin != null) p.fade_in_ms = Math.min(Math.round(fin), Math.round(c.duration * 1000));
    if (fout != null) p.fade_out_ms = Math.min(Math.round(fout), Math.round(c.duration * 1000));
    return p;
  });
  const bulkNudge = (sec: number) => void bulkPatch(tu('t.410a7b0fcf', { p0: sec > 0 ? '+' : '', p1: sec }), (c) => ({ start_time: Math.max(0, Math.round((c.start_time + sec) * 1000) / 1000) }));
  const bulkMute = (muted: boolean) => void bulkPatch(muted ? tu('s.db42c2a214') : tu('s.a07b8e6b73'), () => ({ muted }));
  async function bulkTempo(t: number | null) {
    if (!id || !selectedLineIds.length) return;
    const prev = await getTempo(id);
    const before = new Map<number | null, string[]>();
    for (const lid of selectedLineIds) {
      const v = prev.lines[lid] ?? null;
      before.set(v, [...(before.get(v) ?? []), lid]);
    }
    const ids = selectedLineIds.slice();
    const doIt = async () => { setTempoInfo(await setTempo(id, 'line', t, ids)); };
    const undoIt = async () => {
      let last: TempoState | null = null;
      for (const [v, lids] of before) last = await setTempo(id, 'line', v, lids);
      if (last) setTempoInfo(last);
    };
    await doIt();
    pushCmd(tu('t.328056fc32', { p0: tempoLabel(t) }), undoIt, doIt);
  }
  async function bulkRevoice() {
    if (!id || !selectedLineIds.length) return;
    const job = await paidGen.run(id, 'line', selectedLineIds, true, true, tu('t.49e22d830f', { p0: selectedLineIds.length }));
    if (!job) return;
    setBusy(tu('t.b228b4511d', { p0: selectedLineIds.length }));
    try { await waitJob(job.id); await reloadAudio(); } finally { setBusy(null); }
  }
  const bulkTempoValue = (() => {
    if (!tempoInfo || !selectedLineIds.length) return null;
    const vals = new Set(selectedLineIds.map((l) => tempoInfo.lines[l] ?? null));
    return vals.size === 1 ? [...vals][0] : null;
  })();

  useEffect(() => {
    if (!drag) return;
    const move = (e: PointerEvent) => {
      const d = dragRef.current;
      const el = scrollRef.current;
      const det = detailRef.current;
      if (!d || !el || !det) return;
      const settings = settingsRef.current;
      const alt = e.altKey;
      const x = contentXFromClient(e.clientX, el.getBoundingClientRect().left, el.scrollLeft);
      const snapsOn = isSnapEnabled(settings.snap) && !alt;
      const candidates = collectSnapCandidates({
        clips: allClips(det.tracks),
        excludeIds: d.ids,
        playhead: engine.getSnapshot().position,
        gridSec: settings.grid_sec,
        from: 0,
        to: dur + 30,
      });
      const live: DragState['live'] = { ...d.live };
      let snapAt: number | null = null;
      const primary = d.ids[0];
      const origin = d.origins[primary];
      if (d.mode === 'move') {
        const raw = Math.max(0, (x - d.grabOffsetPx) / zoom);
        const moved = snapClipMove({ start: raw, duration: origin.duration, candidates, pixelsPerSecond: zoom, enabled: snapsOn });
        const delta = moved.start - origin.start;
        if (moved.snapped) snapAt = moved.time;
        // track under pointer
        const hit = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-track-id]') as HTMLElement | null;
        const overId = hit?.dataset.trackId;
        const fromTrack = det.tracks.find((t) => t.id === origin.track_id);
        const toTrack = overId ? det.tracks.find((t) => t.id === overId) : undefined;
        const newTrack = toTrack && fromTrack && toTrack.type === fromTrack.type ? toTrack.id : origin.track_id;
        for (const cid of d.ids) {
          const o = d.origins[cid];
          live[cid] = { start: Math.max(0, o.start + delta), duration: o.duration, track_id: cid === primary ? newTrack : o.track_id };
        }
      } else if (d.mode === 'trim-start') {
        const rawEdge = Math.max(0, x / zoom);
        const r = snapTime({ candidates, pointerTime: rawEdge, pixelsPerSecond: zoom, enabled: snapsOn });
        const edge = r.time;
        if (r.snapped) snapAt = r.time;
        const end = origin.start + origin.duration;
        const start = Math.min(edge, end - MIN_DUR);
        live[primary] = { start, duration: end - start, track_id: origin.track_id };
      } else if (d.mode === 'trim-end') {
        const rawEdge = Math.max(0, x / zoom);
        const r = snapTime({ candidates, pointerTime: rawEdge, pixelsPerSecond: zoom, enabled: snapsOn });
        const edge = r.time;
        if (r.snapped) snapAt = r.time;
        const start = origin.start;
        const duration = Math.max(MIN_DUR, edge - start);
        live[primary] = { start, duration, track_id: origin.track_id };
      } else if (d.mode === 'fade-in') {
        const rel = Math.max(0, Math.min(origin.duration, x / zoom - origin.start));
        live[primary] = { start: origin.start, duration: origin.duration, fade_in_ms: Math.round(rel * 1000), track_id: origin.track_id };
      } else if (d.mode === 'fade-out') {
        const end = origin.start + origin.duration;
        const rel = Math.max(0, Math.min(origin.duration, end - x / zoom));
        live[primary] = { start: origin.start, duration: origin.duration, fade_out_ms: Math.round(rel * 1000), track_id: origin.track_id };
      }
      setDrag({ ...d, live, snapAt, grabOffsetPx: d.grabOffsetPx });
    };
    const up = () => {
      const d = dragRef.current;
      const det = detailRef.current;
      setDrag(null);
      if (!d || !det || !id) return;
      const tasks: Promise<void>[] = [];
      dragMoved.current = d.ids.some((cid) => { const a = d.live[cid], b = d.origins[cid]; return !!a && (a.start !== b.start || a.duration !== b.duration); });
      for (const cid of d.ids) {
        const before = d.origins[cid];
        const after = d.live[cid];
        if (!after) continue;
        const changed = before.start !== after.start || before.duration !== after.duration
          || before.track_id !== (after.track_id ?? before.track_id)
          || (after.fade_in_ms != null && after.fade_in_ms !== before.fade_in_ms)
          || (after.fade_out_ms != null && after.fade_out_ms !== before.fade_out_ms);
        if (!changed) continue;
        const patch: Partial<TrackClip> & { track_id: string } = {
          start_time: after.start,
          duration: after.duration,
          track_id: after.track_id ?? before.track_id,
        };
        if (after.fade_in_ms != null) patch.fade_in_ms = after.fade_in_ms;
        if (after.fade_out_ms != null) patch.fade_out_ms = after.fade_out_ms;
        tasks.push(commitClip(cid, { start_time: before.start, duration: before.duration, track_id: before.track_id, fade_in_ms: before.fade_in_ms, fade_out_ms: before.fade_out_ms }, patch, d.mode === 'move' ? tu('s.4ee5fcaa81') : d.mode.startsWith('trim') ? tu('s.34f420a1a8') : tu('s.a4103b2574')));
      }
      // pc7: SFX cues anchored to a moved line are re-placed by the server → fetch them
      const movedLine = d.ids.some((cid) => { const f = findClip(det.tracks, cid); return !!f?.clip.line_id; });
      const hasCues = det.tracks.some((t) => (t.clips || []).some((c) => c.meta?.anchor));
      void Promise.all(tasks).then(() => { if (movedLine && hasCues && tasks.length) void reloadRef.current?.(); });
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
    };
  }, [drag, zoom, dur, engine, id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
      else if (e.key === 'Home') { e.preventDefault(); engine.stop(); }
      else if (e.key === 'End') { e.preventDefault(); seekTo(dur); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); seekTo(engine.getSnapshot().position - (settingsRef.current.grid_sec || 1)); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); seekTo(engine.getSnapshot().position + (settingsRef.current.grid_sec || 1)); }
      else if (e.key === 'Delete' || e.key === 'Backspace') {
        if (ui.selectedIds.length) setConfirm({ ids: ui.selectedIds.slice(), label: tu('s.9308f37d4e') });
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        void (e.shiftKey ? history.redo() : history.undo()).then(refreshHist);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault();
        void history.redo().then(refreshHist);
      } else if (e.key === 'Escape') {
        setMoreOpen(false); setAddMenu(false); setTrackMenu(null); setCtx(null); setConfirm(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [togglePlay, engine, seekTo, dur, ui.selectedIds, history]);

  useEffect(() => {
    const close = () => { setMoreOpen(false); setAddMenu(false); setTrackMenu(null); setCtx(null); };
    window.addEventListener('mousedown', close);
    return () => window.removeEventListener('mousedown', close);
  }, []);

  async function onRelayout() {
    if (!id) return;
    const before = detailRef.current;
    const tracks = await relayoutTracks(id, 0.3);
    await reload();
    pushCmd(tu('s.6d7beceb9c'), async () => {
      if (!before) return;
      for (const t of before.tracks) for (const c of t.clips || []) {
        await api.updateClip(id, { id: c.id, track_id: t.id, start_time: c.start_time });
      }
      await reload();
    }, async () => { await relayoutTracks(id, 0.3); await reload(); });
    void tracks;
  }

  async function doDelete(ids: string[]) {
    if (!id || !detail) return;
    const snapshots = ids.map((cid) => {
      const f = findClip(detail.tracks, cid);
      return f ? { ...f.clip, track_id: f.track.id } : null;
    }).filter(Boolean) as (TrackClip & { track_id: string })[];
    for (const s of snapshots) {
      setDetail((d) => d ? { ...d, tracks: d.tracks.map((t) => ({ ...t, clips: (t.clips || []).filter((c) => c.id !== s.id) })) } : d);
      await deleteClip(id, s.id);
    }
    dispatch({ type: 'select', ids: [] });
    pushCmd(tu('s.b729f75794'), async () => {
      for (const s of snapshots) {
        await addClip(id, s.track_id, s);
      }
      await reload();
    }, async () => {
      for (const s of snapshots) await deleteClip(id, s.id);
      await reload();
    });
  }

  async function regenerate(clip: TrackClip) {
    if (!id || !clip.line_id) return;
    setBusy(tu('s.f13769b2df'));
    setCtx(null);
    try {
      // pc-run-fixes-10: a paid (RunPod) line needs the price confirmed — the old direct call got
      // a 428; free lines still go straight through (no dialog when the estimate is free)
      const job = await paidGen.run(id, 'line', [clip.line_id], true, false, tu('s.1e5d974969'));
      if (!job) return;
      // pc-run-fixes-10 G: no 60 s limit — a RunPod line may wait in RunPod's queue for minutes
      await waitJob(job.id, Infinity, (j) => {
        if (!['done', 'partial', 'error', 'cancelled', 'interrupted'].includes(j.status)) {
          setBusy(tu('s.2bf2e1f3f0'));
        }
      });
      await reloadAudio();
    } finally {
      setBusy(null);
    }
  }

  async function reloadAudio() {
    await reload();
    const d = detailRef.current;
    if (d) {
      await engine.load({
        projectId: d.project.id,
        tracks: d.tracks,
        mix: { master_volume: d.mix.master_volume, ducking: d.mix.ducking, ducking_db: d.mix.ducking_db },
        crossfade_ms: settingsRef.current.crossfade_ms,
      });
    }
  }

  // pc-run-fixes-10 G: after a reload the timeline re-attaches to jobs still running for this project
  useEffect(() => {
    if (!id) return;
    let alive = true;
    listActiveJobs(id).then(async (jobs) => {
      if (!alive || !jobs.length) return;
      setBusy(tu('t.d9bef440bf', { p0: jobs.length, p1: jobs.length === 1 ? tu('s.01e3750e1b') : tu('s.a5ae179056') }));
      try {
        for (const j of jobs) await waitJob(j.id);
        if (alive) await reloadAudio();
      } finally {
        if (alive) setBusy(null);
      }
    }).catch(() => { /* offline: nothing to follow */ });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  async function onAddTrack(type: 'music' | 'sfx' | 'atmosphere') {
    pendingType.current = type;
    setAddMenu(false);
    fileRef.current?.click();
  }

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !id) return;
    const type = pendingType.current;
    const labels = { music: tu('s.19ecb2b493'), sfx: 'SFX', atmosphere: tu('s.acaff626b0') };
    const track = await addTrack(id, { type, name: labels[type], color: TRACK_COLORS[type] });
    setDetail((d) => d ? { ...d, tracks: [...d.tracks, { ...track, clips: track.clips || [] }] } : d);
    try {
      const clip = await uploadTrackClip(id, track.id, file);
      setDetail((d) => d ? { ...d, tracks: d.tracks.map((t) => t.id === track.id ? { ...t, clips: [...(t.clips || []), clip] } : t) } : d);
      dispatch({ type: 'select', ids: [clip.id] });
    } catch (err) {
      setBusy(err instanceof Error ? err.message : tu('s.6fb7608191'));
      setTimeout(() => setBusy(null), 4000);
    }
  }

  if (!detail) return <div className="page">{tu('common.loading')}</div>;

  const hasClips = allClips(tracks).length > 0;
  const collapsed = new Set(ui.settings.collapsed_tracks);
  const eq = selected ? getClipEq(ui.settings, selected.clip.id) : { eq_low: 0, eq_mid: 0, eq_high: 0 };
  const contentWidth = Math.max(dur + 1, 1) * zoom;


  function onMix(patch: Partial<Mix>) {
    if (!id) return;
    setDetail((d) => d ? { ...d, mix: { ...d.mix, ...patch } } : d);
    void api.updateMix(id, patch);
  }

  return (
    <div
      className={'mixer-shell' + (ui.inspectorOpen && selected ? '' : ' inspector-closed')}
      data-screen="timeline"
      tabIndex={0}
    >
      {/* Yuzi #10: the mixer is a desktop tool — on a phone say so instead of a broken form */}
      <div className="mixer-mobile-note" data-testid="timeline-mobile-note">{tu('s.e395ad284f')}</div>
      <TransportBar
        projectId={id}
        playing={playing}
        zoomPct={(zoom / DEFAULT_ZOOM) * 100}
        snap={ui.settings.snap}
        crossfadeMs={ui.settings.crossfade_ms}
        canUndo={history.canUndo}
        canRedo={history.canRedo}
        undoLabel={history.undoLabel}
        moreOpen={moreOpen}
        onToggleMore={() => setMoreOpen((v) => !v)}
        onPlay={togglePlay}
        onStop={() => engine.stop()}
        atStart={snap.position < 0.001}
        onZoomOut={() => setZoom(zoom / 1.2)}
        onZoomIn={() => setZoom(zoom * 1.2)}
        onFit={() => {
          const w = scrollRef.current?.clientWidth ?? 800;
          setZoom(fitZoom(dur, w));
        }}
        onSnap={(s: SnapMode) => dispatch({ type: 'setSnap', snap: s })}
        onCrossfade={(ms) => dispatch({ type: 'setCrossfade', crossfade_ms: ms })}
        onUndo={() => { void history.undo().then(refreshHist); }}
        onRedo={() => { void history.redo().then(refreshHist); }}
        onExport={() => setExportOpen(true)}
        onMixSettings={() => dispatch({ type: 'toggleMixSettings', open: true })}
        onRelayout={() => { void onRelayout(); }}
      />

      <div className="mixer-body">
        <aside className="track-list">
          <div className="track-list-head">
            <b>{tu('s.bccafb149d')}</b>
            <span style={{ position: 'relative' }} onMouseDown={(e) => e.stopPropagation()}>
              <button type="button" className="icon-btn" data-testid="add-track" title={tu('s.c19f1ecb46')} onClick={() => setAddMenu((v) => !v)}><IPlus /></button>
              {addMenu && (
                <div className="ctx-menu" style={{ position: 'absolute', right: 0, top: 28, zIndex: 20 }} data-testid="add-track-menu">
                  <button type="button" onClick={() => void onAddTrack('music')}>{tu('s.19ecb2b493')}</button>
                  <button type="button" onClick={() => void onAddTrack('sfx')}>SFX</button>
                  <button type="button" onClick={() => void onAddTrack('atmosphere')}>{tu('s.acaff626b0')}</button>
                  <button type="button" data-testid="sfx-import-open" onClick={() => { setAddMenu(false); setSfxOpen(true); }}>{tu('s.39ccdd9f04')}</button>
                </div>
              )}
            </span>
          </div>
          <div className="track-headers" ref={headsRef} onScroll={() => syncScroll('heads')}>
            {tracks.map((t) => (
              <div key={t.id} style={{ position: 'relative' }} onMouseDown={(e) => e.stopPropagation()}>
                <TrackHeader
                  track={t}
                  collapsed={collapsed.has(t.id)}
                  menuOpen={trackMenu === t.id}
                  onMenu={() => setTrackMenu((cur) => cur === t.id ? null : t.id)}
                  onPatch={(patch) => {
                    const before = { volume: t.volume, pan: t.pan, muted: t.muted, solo: t.solo };
                    setDetail((d) => d ? applyTrack(d, t.id, patch) : d);
                    engine.setTrack(t.id, patch);
                    void api.updateTrack(id, { id: t.id, ...patch });
                    if ('volume' in patch || 'pan' in patch) {
                      // slider; undo recorded lightly
                    } else {
                      pushCmd(tu('s.59fc0d5ee4'), async () => { setDetail((d) => d ? applyTrack(d, t.id, before) : d); await api.updateTrack(id, { id: t.id, ...before }); engine.setTrack(t.id, before); },
                        async () => { setDetail((d) => d ? applyTrack(d, t.id, patch) : d); await api.updateTrack(id, { id: t.id, ...patch }); engine.setTrack(t.id, patch); });
                    }
                  }}
                  onRename={(name) => {
                    const before = t.name;
                    setDetail((d) => d ? applyTrack(d, t.id, { name }) : d);
                    void api.updateTrack(id, { id: t.id, name });
                    pushCmd(tu('s.be70f4891f'), async () => { setDetail((d) => d ? applyTrack(d, t.id, { name: before }) : d); await api.updateTrack(id, { id: t.id, name: before }); },
                      async () => { setDetail((d) => d ? applyTrack(d, t.id, { name }) : d); await api.updateTrack(id, { id: t.id, name }); });
                  }}
                  onColor={(color) => { setDetail((d) => d ? applyTrack(d, t.id, { color }) : d); void api.updateTrack(id, { id: t.id, color }); }}
                  onDelete={() => { void deleteTrack(id, t.id).then(() => setDetail((d) => d ? { ...d, tracks: d.tracks.filter((x) => x.id !== t.id) } : d)); }}
                />
              </div>
            ))}
          </div>
          <button
            type="button"
            className="btn ghost sm collapse-all"
            data-testid="collapse-all"
            onClick={() => {
              const all = tracks.map((t) => t.id);
              const next = collapsed.size === all.length ? [] : all;
              dispatch({ type: 'setCollapsed', collapsed_tracks: next });
            }}
          >
            {collapsed.size === tracks.length && tracks.length > 0 ? tu('s.6b32e2a74c') : tu('s.19d3f7ca16')}
          </button>
        </aside>

        <section className="timeline-center">
          <div className="timeline-tools">
            <div className="left">
              <span>{tu('s.623c81e79b')}</span>
              <PlaybackRateControl testId="timeline-rate" compact />
              <label className="chip-btn" title={tu('s.0d2f52a691')}>
                <input type="checkbox" checked={tempoView} onChange={(e) => setTempoView(e.target.checked)} data-testid="timeline-tempo-view" />
                <span className="tempo-view-long">{tu('s.4b9d714fd8')}</span><span className="tempo-view-short">{tu('s.e0d826c09c')}</span>{tempoInfo ? ` (${tempoLabel(tempoInfo.project)})` : ''}
              </label>
              {tempoActive && <span className="muted" data-testid="timeline-tempo-note">{tu('s.7c633e6c7e')}</span>}
            </div>
            <label className="chip-btn">{tu('s.53c015bd78')}<select data-testid="grid-select" className="chip-btn" value={String(ui.settings.grid_sec)} onChange={(e) => dispatch({ type: 'setGrid', grid_sec: +e.target.value })}>
                {[0.1, 0.5, 1, 5, 10, 30].map((s) => <option key={s} value={s}>{s < 1 ? tu('t.2dd8ed31ee', { p0: s }) : tu('t.654c09fb93', { p0: s })}</option>)}
              </select>
            </label>
          </div>
          <div className="timeline-banner">
          {sceneFilter && (
            <div className="scene-filter-bar" data-testid="timeline-scene-filter">
              {tu('s.e0242ba450')}{' '}<b>{sceneTitle || '—'}</b> {tu('s.86918b5e4a')}<button type="button" className="btn ghost sm" onClick={() => { const n = new URLSearchParams(search); n.delete('scene'); setSearch(n); sceneFitDone.current = null; }} data-testid="timeline-scene-filter-clear">{tu('s.9d04f022e0')}</button>
              <Link to={`/project/${id}`} className="btn ghost sm">{tu('s.49be21a7c2')}</Link>
            </div>
          )}
          </div>
          {ui.selectedIds.length > 0 && !tempoActive && (
            <BulkBar
              count={ui.selectedIds.length}
              lineCount={selectedLineIds.length}
              allMuted={selectedClips.length > 0 && selectedClips.every((x) => x.clip.muted)}
              tempo={bulkTempoValue}
              busy={!!busy}
              onGain={bulkGain}
              onTempo={(t) => void bulkTempo(t)}
              onFades={bulkFades}
              onNudge={bulkNudge}
              onMute={bulkMute}
              onRevoice={() => void bulkRevoice()}
              onClear={() => dispatch({ type: 'select', ids: [] })}
            />
          )}
          <div className="timeline-scroll" ref={scrollRef} data-testid="timeline-scroll" onScroll={() => syncScroll('lanes')} onWheel={onWheel} onClick={() => { setCtx(null); }}>
            <div className="timeline-content" style={{ width: contentWidth, minHeight: '100%' }} onPointerDown={startBand}>
              <Ruler duration={dur} zoom={zoom} onSeek={(sec) => seekTo(sec)} />
              {!hasClips && (
                <div className="empty-tl" data-testid="timeline-empty">
                  {tu('s.f07331a8b4')}{' '}<Link to={`/project/${id}`}>{tu('s.b112fb22fe')}</Link> {tu('s.1dd0727e26')}</div>
              )}
              {tracks.map((t) => (
                <Lane
                  key={t.id}
                  track={t}
                  duration={dur}
                  zoom={zoom}
                  collapsed={collapsed.has(t.id)}
                  selectedIds={ui.selectedIds}
                  engine={engine}
                  titleOf={(c) => clipTitle(c, detail)}
                  onClipPointerDown={(e, clip, track, mode) => startDrag(e, clip, track, mode)}
                  onClipClick={clickClip}
                  onClipDoubleClick={(clip) => { if (clip.audio_path || !clip.meta?.cue_id) void engine.previewClip(clip.id); }}
                  onClipContextMenu={(e, clip) => { e.preventDefault(); e.stopPropagation(); dispatch({ type: 'select', ids: [clip.id] }); setCtx({ x: e.clientX, y: e.clientY, clipId: clip.id }); }}
                />
              ))}
              {band && (
                <div className="rubber-band" data-testid="rubber-band"
                  style={{ left: Math.min(band.x0, band.x1), top: Math.min(band.y0, band.y1), width: Math.abs(band.x1 - band.x0), height: Math.abs(band.y1 - band.y0) }} />
              )}
              <Playhead left={snap.position * zoom} />
              {drag?.snapAt != null && <SnapGuide left={drag.snapAt * zoom} />}
            </div>
          </div>
        </section>

        {ui.inspectorOpen && selected && (
          <Inspector
            title={clipTitle(selected.clip, detail)}
            clip={selected.clip}
            track={selected.track}
            eq={eq}
            onClose={() => dispatch({ type: 'toggleInspector', open: false })}
            onStart={(sec) => {
              const before = { start_time: selected.clip.start_time, track_id: selected.track.id };
              void commitClip(selected.clip.id, before, { ...before, start_time: sec }, tu('s.b6f99425e9'));
            }}
            onVolume={(linear) => {
              if (!sliderUndo.current) sliderUndo.current = { clipId: selected.clip.id, before: { volume: selected.clip.volume } };
              liveClipPatch(selected.clip.id, { volume: linear }, true);
            }}
            onPan={(pan) => {
              if (!sliderUndo.current) sliderUndo.current = { clipId: selected.clip.id, before: { pan: selected.clip.pan } };
              liveClipPatch(selected.clip.id, { pan }, true);
            }}
            onEq={(band, value) => {
              dispatch({ type: 'setEq', clipId: selected.clip.id, eq: { [band]: value } });
              const next = { ...eq, [band]: value };
              engine.setClipFx(selected.clip.id, { ...next, volume: selected.clip.volume, pan: selected.clip.pan, fade_in_ms: selected.clip.fade_in_ms, fade_out_ms: selected.clip.fade_out_ms });
            }}
            onFade={(which, value) => liveClipPatch(selected.clip.id, { [which]: value }, true)}
            onCueFile={selected.clip.meta?.cue_id ? (file) => {
              void replaceCueFile(id!, selected.clip.id, file).then((c) => {
                setDetail((d) => (d ? applyClip(d, c.id, c) : d));
                setNotice(tu('t.5e2f0a2fbe', { p0: file.name, p1: c.meta?.cue_id ?? tu('s.0d3282094a') }));
              }).catch((e) => setNotice(e instanceof Error ? e.message : String(e)));
            } : undefined}
            onReset={() => {
              const before = { volume: selected.clip.volume, pan: selected.clip.pan, fade_in_ms: selected.clip.fade_in_ms, fade_out_ms: selected.clip.fade_out_ms, track_id: selected.track.id };
              const after = { volume: dbToLinear(0), pan: 0, fade_in_ms: 10, fade_out_ms: 10, track_id: selected.track.id };
              dispatch({ type: 'setEq', clipId: selected.clip.id, eq: { eq_low: 0, eq_mid: 0, eq_high: 0 } });
              void commitClip(selected.clip.id, before, after, tu('s.2ea3848601'));
              engine.setClipFx(selected.clip.id, { ...after, eq_low: 0, eq_mid: 0, eq_high: 0 });
            }}
          />
        )}
      </div>

      {sfxOpen && detail && (
        <SfxImportDialog
          projectId={id!}
          scenes={detail.scenes}
          defaultSceneId={sceneFilter}
          onClose={() => setSfxOpen(false)}
          onDone={() => { void reload(); }}
        />
      )}
      {notice && <div className="toast" role="status" data-testid="timeline-notice" onClick={() => setNotice(null)}>{notice}</div>}

      {ui.mixSettingsOpen && (
        <MixSettingsPopover
          mix={detail.mix}
          follow={ui.settings.follow_playhead}
          onFollow={(v) => dispatch({ type: 'setFollow', follow_playhead: v })}
          onMix={onMix}
          onClose={() => dispatch({ type: 'toggleMixSettings', open: false })}
        />
      )}

      <MasterBar
        playing={playing}
        position={snap.position}
        duration={dur}
        master={detail.mix.master_volume}
        peakL={meters.l}
        peakR={meters.r}
        holdL={meters.hl}
        holdR={meters.hr}
        onPlay={togglePlay}
        onMaster={(linear) => {
          setDetail((d) => d ? { ...d, mix: { ...d.mix, master_volume: linear } } : d);
          engine.setMaster(linear);
          void api.updateMix(id, { master_volume: linear });
        }}
        onMixSettings={() => dispatch({ type: 'toggleMixSettings', open: true })}
      />

      <ExportDialog projectId={id} open={exportOpen} onClose={() => setExportOpen(false)} />
      <input ref={fileRef} type="file" accept=".wav,.mp3,.flac,audio/wav,audio/mpeg,audio/flac" hidden data-testid="clip-upload-input" onChange={(e) => void onFile(e)} />

      {ctx && (() => {
        const f = findClip(tracks, ctx.clipId);
        if (!f) return null;
        return (
          <div className="ctx-menu" data-testid="clip-context-menu" style={{ left: ctx.x, top: ctx.y }} onMouseDown={(e) => e.stopPropagation()}>
            <button type="button" data-testid="ctx-preview" onClick={() => { void engine.previewClip(f.clip.id); setCtx(null); }}>{tu('s.6aa61e4f0a')}</button>
            <button type="button" data-testid="ctx-regen" disabled={!f.clip.line_id} title={f.clip.line_id ? tu('s.1e5d974969') : tu('s.b8d235bc63')} onClick={() => { if (f.clip.line_id) void regenerate(f.clip); }}>{busy && busy.startsWith(tu('s.150dfa6b88')) ? tu('s.8351d39ce4') : tu('s.1e5d974969')}</button>
            <Link to={`/project/${id}?line=${f.clip.line_id || ''}`} data-testid="ctx-editor" onClick={() => setCtx(null)} style={{ display: 'block', padding: '8px 10px' }}>{tu('s.b4b3f5b583')}</Link>
            <button type="button" data-testid="ctx-delete" data-action="delete-clip" onClick={() => { setConfirm({ ids: [f.clip.id], label: tu('s.9308f37d4e') }); setCtx(null); }}>{tu('s.548e6f90f0')}</button>
          </div>
        );
      })()}

      {confirm && (
        <div className="confirm-modal" data-testid="confirm-delete" onClick={() => setConfirm(null)}>
          <div className="box" onClick={(e) => e.stopPropagation()}>
            <p>{confirm.label}</p>
            <div className="actions">
              <button type="button" className="btn" onClick={() => setConfirm(null)}>{tu('s.0ec753be8d')}</button>
              <button type="button" className="btn primary" data-testid="confirm-delete-ok" data-action="delete-clip-confirm" onClick={() => { void doDelete(confirm.ids); setConfirm(null); }}>{tu('s.86ea33aef5')}</button>
            </div>
          </div>
        </div>
      )}
      {busy && <div className="busy-toast" data-testid="busy-toast">{busy}</div>}
      {paidGen.dialog}
    </div>
  );
}

