import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import type { ChangeEvent, PointerEvent as ReactPointerEvent, WheelEvent as ReactWheelEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { rememberProject } from '@/lib/last-project';
import { api } from '@/api/client';
import {
  addTrack, deleteClip, deleteTrack, generateLineForce, relayoutTracks, uploadTrackClip, addClip, waitJob,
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
import MasterBar from '@/components/timeline/MasterBar';
import MixSettingsPopover from '@/components/timeline/MixSettingsPopover';

const TRACK_COLORS: Record<string, string> = {
  music: '#c4a5e8', sfx: '#e8a54a', atmosphere: '#4ecdc4', voice: '#8b7cf7',
};
const MIN_DUR = 0.05;
const DEBOUNCE_MS = 300;

function clipTitle(clip: TrackClip, detail: ProjectDetail): string {
  if (!clip.line_id) return clip.name || 'Клип';
  const line = detail.lines.find((l) => l.id === clip.line_id);
  const char = line?.character_id ? detail.characters.find((c) => c.id === line.character_id) : null;
  const raw = (line?.original_text || line?.marked_text || '').replace(/\[[^\]]*\]|<[^>]+>/g, ' ');
  const words = raw.trim().split(/\s+/).filter(Boolean).slice(0, 6).join(' ');
  const name = char?.name || clip.name || 'Реплика';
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

  const tracks = useMemo(() => {
    if (!detail) return [];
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
  }, [detail, drag]);

  const dur = useMemo(() => Math.max(durationOf(tracks), 1), [tracks]);
  const zoom = ui.settings.zoom_px_per_sec || DEFAULT_ZOOM;
  const playing = snap.status === 'playing';
  const selectedId = ui.selectedIds[0] ?? null;
  const selected = selectedId ? findClip(tracks, selectedId) : null;

  const reload = useCallback(async () => {
    if (!id) return;
    const next = await api.getProject(id);
    setDetail(next);
    const settings = readMixerSettings(next.mix);
    dispatch({ type: 'hydrate', settings });
    skipMixWrite.current = true;
  }, [id]);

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
    const key = JSON.stringify({
      pid: detail.project.id,
      xf: ui.settings.crossfade_ms,
      t: detail.tracks.map((tr) => [tr.id, (tr.clips || []).map((c) => [c.id, c.start_time, c.duration, c.audio_path, c.track_id])]),
    });
    if (key === lastLoadKey.current) return;
    lastLoadKey.current = key;
    void engine.load({
      projectId: detail.project.id,
      tracks: detail.tracks,
      mix: { master_volume: detail.mix.master_volume, ducking: detail.mix.ducking, ducking_db: detail.mix.ducking_db },
      crossfade_ms: ui.settings.crossfade_ms,
    });
  }, [detail, engine, ui.settings.crossfade_ms]);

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
    if (!ui.selectedIds.includes(clip.id)) dispatch({ type: 'select', ids: [clip.id], additive: e.shiftKey });
  };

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
        tasks.push(commitClip(cid, { start_time: before.start, duration: before.duration, track_id: before.track_id, fade_in_ms: before.fade_in_ms, fade_out_ms: before.fade_out_ms }, patch, d.mode === 'move' ? 'Перемещение клипа' : d.mode.startsWith('trim') ? 'Обрезка клипа' : 'Фейд клипа'));
      }
      void Promise.all(tasks);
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
        if (ui.selectedIds.length) setConfirm({ ids: ui.selectedIds.slice(), label: 'Удалить клип с таймлайна?' });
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
    pushCmd('Раскладка по порядку реплик', async () => {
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
    pushCmd('Удаление клипа', async () => {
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
    setBusy('Перегенерация реплики…');
    setCtx(null);
    try {
      const job = await generateLineForce(id, clip.line_id);
      await waitJob(job.id);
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
    } finally {
      setBusy(null);
    }
  }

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
    const labels = { music: 'Музыка', sfx: 'SFX', atmosphere: 'Атмосфера' };
    const track = await addTrack(id, { type, name: labels[type], color: TRACK_COLORS[type] });
    setDetail((d) => d ? { ...d, tracks: [...d.tracks, { ...track, clips: track.clips || [] }] } : d);
    try {
      const clip = await uploadTrackClip(id, track.id, file);
      setDetail((d) => d ? { ...d, tracks: d.tracks.map((t) => t.id === track.id ? { ...t, clips: [...(t.clips || []), clip] } : t) } : d);
      dispatch({ type: 'select', ids: [clip.id] });
    } catch (err) {
      setBusy(err instanceof Error ? err.message : 'Не удалось загрузить файл');
      setTimeout(() => setBusy(null), 4000);
    }
  }

  if (!detail) return <div className="page">Загрузка…</div>;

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
            <b>Дорожки</b>
            <span style={{ position: 'relative' }} onMouseDown={(e) => e.stopPropagation()}>
              <button type="button" className="icon-btn" data-testid="add-track" title="Добавить дорожку" onClick={() => setAddMenu((v) => !v)}><IPlus /></button>
              {addMenu && (
                <div className="ctx-menu" style={{ position: 'absolute', right: 0, top: 28, zIndex: 20 }} data-testid="add-track-menu">
                  <button type="button" onClick={() => void onAddTrack('music')}>Музыка</button>
                  <button type="button" onClick={() => void onAddTrack('sfx')}>SFX</button>
                  <button type="button" onClick={() => void onAddTrack('atmosphere')}>Атмосфера</button>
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
                      pushCmd('Дорожка', async () => { setDetail((d) => d ? applyTrack(d, t.id, before) : d); await api.updateTrack(id, { id: t.id, ...before }); engine.setTrack(t.id, before); },
                        async () => { setDetail((d) => d ? applyTrack(d, t.id, patch) : d); await api.updateTrack(id, { id: t.id, ...patch }); engine.setTrack(t.id, patch); });
                    }
                  }}
                  onRename={(name) => {
                    const before = t.name;
                    setDetail((d) => d ? applyTrack(d, t.id, { name }) : d);
                    void api.updateTrack(id, { id: t.id, name });
                    pushCmd('Переименование дорожки', async () => { setDetail((d) => d ? applyTrack(d, t.id, { name: before }) : d); await api.updateTrack(id, { id: t.id, name: before }); },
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
            {collapsed.size === tracks.length && tracks.length > 0 ? 'Развернуть все' : 'Свернуть все'}
          </button>
        </aside>

        <section className="timeline-center">
          <div className="timeline-tools">
            <div className="left"><span>Таймлайн</span></div>
            <label className="chip-btn">Сетка:
              <select data-testid="grid-select" className="chip-btn" value={String(ui.settings.grid_sec)} onChange={(e) => dispatch({ type: 'setGrid', grid_sec: +e.target.value })}>
                {[0.1, 0.5, 1, 5, 10, 30].map((s) => <option key={s} value={s}>{s < 1 ? `${s} с` : `${s} сек`}</option>)}
              </select>
            </label>
          </div>
          <div className="timeline-scroll" ref={scrollRef} data-testid="timeline-scroll" onScroll={() => syncScroll('lanes')} onWheel={onWheel} onClick={() => { setCtx(null); }}>
            <div className="timeline-content" style={{ width: contentWidth, minHeight: '100%' }}>
              <Ruler duration={dur} zoom={zoom} onSeek={(sec) => seekTo(sec)} />
              {!hasClips && (
                <div className="empty-tl" data-testid="timeline-empty">
                  Нет сгенерированных реплик — откройте <Link to={`/project/${id}`}>редактор</Link> и запустите генерацию.
                </div>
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
                  onClipClick={(e, clip) => { e.stopPropagation(); dispatch({ type: 'select', ids: [clip.id], additive: e.shiftKey }); }}
                  onClipDoubleClick={(clip) => { void engine.previewClip(clip.id); }}
                  onClipContextMenu={(e, clip) => { e.preventDefault(); e.stopPropagation(); dispatch({ type: 'select', ids: [clip.id] }); setCtx({ x: e.clientX, y: e.clientY, clipId: clip.id }); }}
                />
              ))}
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
              void commitClip(selected.clip.id, before, { ...before, start_time: sec }, 'Начало клипа');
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
            onReset={() => {
              const before = { volume: selected.clip.volume, pan: selected.clip.pan, fade_in_ms: selected.clip.fade_in_ms, fade_out_ms: selected.clip.fade_out_ms, track_id: selected.track.id };
              const after = { volume: dbToLinear(0), pan: 0, fade_in_ms: 10, fade_out_ms: 10, track_id: selected.track.id };
              dispatch({ type: 'setEq', clipId: selected.clip.id, eq: { eq_low: 0, eq_mid: 0, eq_high: 0 } });
              void commitClip(selected.clip.id, before, after, 'Сброс параметров клипа');
              engine.setClipFx(selected.clip.id, { ...after, eq_low: 0, eq_mid: 0, eq_high: 0 });
            }}
          />
        )}
      </div>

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
            <button type="button" data-testid="ctx-preview" onClick={() => { void engine.previewClip(f.clip.id); setCtx(null); }}>Прослушать</button>
            <button type="button" data-testid="ctx-regen" disabled={!f.clip.line_id} title={f.clip.line_id ? 'Перегенерировать реплику' : 'У этого клипа нет реплики'} onClick={() => { if (f.clip.line_id) void regenerate(f.clip); }}>{busy && busy.startsWith('Переген') ? 'Перегенерация…' : 'Перегенерировать реплику'}</button>
            <Link to={`/project/${id}?line=${f.clip.line_id || ''}`} data-testid="ctx-editor" onClick={() => setCtx(null)} style={{ display: 'block', padding: '8px 10px' }}>Открыть в редакторе</Link>
            <button type="button" data-testid="ctx-delete" data-action="delete-clip" onClick={() => { setConfirm({ ids: [f.clip.id], label: 'Удалить клип с таймлайна?' }); setCtx(null); }}>Удалить с таймлайна</button>
          </div>
        );
      })()}

      {confirm && (
        <div className="confirm-modal" data-testid="confirm-delete" onClick={() => setConfirm(null)}>
          <div className="box" onClick={(e) => e.stopPropagation()}>
            <p>{confirm.label}</p>
            <div className="actions">
              <button type="button" className="btn" onClick={() => setConfirm(null)}>Отмена</button>
              <button type="button" className="btn primary" data-testid="confirm-delete-ok" data-action="delete-clip-confirm" onClick={() => { void doDelete(confirm.ids); setConfirm(null); }}>Удалить</button>
            </div>
          </div>
        </div>
      )}
      {busy && <div className="busy-toast" data-testid="busy-toast">{busy}</div>}
    </div>
  );
}

