/** pc7: one confirm before any paid Runpod Fish action — job count and price from the ledger price first. */
import type { ReactNode } from 'react';
import { IWarn, IXmark } from './Icons';
import { fmtUsd, jobsWord } from '@/api/voiceEditor';
import { t as tu } from '@/i18n';

export interface PaidLine { label: string; jobs: number; usd: number }

export default function PaidConfirmDialog({ open, title, lines, coldStart, limitUsd, note, busy, onConfirm, onClose, confirmLabel, testId = 'paid-confirm', countWord = jobsWord }: {
  open: boolean; title: string; lines: PaidLine[]; coldStart?: boolean; limitUsd?: number | null; note?: ReactNode;
  busy?: boolean; onConfirm: () => void; onClose: () => void; confirmLabel?: string; testId?: string;
  countWord?: (n: number) => string;
}) {
  if (!open) return null;
  const jobs = lines.reduce((a, l) => a + l.jobs, 0);
  const usd = lines.reduce((a, l) => a + l.usd, 0);
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose} data-testid={`${testId}-backdrop`}>
      <div className="modal paid-confirm" role="dialog" aria-modal="true" aria-labelledby={`${testId}-title`} onClick={(e) => e.stopPropagation()} data-testid={testId}>
        <header className="modal-head">
          <h2 id={`${testId}-title`} style={{ fontSize: 18 }}>{title}</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label={tu('s.4ae50d3073')}><IXmark /></button>
        </header>
        <div className="confirm-warn" role="alert"><IWarn size={16} /><span>{tu('s.63f17d1523')}</span></div>
        <table className="paid-table">
          <tbody>
            {lines.map((l) => (
              <tr key={l.label}><td>{l.label}</td><td className="num">{l.jobs} {countWord(l.jobs)}</td><td className="num">≈ {fmtUsd(l.usd)}</td></tr>
            ))}
            <tr className="total"><td>{tu('s.d27a4757ff')}</td><td className="num" data-testid={`${testId}-jobs`}>{jobs} {countWord(jobs)}</td><td className="num" data-testid={`${testId}-usd`}>≈ {fmtUsd(usd)}</td></tr>
          </tbody>
        </table>
        <div className="muted" style={{ fontSize: 12 }}>
          {tu('s.087f1799ba')} {coldStart ? tu('s.1466ffaba0') : ''}.{limitUsd != null ? tu('t.ca21b27dae', { p0: limitUsd }) : ''} {tu('s.6b59fdad8a')}</div>
        {note && <div style={{ marginTop: 8 }}>{note}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onClose} data-testid={`${testId}-cancel`}>{tu('s.0ec753be8d')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={onConfirm} data-testid={`${testId}-ok`}>{confirmLabel || tu('s.4d4363d4e2')}</button>
        </div>
      </div>
    </div>
  );
}
