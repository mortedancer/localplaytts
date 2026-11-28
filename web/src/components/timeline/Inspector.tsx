import { IXmark } from '@/components/Icons';
import { formatClock, linearToDb } from '@/lib/format';
import type { Track, TrackClip } from '@/types/models';
import type { ClipEq } from '@/store/mixer';
import EqControl from './EqControl';
import { t as tu } from '@/i18n';

/** line text as the reader sees it: markup tags such as <emphasis> are not shown */
const plain = (t?: string | null) => (t ?? '').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim();
import FadeControl from './FadeControl';

function CueBlock({ clip, onCueFile }: { clip: TrackClip; onCueFile?: (file: File) => void }) {
  const m = clip.meta!;
  const a = m.anchor;
  const where = !a ? '—'
    : a.edge === 'scene' || a.type === 'scene_start' ? tu('s.685b24aa16')
    : tu('t.2fd7a5628a', { p0: a.edge === 'end' ? tu('s.89f0dec05e') : tu('s.f4c66f22df'), p1: a.character ?? '', p2: plain(a.text) });
  const off = a?.offset_s ?? 0;
  const placeholder = !clip.audio_path;
  return (
    <div className="cue-block" data-testid="cue-block">
      <div className="kv"><span className="muted">{tu('s.8358572fd6')}</span><b data-testid="cue-id">{m.cue_id}</b></div>
      <div className="small">{m.label}</div>
      <div className="small" data-testid="cue-anchor">{tu('s.fd50782b9e')} {where} {off >= 0 ? '+' : '−'}{Math.abs(off).toFixed(2)} {tu('s.b40bbca36d')} {a?.unresolved ? tu('s.60bdd1e771') : ''}</div>
      {m.until && <div className="small">{tu('s.a36bd71dd6')} {m.until.character ?? ''} «{plain(m.until.text)}» +{(m.until.offset_s ?? 0).toFixed(1)} {tu('s.b40bbca36d')}</div>}
      {m.loop && <div className="small">{tu('s.7ad74ccaeb')}</div>}
      {(m.duck_under?.length ?? 0) > 0 && <div className="small" data-testid="cue-duck">{tu('s.3ed12c1e53')} {m.duck_db} {tu('s.2799a4b681')} {m.duck_under!.map((d) => `${d.character ?? ''} «${plain(d.text)}»`).join(', ')}</div>}
      <div className="small" data-testid="cue-license">{tu('s.07e8ea8572')} {m.license || '—'}{m.author ? ` · ${m.author}` : ''}</div>
      {m.credits && <div className="small muted" data-testid="cue-credits">{m.credits}</div>}
      {m.source_url && <a className="small" href={m.source_url} target="_blank" rel="noreferrer">{tu('s.8290a3dbc0')}</a>}
      {placeholder && <div className="warn small" data-testid="cue-placeholder-note">{tu('s.0ca21e3b9e')} {m.missing_file ? tu('s.ebe0596756') : ''}{m.record_note ? ` — ${String(m.record_note)}` : ''}</div>}
      {onCueFile && (
        <label className="btn sm" style={{ marginTop: 6 }} data-testid="cue-replace-file">
          {placeholder ? tu('s.bfecd8004b') : tu('s.5e02de39c1')}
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
        <b>{tu('s.3913d849f6')}</b>
        <button type="button" className="icon-btn" data-testid="inspector-close" onClick={onClose} title={tu('s.1f242d0376')}><IXmark /></button>
      </div>
      <h3 title={title}>{title}</h3>
      <div className="muted">{track.name}</div>
      {clip.meta?.cue_id && <CueBlock clip={clip} onCueFile={onCueFile} />}
      <div className="muted" style={{ marginTop: 12 }}>{tu('s.02f4969c02')}</div>
      <label className="field">{tu('s.cb26bdc6c6')}<input data-testid="clip-start" type="number" step={0.001} min={0} value={Number(clip.start_time.toFixed(3))} onChange={(e) => onStart(Math.max(0, +e.target.value))} />
      </label>
      <div className="kv"><span className="muted">{tu('s.d4168ace06')}</span><b data-testid="clip-duration">{formatClock(clip.duration, 3)}</b></div>
      <div className="slider">
        <span className="muted">{tu('s.621777004a')}</span>
        <input data-testid="clip-volume" className="tl-range" type="range" min={-24} max={6} step={0.5} value={Math.max(-24, Math.min(6, db))} onChange={(e) => onVolume(Math.pow(10, +e.target.value / 20))} />
        <b className="val">{db.toFixed(1)} {tu('s.ee7194d258')}</b>
      </div>
      <div className="slider">
        <span className="muted">{tu('s.bbe65f845c')}</span>
        <input data-testid="clip-pan" className="tl-range" type="range" min={-1} max={1} step={0.01} value={clip.pan ?? 0} onChange={(e) => onPan(+e.target.value)} />
        <b className="val">{(clip.pan ?? 0) < 0 ? 'L' : (clip.pan ?? 0) > 0 ? 'R' : 'C'} {Math.abs((clip.pan ?? 0) * 10).toFixed(1)}</b>
      </div>
      <EqControl low={eq.eq_low} mid={eq.eq_mid} high={eq.eq_high} onChange={onEq} />
      <FadeControl fadeIn={clip.fade_in_ms} fadeOut={clip.fade_out_ms} onChange={onFade} />
      <button type="button" className="btn" data-testid="reset-clip" style={{ width: '100%', marginTop: 12 }} onClick={onReset}>{tu('s.768dafd711')}</button>
    </aside>
  );
}
