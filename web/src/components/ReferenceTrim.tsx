/**
 * do_utra #4: a recording longer than 15 s (a 31 s mp3) is no dead end any more — the
 * server proposes the best window (most speech, least noise); here it can be moved on the
 * waveform. «Take this segment» re-uploads the same file with trim_start/trim_end (the whole
 * recording is kept next to the reference, so the cut can be redone).
 */
import { useMemo, useState } from 'react';
import type { TooLongInfo } from '@/api/production';
import { t as tu } from '@/i18n';

const MIN = 3;
const MAX = 15;

export function clampWindow(start: number, end: number, total: number): { start: number; end: number } {
  let a = Math.max(0, Math.min(start, total - MIN));
  let b = Math.max(a + MIN, Math.min(end, total));
  if (b - a > MAX) b = a + MAX;
  a = Math.round(a * 10) / 10;
  b = Math.round(b * 10) / 10;
  return { start: a, end: b };
}

/** Moving one edge keeps the window 3–15 s by dragging the other edge along. */
export function moveStart(w: { start: number; end: number }, start: number, total: number) {
  const end = Math.min(Math.max(w.end, start + MIN), start + MAX);
  return clampWindow(start, end, total);
}

export function moveEnd(w: { start: number; end: number }, end: number, total: number) {
  const start = Math.max(Math.min(w.start, end - MIN), end - MAX, 0);
  return clampWindow(start, end, total);
}

export default function ReferenceTrim({
  info, fileName, busy, onPick, onCancel, testPrefix = 'ref-trim',
}: {
  info: TooLongInfo;
  fileName: string;
  busy?: boolean;
  onPick: (start: number, end: number) => void;
  onCancel: () => void;
  testPrefix?: string;
}) {
  const total = info.duration_sec;
  const [win, setWin] = useState(() => clampWindow(info.suggested.start, info.suggested.end, total));
  const bars = useMemo(() => info.peaks.slice(0, 400), [info.peaks]);
  const len = win.end - win.start;
  const x = (t: number) => (t / total) * 100;
  return (
    <div className="panel ref-trim" data-testid={testPrefix}>
      <b>{tu('s.2298139985')}</b>
      <div className="muted" style={{ fontSize: 12, margin: '4px 0 8px' }}>
        «{fileName}» — {total.toFixed(1)} {tu('s.7b5126030e')}</div>
      <svg viewBox="0 0 100 30" preserveAspectRatio="none" className="ref-trim-wave" data-testid={`${testPrefix}-wave`}>
        <rect x={x(win.start)} y={0} width={x(win.end) - x(win.start)} height={30} className="sel" />
        {bars.map((p, i) => {
          const h = Math.max(0.6, Math.min(1, p) * 28);
          const bx = (i / bars.length) * 100;
          const inside = bx >= x(win.start) && bx <= x(win.end);
          return <rect key={i} x={bx} y={15 - h / 2} width={Math.max(0.15, 100 / bars.length - 0.1)} height={h} className={inside ? 'on' : 'off'} />;
        })}
      </svg>
      <div className="ref-trim-row">
        <label>{tu('s.cb26bdc6c6')}{' '}<input type="range" min={0} max={Math.max(0, total - MIN)} step={0.1} value={win.start}
          onChange={(e) => setWin((w) => moveStart(w, +e.target.value, total))}
          data-testid={`${testPrefix}-start`} /></label>
        <b>{win.start.toFixed(1)} {tu('s.b40bbca36d')}</b>
      </div>
      <div className="ref-trim-row">
        <label>{tu('s.4e895fd70d')}{' '}<input type="range" min={MIN} max={total} step={0.1} value={win.end}
          onChange={(e) => setWin((w) => moveEnd(w, +e.target.value, total))}
          data-testid={`${testPrefix}-end`} /></label>
        <b>{win.end.toFixed(1)} {tu('s.b40bbca36d')}</b>
      </div>
      <div className="muted" style={{ fontSize: 12 }} data-testid={`${testPrefix}-len`}>{tu('s.1e6f44f25e')} {win.start.toFixed(1)}–{win.end.toFixed(1)} {tu('s.606c813c10')} {len.toFixed(1)} {tu('s.b40bbca36d')}</div>
      <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
        <button className="btn primary sm" type="button" disabled={busy || len < MIN || len > MAX} onClick={() => onPick(win.start, win.end)} data-testid={`${testPrefix}-apply`}>
          {busy ? tu('s.dc417ebce7') : tu('s.ea884cb2f4')}
        </button>
        <button className="btn ghost sm" type="button" disabled={busy} onClick={() => setWin(clampWindow(info.suggested.start, info.suggested.end, total))} data-testid={`${testPrefix}-best`}>{tu('s.21575e2fbf')}</button>
        <button className="btn ghost sm" type="button" disabled={busy} onClick={onCancel} data-testid={`${testPrefix}-cancel`}>{tu('s.0ec753be8d')}</button>
      </div>
    </div>
  );
}
