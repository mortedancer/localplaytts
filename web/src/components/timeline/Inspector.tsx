import { IXmark } from '@/components/Icons';
import { formatClock, linearToDb } from '@/lib/format';
import type { Track, TrackClip } from '@/types/models';
import type { ClipEq } from '@/store/mixer';
import EqControl from './EqControl';

/** line text as the reader sees it: markup tags such as <emphasis> are not shown */
const plain = (t?: string | null) => (t ?? '').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim();
import FadeControl from './FadeControl';

function CueBlock({ clip, onCueFile }: { clip: TrackClip; onCueFile?: (file: File) => void }) {
  const m = clip.meta!;
  const a = m.anchor;
  const where = !a ? '—'
    : a.edge === 'scene' || a.type === 'scene_start' ? 'от начала сцены'
    : `${a.edge === 'end' ? 'после реплики' : 'от начала реплики'} ${a.character ?? ''} «${plain(a.text)}»`;
  const off = a?.offset_s ?? 0;
  const placeholder = !clip.audio_path;
  return (
    <div className="cue-block" data-testid="cue-block">
      <div className="kv"><span className="muted">Метка</span><b data-testid="cue-id">{m.cue_id}</b></div>
      <div className="small">{m.label}</div>
      <div className="small" data-testid="cue-anchor">Привязка: {where} {off >= 0 ? '+' : '−'}{Math.abs(off).toFixed(2)} с{a?.unresolved ? ' (реплика не найдена)' : ''}</div>
      {m.until && <div className="small">До: {m.until.character ?? ''} «{plain(m.until.text)}» +{(m.until.offset_s ?? 0).toFixed(1)} с</div>}
      {m.loop && <div className="small">Петля: да</div>}
      {(m.duck_under?.length ?? 0) > 0 && <div className="small" data-testid="cue-duck">Приглушение {m.duck_db} дБ под: {m.duck_under!.map((d) => `${d.character ?? ''} «${plain(d.text)}»`).join(', ')}</div>}
      <div className="small" data-testid="cue-license">Лицензия: {m.license || '—'}{m.author ? ` · ${m.author}` : ''}</div>
      {m.credits && <div className="small muted" data-testid="cue-credits">{m.credits}</div>}
      {m.source_url && <a className="small" href={m.source_url} target="_blank" rel="noreferrer">Источник</a>}
      {placeholder && <div className="warn small" data-testid="cue-placeholder-note">Заглушка{m.missing_file ? ' (файл из разметки не найден)' : ''}{m.record_note ? ` — ${String(m.record_note)}` : ''}</div>}
      {onCueFile && (
        <label className="btn sm" style={{ marginTop: 6 }} data-testid="cue-replace-file">
          {placeholder ? 'Подставить файл…' : 'Заменить файл…'}
          <input type="file" accept=".wav,.mp3,.flac,.aiff,.aif,.ogg,audio/*" hidden data-testid="cue-file-input"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) onCueFile(f); e.target.value = ''; }} />
        </label>
      )}
    </div>
  );
}

export default function Inspector({
  title, clip, track, eq, onClose, onStart, onVolume, onPan, onEq, onFade, onReset, onCueFile,
}: {
  onCueFile?: (file: File) => void;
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
      {clip.meta?.cue_id && <CueBlock clip={clip} onCueFile={onCueFile} />}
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
