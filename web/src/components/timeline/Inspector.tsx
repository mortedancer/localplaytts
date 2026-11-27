import { IXmark } from '@/components/Icons';
import { formatClock, linearToDb } from '@/lib/format';
import type { Track, TrackClip } from '@/types/models';
import type { ClipEq } from '@/store/mixer';
import EqControl from './EqControl';
import FadeControl from './FadeControl';

export default function Inspector({
  title, clip, track, eq, onClose, onStart, onVolume, onPan, onEq, onFade, onReset,
}: {
  title: string;
  clip: TrackClip;
  track: Track;
  eq: ClipEq;
  onClose: () => void;
  onStart: (sec: number) => void;
  onVolume: (linear: number) => void;
  onPan: (pan: number) => void;
  onEq: (band: 'eq_low' | 'eq_mid' | 'eq_high', value: number) => void;
  onFade: (which: 'fade_in_ms' | 'fade_out_ms', value: number) => void;
  onReset: () => void;
}) {
  const db = linearToDb(clip.volume ?? 1);
  return (
    <aside className="inspector" data-testid="inspector">
      <div className="page-head">
        <b>Выбранный клип</b>
        <button type="button" className="icon-btn" data-testid="inspector-close" onClick={onClose} title="Скрыть инспектор"><IXmark /></button>
      </div>
      <h3 title={title}>{title}</h3>
      <div className="muted">{track.name}</div>
      <div className="muted" style={{ marginTop: 12 }}>Основные параметры</div>
      <label className="field">Начало
        <input data-testid="clip-start" type="number" step={0.001} min={0} value={Number(clip.start_time.toFixed(3))} onChange={(e) => onStart(Math.max(0, +e.target.value))} />
      </label>
      <div className="kv"><span className="muted">Длительность</span><b data-testid="clip-duration">{formatClock(clip.duration, 3)}</b></div>
      <div className="slider">
        <span className="muted">Громкость</span>
        <input data-testid="clip-volume" className="tl-range" type="range" min={-24} max={6} step={0.5} value={Math.max(-24, Math.min(6, db))} onChange={(e) => onVolume(Math.pow(10, +e.target.value / 20))} />
        <b className="val">{db.toFixed(1)} дБ</b>
      </div>
      <div className="slider">
        <span className="muted">Панорамирование</span>
        <input data-testid="clip-pan" className="tl-range" type="range" min={-1} max={1} step={0.01} value={clip.pan ?? 0} onChange={(e) => onPan(+e.target.value)} />
        <b className="val">{(clip.pan ?? 0) < 0 ? 'L' : (clip.pan ?? 0) > 0 ? 'R' : 'C'} {Math.abs((clip.pan ?? 0) * 10).toFixed(1)}</b>
      </div>
      <EqControl low={eq.eq_low} mid={eq.eq_mid} high={eq.eq_high} onChange={onEq} />
      <FadeControl fadeIn={clip.fade_in_ms} fadeOut={clip.fade_out_ms} onChange={onFade} />
      <button type="button" className="btn" data-testid="reset-clip" style={{ width: '100%', marginTop: 12 }} onClick={onReset}>Сбросить параметры клипа</button>
    </aside>
  );
}
