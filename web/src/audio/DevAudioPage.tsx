import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import { lineAudioUrl } from '@/api/audio';
import ExportDialog from '@/components/ExportDialog';
import Waveform from '@/components/Waveform';
import { formatClock } from '@/lib/format';
import { readMixerSettings } from '@/store/mixer';
import type { ProjectDetail, Track, TrackClip } from '@/types/models';
import { useAudioEngine } from './useEngine';
import { useClipPlayer } from './useClipPlayer';
import type { AudioEngine } from './types';
import { t as tu } from '@/i18n';

declare global {
  interface Window {
    __dramaEngine?: AudioEngine;
  }
}

function toEngineProject(d: ProjectDetail) {
  const mixer = readMixerSettings(d.mix);
  return {
    projectId: d.project.id,
    tracks: d.tracks,
    mix: {
      master_volume: d.mix.master_volume,
      ducking: Boolean(d.mix.ducking),
      ducking_db: d.mix.ducking_db ?? -9,
    },
    crossfade_ms: mixer.crossfade_ms,
  };
}

function meterLabel(db: number): string {
  if (!Number.isFinite(db)) return '–∞';
  return tu('t.5bf6a89539', { p0: db.toFixed(1) });
}

function LineMiniPlayer({ src, label }: { src: string | null; label: string }) {
  const player = useClipPlayer(src);
  const progress = player.duration > 0 ? player.position / player.duration : 0;
  const disabled = !src;
  return (
    <div className="audio-mini-player" data-testid="line-player">
      <button
        className="btn sm primary"
        disabled={disabled}
        title={disabled ? tu('s.564d1ee51d') : player.playing ? tu('s.03498e395a') : tu('s.4b3e89fdfb')}
        onClick={() => player.toggle()}
      >
        {player.playing ? tu('s.03498e395a') : tu('s.b09bf87fd9')}
      </button>
      <div className="audio-mini-body">
        <div className="audio-mini-label">{label}</div>
        <Waveform seed={3} height={28} progress={progress} className="audio-mini-wave" />
        <input
          type="range"
          min={0}
          max={Math.max(0.01, player.duration)}
          step={0.01}
          value={player.position}
          disabled={disabled}
          title={disabled ? tu('s.564d1ee51d') : tu('s.82abb8c25e')}
          onChange={(e) => player.seek(Number(e.target.value))}
        />
        <div className="muted audio-mini-time">
          {formatClock(player.position, 3)} / {formatClock(player.duration, 3)}
        </div>
      </div>
    </div>
  );
}

export default function DevAudioPage() {
  const { id } = useParams<{ id: string }>();
  const { engine, snap } = useAudioEngine();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [selectedClip, setSelectedClip] = useState<string | null>(null);
  const [master, setMaster] = useState(1);
  const [meters, setMeters] = useState({ l: -Infinity, r: -Infinity });
  const [peaksTick, setPeaksTick] = useState(0);

  useEffect(() => {
    window.__dramaEngine = engine;
    return () => {
      if (window.__dramaEngine === engine) delete window.__dramaEngine;
    };
  }, [engine]);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    api.getProject(id).then((d) => {
      if (cancelled) return;
      setDetail(d);
      setMaster(d.mix.master_volume ?? 1);
      const first = d.tracks.flatMap((t) => t.clips)[0];
      if (first) setSelectedClip(first.id);
    }).catch((e) => setError(e instanceof Error ? e.message : String(e)));
    return () => { cancelled = true; };
  }, [id]);

  useEffect(() => {
    if (!detail) return;
    const mixer = readMixerSettings(detail.mix);
    void engine.load(toEngineProject(detail)).then(() => {
      for (const [cid, eq] of Object.entries(mixer.clip_fx)) engine.setClipFx(cid, eq);
      setPeaksTick((n) => n + 1);
    });
  }, [detail, engine]);

  useEffect(() => {
    if (snap.status !== 'playing') {
      setMeters(engine.getMeters());
      return;
    }
    const id = window.setInterval(() => setMeters(engine.getMeters()), 80);
    return () => window.clearInterval(id);
  }, [engine, snap.status]);

  const allClips = useMemo(() => {
    if (!detail) return [] as Array<{ track: Track; clip: TrackClip }>;
    return detail.tracks.flatMap((track) => (track.clips ?? []).map((clip) => ({ track, clip })));
  }, [detail]);

  const selected = allClips.find((x) => x.clip.id === selectedClip) ?? allClips[0];
  const firstLine = detail?.lines.find((l) => l.audio_path) ?? detail?.lines[0];
  const lineSrc = detail && firstLine ? lineAudioUrl(detail.project.id, firstLine.id, firstLine.updated_at ?? firstLine.audio_path ?? undefined) : null;

  function patchClip(clipId: string, patch: Partial<TrackClip>) {
    setDetail((d) => {
      if (!d) return d;
      return {
        ...d,
        tracks: d.tracks.map((t) => ({
          ...t,
          clips: t.clips.map((c) => (c.id === clipId ? { ...c, ...patch } : c)),
        })),
      };
    });
  }

  function patchTrack(trackId: string, patch: Partial<Track>) {
    engine.setTrack(trackId, patch);
    setDetail((d) => {
      if (!d) return d;
      return { ...d, tracks: d.tracks.map((t) => (t.id === trackId ? { ...t, ...patch } : t)) };
    });
  }

  if (!id) return <div className="audio-dev">{tu('s.ea8b1cd044')}</div>;
  if (error) return <div className="audio-dev err">{tu('s.22551d8aa6')} {error}</div>;
  if (!detail) return <div className="audio-dev muted">{tu('s.227294ff66')}</div>;

  const playDisabled = snap.status === 'loading' || (snap.duration <= 0 && snap.missing.length > 0 && allClips.length > 0 && snap.missing.length === allClips.length);

  return (
    <div className="audio-dev" data-screen="dev-audio">
      <header className="audio-dev-head">
        <Link to={`/project/${id}/timeline`} className="btn sm">{tu('s.d5ede69d72')}</Link>
        <h1>{tu('s.2762583384')} {detail.project.name}</h1>
        <button className="btn sm" onClick={() => setExportOpen(true)}>{tu('s.dd5016c829')}</button>
      </header>

      <section className="audio-transport" data-testid="audio-transport">
        <button
          className="btn primary"
          data-testid="audio-play"
          disabled={playDisabled}
          title={playDisabled ? tu('s.18d1871fb8') : tu('s.e4702e6639')}
          onClick={() => void engine.play()}
        >
          {tu('s.edf6515d2e')}</button>
        <button
          className="btn"
          data-testid="audio-pause"
          disabled={snap.status !== 'playing'}
          title={snap.status !== 'playing' ? tu('s.291d16aa70') : tu('s.03498e395a')}
          onClick={() => engine.pause()}
        >
          {tu('s.03498e395a')}</button>
        <button
          className="btn"
          data-testid="audio-stop"
          disabled={snap.position === 0 && snap.status !== 'playing'}
          title={snap.position === 0 && snap.status !== 'playing' ? tu('s.6338f817d7') : tu('s.4e3ee434ab')}
          onClick={() => engine.stop()}
        >
          {tu('s.6d714e833d')}</button>
        <div className="audio-clock" data-testid="mix-playhead">{formatClock(snap.position, 3)}</div>
        <div className="muted">/ {formatClock(snap.duration, 3)}</div>
        <input
          className="audio-seek"
          type="range"
          min={0}
          max={Math.max(0.01, snap.duration)}
          step={0.001}
          value={Math.min(snap.position, snap.duration || 0)}
          title={tu('s.55d0f47419')}
          onChange={(e) => engine.seek(Number(e.target.value))}
        />
        <label className="audio-check">
          <input
            type="checkbox"
            checked={Boolean(snap.loop)}
            onChange={(e) => engine.setLoop(e.target.checked ? { start: 0, end: snap.duration || 0 } : null)}
          />
          {tu('s.c5392697cb')}</label>
      </section>

      <section className="audio-meters" data-testid="audio-meters">
        <div>L {meterLabel(meters.l)}</div>
        <div>R {meterLabel(meters.r)}</div>
        <label className="audio-slider">
          {tu('s.dd16b9fb45')}<input
            type="range"
            min={0}
            max={2}
            step={0.01}
            value={master}
            title={tu('s.08e9e7981d')}
            onChange={(e) => {
              const v = Number(e.target.value);
              setMaster(v);
              engine.setMaster(v);
            }}
          />
          <span>{master.toFixed(2)}</span>
        </label>
        {snap.missing.length > 0 && (
          <div className="warn">{tu('s.8bc12217f9')} {snap.missing.length}</div>
        )}
        <div className="muted">{tu('s.b90462b6e5')} {snap.status}{snap.error ? ` · ${snap.error}` : ''}</div>
      </section>

      <div className="audio-dev-grid">
        <section className="audio-tracks">
          <h2>{tu('s.bccafb149d')}</h2>
          {detail.tracks.map((tr) => (
            <div className="audio-track-row" key={tr.id}>
              <div className="audio-track-name">{tr.name || tr.type}</div>
              <label>{tu('s.621777004a')}<input
                  type="range" min={0} max={2} step={0.01} value={tr.volume}
                  title={tu('t.4fa5ba8600', { p0: tr.name || tr.type })}
                  onChange={(e) => patchTrack(tr.id, { volume: Number(e.target.value) })}
                />
              </label>
              <label>{tu('s.931a2484b6')}<input
                  type="range" min={-1} max={1} step={0.01} value={tr.pan}
                  title={tu('t.4d8acc7f87', { p0: tr.name || tr.type })}
                  onChange={(e) => patchTrack(tr.id, { pan: Number(e.target.value) })}
                />
              </label>
              <button
                className={`btn sm ${tr.muted ? 'primary' : ''}`}
                title={tr.muted ? tu('s.6e1c788fef') : tu('s.dce62c6762')}
                onClick={() => patchTrack(tr.id, { muted: !tr.muted })}
              >
                {tr.muted ? tu('s.812af98b94') : tu('s.3bcc51963d')}
              </button>
              <button
                className={`btn sm ${tr.solo ? 'primary' : ''}`}
                title={tr.solo ? tu('s.5c0ce84864') : tu('s.e07b40e1f5')}
                onClick={() => patchTrack(tr.id, { solo: !tr.solo })}
              >
                {tu('s.83ef5a4169')}</button>
            </div>
          ))}
        </section>

        <section className="audio-clips">
          <h2>{tu('s.3ab640515f')}</h2>
          {allClips.map(({ track, clip }) => {
            const peaks = engine.getPeaks(clip.id, 128);
            void peaksTick;
            return (
              <button
                type="button"
                key={clip.id}
                className={`audio-clip-card ${selected?.clip.id === clip.id ? 'is-on' : ''}`}
                onClick={() => setSelectedClip(clip.id)}
                title={tu('s.338f2eb5d8')}
              >
                <div className="audio-clip-meta">
                  <strong>{clip.name || clip.id.slice(0, 8)}</strong>
                  <span className="muted">{track.name || track.type} · {clip.start_time.toFixed(2)} {tu('s.b40bbca36d')}</span>
                </div>
                <Waveform seed={hashSeed(clip.id)} peaks={peaks ?? undefined} height={36} progress={progressOnClip(snap.position, clip)} />
                <span
                  className="btn sm"
                  role="button"
                  onClick={(e) => { e.stopPropagation(); void engine.previewClip(clip.id); }}
                  title={tu('s.a5eb3d0ffb')}
                >
                  {tu('s.4f6db5aa1d')}</span>
              </button>
            );
          })}
        </section>

        <section className="audio-fx">
          <h2>{tu('s.257688898e')}</h2>
          {!selected ? (
            <p className="muted">{tu('s.cbf9232574')}</p>
          ) : (
            <ClipFxPanel
              clip={selected.clip}
              onLive={(patch) => {
                engine.setClipFx(selected.clip.id, patch);
                patchClip(selected.clip.id, patch);
              }}
            />
          )}

          <h2 style={{ marginTop: 24 }}>{tu('s.56715c97d0')}</h2>
          <LineMiniPlayer
            src={lineSrc}
            label={firstLine ? (firstLine.original_text || firstLine.marked_text || firstLine.id) : tu('s.62e1e51470')}
          />
        </section>
      </div>

      <ExportDialog
        projectId={id}
        projectName={detail.project.name}
        open={exportOpen}
        onClose={() => setExportOpen(false)}
      />
    </div>
  );
}

function hashSeed(id: string): number {
  let n = 1;
  for (let i = 0; i < id.length; i++) n = (n * 33 + id.charCodeAt(i)) >>> 0;
  return n || 1;
}

function progressOnClip(position: number, clip: TrackClip): number {
  if (clip.duration <= 0) return -1;
  const t = (position - clip.start_time) / clip.duration;
  if (t < 0) return -1;
  return Math.min(1, t);
}

function ClipFxPanel({
  clip,
  onLive,
}: {
  clip: TrackClip;
  onLive: (patch: Partial<TrackClip> & { eq_low?: number; eq_mid?: number; eq_high?: number; volume?: number; pan?: number; fade_in_ms?: number; fade_out_ms?: number }) => void;
}) {
  return (
    <div className="audio-fx-grid">
      <label>{tu('s.621777004a')}<input type="range" min={0} max={2} step={0.01} value={clip.volume}
          title={tu('s.4a5830ea17')} onChange={(e) => onLive({ volume: Number(e.target.value) })} />
        <span>{clip.volume.toFixed(2)}</span>
      </label>
      <label>{tu('s.931a2484b6')}<input type="range" min={-1} max={1} step={0.01} value={clip.pan}
          title={tu('s.430cb646cf')} onChange={(e) => onLive({ pan: Number(e.target.value) })} />
        <span>{clip.pan.toFixed(2)}</span>
      </label>
      <label>{tu('s.43a5b66fe4')}<input type="range" min={0} max={1000} step={10} value={clip.fade_in_ms}
          title={tu('s.f52b7942d6')} onChange={(e) => onLive({ fade_in_ms: Number(e.target.value) })} />
        <span>{clip.fade_in_ms}</span>
      </label>
      <label>{tu('s.d063c8433f')}<input type="range" min={0} max={1000} step={10} value={clip.fade_out_ms}
          title={tu('s.6d47aebe1c')} onChange={(e) => onLive({ fade_out_ms: Number(e.target.value) })} />
        <span>{clip.fade_out_ms}</span>
      </label>
      <label>{tu('s.a4b6336910')}<input type="range" min={-12} max={12} step={0.5} value={clip.eq_low}
          title={tu('s.ecc76c72bc')} onChange={(e) => onLive({ eq_low: Number(e.target.value) })} />
        <span>{clip.eq_low}</span>
      </label>
      <label>{tu('s.8f16476a2b')}<input type="range" min={-12} max={12} step={0.5} value={clip.eq_mid}
          title={tu('s.daddc4c92c')} onChange={(e) => onLive({ eq_mid: Number(e.target.value) })} />
        <span>{clip.eq_mid}</span>
      </label>
      <label>{tu('s.26fcdba140')}<input type="range" min={-12} max={12} step={0.5} value={clip.eq_high}
          title={tu('s.02cb3cb5bd')} onChange={(e) => onLive({ eq_high: Number(e.target.value) })} />
        <span>{clip.eq_high}</span>
      </label>
    </div>
  );
}
