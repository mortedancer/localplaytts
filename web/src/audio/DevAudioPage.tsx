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
  return `${db.toFixed(1)} дБ`;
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
        title={disabled ? 'Нет аудиофайла у этой реплики' : player.playing ? 'Пауза' : 'Слушать реплику'}
        onClick={() => player.toggle()}
      >
        {player.playing ? 'Пауза' : 'Слушать'}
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
          title={disabled ? 'Нет аудиофайла у этой реплики' : 'Позиция реплики'}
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

  if (!id) return <div className="audio-dev">Нет проекта.</div>;
  if (error) return <div className="audio-dev err">Не удалось загрузить проект: {error}</div>;
  if (!detail) return <div className="audio-dev muted">Загружаю проект…</div>;

  const playDisabled = snap.status === 'loading' || (snap.duration <= 0 && snap.missing.length > 0 && allClips.length > 0 && snap.missing.length === allClips.length);

  return (
    <div className="audio-dev" data-screen="dev-audio">
      <header className="audio-dev-head">
        <Link to={`/project/${id}/timeline`} className="btn sm">К таймлайну</Link>
        <h1>Прослушивание: {detail.project.name}</h1>
        <button className="btn sm" onClick={() => setExportOpen(true)}>Экспорт</button>
      </header>

      <section className="audio-transport" data-testid="audio-transport">
        <button
          className="btn primary"
          data-testid="audio-play"
          disabled={playDisabled}
          title={playDisabled ? 'Нет доступного аудио для воспроизведения' : 'Воспроизвести микс'}
          onClick={() => void engine.play()}
        >
          Воспроизвести
        </button>
        <button
          className="btn"
          data-testid="audio-pause"
          disabled={snap.status !== 'playing'}
          title={snap.status !== 'playing' ? 'Сейчас ничего не играет' : 'Пауза'}
          onClick={() => engine.pause()}
        >
          Пауза
        </button>
        <button
          className="btn"
          data-testid="audio-stop"
          disabled={snap.position === 0 && snap.status !== 'playing'}
          title={snap.position === 0 && snap.status !== 'playing' ? 'Уже в начале' : 'Стоп и в начало'}
          onClick={() => engine.stop()}
        >
          Стоп
        </button>
        <div className="audio-clock" data-testid="mix-playhead">{formatClock(snap.position, 3)}</div>
        <div className="muted">/ {formatClock(snap.duration, 3)}</div>
        <input
          className="audio-seek"
          type="range"
          min={0}
          max={Math.max(0.01, snap.duration)}
          step={0.001}
          value={Math.min(snap.position, snap.duration || 0)}
          title="Позиция микса"
          onChange={(e) => engine.seek(Number(e.target.value))}
        />
        <label className="audio-check">
          <input
            type="checkbox"
            checked={Boolean(snap.loop)}
            onChange={(e) => engine.setLoop(e.target.checked ? { start: 0, end: snap.duration || 0 } : null)}
          />
          Цикл
        </label>
      </section>

      <section className="audio-meters" data-testid="audio-meters">
        <div>L {meterLabel(meters.l)}</div>
        <div>R {meterLabel(meters.r)}</div>
        <label className="audio-slider">
          Мастер
          <input
            type="range"
            min={0}
            max={2}
            step={0.01}
            value={master}
            title="Громкость мастера"
            onChange={(e) => {
              const v = Number(e.target.value);
              setMaster(v);
              engine.setMaster(v);
            }}
          />
          <span>{master.toFixed(2)}</span>
        </label>
        {snap.missing.length > 0 && (
          <div className="warn">Нет аудио у клипов: {snap.missing.length}</div>
        )}
        <div className="muted">Статус: {snap.status}{snap.error ? ` · ${snap.error}` : ''}</div>
      </section>

      <div className="audio-dev-grid">
        <section className="audio-tracks">
          <h2>Дорожки</h2>
          {detail.tracks.map((tr) => (
            <div className="audio-track-row" key={tr.id}>
              <div className="audio-track-name">{tr.name || tr.type}</div>
              <label>Громкость
                <input
                  type="range" min={0} max={2} step={0.01} value={tr.volume}
                  title={`Громкость дорожки «${tr.name || tr.type}»`}
                  onChange={(e) => patchTrack(tr.id, { volume: Number(e.target.value) })}
                />
              </label>
              <label>Панорама
                <input
                  type="range" min={-1} max={1} step={0.01} value={tr.pan}
                  title={`Панорама дорожки «${tr.name || tr.type}»`}
                  onChange={(e) => patchTrack(tr.id, { pan: Number(e.target.value) })}
                />
              </label>
              <button
                className={`btn sm ${tr.muted ? 'primary' : ''}`}
                title={tr.muted ? 'Включить дорожку' : 'Выключить звук дорожки'}
                onClick={() => patchTrack(tr.id, { muted: !tr.muted })}
              >
                {tr.muted ? 'Без звука' : 'Звук'}
              </button>
              <button
                className={`btn sm ${tr.solo ? 'primary' : ''}`}
                title={tr.solo ? 'Снять соло' : 'Соло этой дорожки'}
                onClick={() => patchTrack(tr.id, { solo: !tr.solo })}
              >
                Соло
              </button>
            </div>
          ))}
        </section>

        <section className="audio-clips">
          <h2>Клипы</h2>
          {allClips.map(({ track, clip }) => {
            const peaks = engine.getPeaks(clip.id, 128);
            void peaksTick;
            return (
              <button
                type="button"
                key={clip.id}
                className={`audio-clip-card ${selected?.clip.id === clip.id ? 'is-on' : ''}`}
                onClick={() => setSelectedClip(clip.id)}
                title="Выбрать клип для правки эффектов"
              >
                <div className="audio-clip-meta">
                  <strong>{clip.name || clip.id.slice(0, 8)}</strong>
                  <span className="muted">{track.name || track.type} · {clip.start_time.toFixed(2)} с</span>
                </div>
                <Waveform seed={hashSeed(clip.id)} peaks={peaks ?? undefined} height={36} progress={progressOnClip(snap.position, clip)} />
                <span
                  className="btn sm"
                  role="button"
                  onClick={(e) => { e.stopPropagation(); void engine.previewClip(clip.id); }}
                  title="Прослушать только этот клип"
                >
                  Проба
                </span>
              </button>
            );
          })}
        </section>

        <section className="audio-fx">
          <h2>Эффекты клипа</h2>
          {!selected ? (
            <p className="muted">Нет клипов.</p>
          ) : (
            <ClipFxPanel
              clip={selected.clip}
              onLive={(patch) => {
                engine.setClipFx(selected.clip.id, patch);
                patchClip(selected.clip.id, patch);
              }}
            />
          )}

          <h2 style={{ marginTop: 24 }}>Реплика</h2>
          <LineMiniPlayer
            src={lineSrc}
            label={firstLine ? (firstLine.original_text || firstLine.marked_text || firstLine.id) : 'Нет реплик'}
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
      <label>Громкость
        <input type="range" min={0} max={2} step={0.01} value={clip.volume}
          title="Громкость клипа" onChange={(e) => onLive({ volume: Number(e.target.value) })} />
        <span>{clip.volume.toFixed(2)}</span>
      </label>
      <label>Панорама
        <input type="range" min={-1} max={1} step={0.01} value={clip.pan}
          title="Панорама клипа" onChange={(e) => onLive({ pan: Number(e.target.value) })} />
        <span>{clip.pan.toFixed(2)}</span>
      </label>
      <label>Фейд входа, мс
        <input type="range" min={0} max={1000} step={10} value={clip.fade_in_ms}
          title="Фейд входа клипа" onChange={(e) => onLive({ fade_in_ms: Number(e.target.value) })} />
        <span>{clip.fade_in_ms}</span>
      </label>
      <label>Фейд выхода, мс
        <input type="range" min={0} max={1000} step={10} value={clip.fade_out_ms}
          title="Фейд выхода клипа" onChange={(e) => onLive({ fade_out_ms: Number(e.target.value) })} />
        <span>{clip.fade_out_ms}</span>
      </label>
      <label>EQ низ, дБ
        <input type="range" min={-12} max={12} step={0.5} value={clip.eq_low}
          title="Низкие частоты" onChange={(e) => onLive({ eq_low: Number(e.target.value) })} />
        <span>{clip.eq_low}</span>
      </label>
      <label>EQ середина, дБ
        <input type="range" min={-12} max={12} step={0.5} value={clip.eq_mid}
          title="Средние частоты" onChange={(e) => onLive({ eq_mid: Number(e.target.value) })} />
        <span>{clip.eq_mid}</span>
      </label>
      <label>EQ верх, дБ
        <input type="range" min={-12} max={12} step={0.5} value={clip.eq_high}
          title="Высокие частоты" onChange={(e) => onLive({ eq_high: Number(e.target.value) })} />
        <span>{clip.eq_high}</span>
      </label>
    </div>
  );
}
