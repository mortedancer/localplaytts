/**
 * pc-run-fixes-7 (maintainer, timeline UX): actions on the selected blocks — gain dB, per-line export
 * tempo (pitch kept), fades, nudge in time, mute, re-voice (price confirm first). Every action is
 * one undo step (except re-voice: the previous take stays in «Дубли»).
 */
import { useState } from 'react';
import TempoSelect from '@/components/TempoSelect';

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
      <b data-testid="bulk-count">Выбрано: {count}</b>
      <span className="bulk-group">Громкость
        <input className="field sm" type="number" step={0.5} value={db} onChange={(e) => setDb(Number(e.target.value) || 0)} data-testid="bulk-gain-db" style={{ width: 64 }} /> дБ
        <button type="button" className="btn sm" onClick={() => onGain(db)} data-testid="bulk-gain-apply">Применить</button>
      </span>
      <span className="bulk-group">
        <TempoSelect value={tempo ?? null} inheritLabel="как у сцены" label="Темп реплик" onChange={onTempo} testId="bulk-tempo" disabled={lineCount === 0} />
      </span>
      <span className="bulk-group">Фейды
        <input className="field sm" type="number" min={0} step={10} placeholder="in, мс" value={fin} onChange={(e) => setFin(e.target.value)} data-testid="bulk-fade-in" style={{ width: 70 }} />
        <input className="field sm" type="number" min={0} step={10} placeholder="out, мс" value={fout} onChange={(e) => setFout(e.target.value)} data-testid="bulk-fade-out" style={{ width: 70 }} />
        <button type="button" className="btn sm" disabled={fin === '' && fout === ''} onClick={() => onFades(fin === '' ? null : Math.max(0, Number(fin)), fout === '' ? null : Math.max(0, Number(fout)))} data-testid="bulk-fade-apply">Применить</button>
      </span>
      <span className="bulk-group">Сдвиг
        <button type="button" className="btn sm" onClick={() => onNudge(-step)} data-testid="bulk-nudge-left" title="Раньше">◀</button>
        <select className="field sm" value={String(step)} onChange={(e) => setStep(Number(e.target.value))} data-testid="bulk-nudge-step">
          {[0.01, 0.05, 0.1, 0.25, 0.5, 1].map((s) => <option key={s} value={s}>{s} с</option>)}
        </select>
        <button type="button" className="btn sm" onClick={() => onNudge(step)} data-testid="bulk-nudge-right" title="Позже">▶</button>
      </span>
      <button type="button" className="btn sm" onClick={() => onMute(!allMuted)} data-testid="bulk-mute" aria-pressed={allMuted}>{allMuted ? 'Включить звук' : 'Заглушить'}</button>
      <button type="button" className="btn sm" disabled={lineCount === 0 || busy} onClick={onRevoice} data-testid="bulk-revoice" title="Цена — до запуска">Переозвучить ({lineCount})</button>
      <button type="button" className="btn ghost sm" onClick={onClear} data-testid="bulk-clear">Снять выбор</button>
    </div>
  );
}
