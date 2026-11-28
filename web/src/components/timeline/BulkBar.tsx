/**
 * pc-run-fixes-7 (maintainer, timeline UX): actions on the selected blocks — gain dB, per-line export
 * tempo (pitch kept), fades, nudge in time, mute, re-voice (price confirm first). Every action is
 * one undo step (except re-voice: the previous take stays in «Takes»).
 */
import { useState } from 'react';
import TempoSelect from '@/components/TempoSelect';
import { t as tu } from '@/i18n';

export default function BulkBar({ count, lineCount, allMuted, tempo, onGain, onTempo, onFades, onNudge, onMute, onRevoice, onClear, busy }: {
  count: number; lineCount: number; allMuted: boolean; tempo: number | null | undefined;
  onGain: (db: number) => void; onTempo: (t: number | null) => void; onFades: (inMs: number | null, outMs: number | null) => void;
  onNudge: (sec: number) => void; onMute: (muted: boolean) => void; onRevoice: () => void; onClear: () => void; busy?: boolean;
}) {
  const [db, setDb] = useState(-3);
  const [fin, setFin] = useState('');
  const [fout, setFout] = useState('');
  const [step, setStep] = useState(0.1);
  return (
    <div className="bulk-bar" data-testid="bulk-bar" onPointerDown={(e) => e.stopPropagation()}>
      <b data-testid="bulk-count">{tu('s.e3c7726b13')} {count}</b>
      <span className="bulk-group">{tu('s.621777004a')}<input className="field sm" type="number" step={0.5} value={db} onChange={(e) => setDb(Number(e.target.value) || 0)} data-testid="bulk-gain-db" style={{ width: 64 }} /> {tu('s.ee7194d258')}<button type="button" className="btn sm" onClick={() => onGain(db)} data-testid="bulk-gain-apply">{tu('s.768af67762')}</button>
      </span>
      <span className="bulk-group">
        <TempoSelect value={tempo ?? null} inheritLabel={tu('s.110214ea03')} label={tu('s.69d48f083c')} onChange={onTempo} testId="bulk-tempo" disabled={lineCount === 0} />
      </span>
      <span className="bulk-group">{tu('s.e30bf3ec6b')}<input className="field sm" type="number" min={0} step={10} placeholder={tu('s.a273794cd2')} value={fin} onChange={(e) => setFin(e.target.value)} data-testid="bulk-fade-in" style={{ width: 70 }} />
        <input className="field sm" type="number" min={0} step={10} placeholder={tu('s.199dac82f8')} value={fout} onChange={(e) => setFout(e.target.value)} data-testid="bulk-fade-out" style={{ width: 70 }} />
        <button type="button" className="btn sm" disabled={fin === '' && fout === ''} onClick={() => onFades(fin === '' ? null : Math.max(0, Number(fin)), fout === '' ? null : Math.max(0, Number(fout)))} data-testid="bulk-fade-apply">{tu('s.768af67762')}</button>
      </span>
      <span className="bulk-group">{tu('s.ee3e28da38')}<button type="button" className="btn sm" onClick={() => onNudge(-step)} data-testid="bulk-nudge-left" title={tu('s.6dc4e7b675')}>◀</button>
        <select className="field sm" value={String(step)} onChange={(e) => setStep(Number(e.target.value))} data-testid="bulk-nudge-step">
          {[0.01, 0.05, 0.1, 0.25, 0.5, 1].map((s) => <option key={s} value={s}>{s} {tu('s.b40bbca36d')}</option>)}
        </select>
        <button type="button" className="btn sm" onClick={() => onNudge(step)} data-testid="bulk-nudge-right" title={tu('s.fd042c9a3a')}>▶</button>
      </span>
      <button type="button" className="btn sm" onClick={() => onMute(!allMuted)} data-testid="bulk-mute" aria-pressed={allMuted}>{allMuted ? tu('s.a07b8e6b73') : tu('s.db42c2a214')}</button>
      <button type="button" className="btn sm" disabled={lineCount === 0 || busy} onClick={onRevoice} data-testid="bulk-revoice" title={tu('s.674b3d3051')}>{tu('s.2c4e091739')}{lineCount})</button>
      <button type="button" className="btn ghost sm" onClick={onClear} data-testid="bulk-clear">{tu('s.be6772e952')}</button>
    </div>
  );
}
