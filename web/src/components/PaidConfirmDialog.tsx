/** pc7: one confirm before any paid Runpod Fish action — job count and price from the ledger price first. */
import type { ReactNode } from 'react';
import { IWarn, IXmark } from './Icons';
import { fmtUsd, jobsWord } from '@/api/voiceEditor';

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
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Закрыть"><IXmark /></button>
        </header>
        <div className="confirm-warn" role="alert"><IWarn size={16} /><span>Платно: Runpod Fish (Drama 3)</span></div>
        <table className="paid-table">
          <tbody>
            {lines.map((l) => (
              <tr key={l.label}><td>{l.label}</td><td className="num">{l.jobs} {countWord(l.jobs)}</td><td className="num">≈ {fmtUsd(l.usd)}</td></tr>
            ))}
            <tr className="total"><td>Итого</td><td className="num" data-testid={`${testId}-jobs`}>{jobs} {countWord(jobs)}</td><td className="num" data-testid={`${testId}-usd`}>≈ {fmtUsd(usd)}</td></tr>
          </tbody>
        </table>
        <div className="muted" style={{ fontSize: 12 }}>
          Цена — по ставке из журнала расходов{coldStart ? ', с холодным стартом воркера' : ''}.{limitUsd != null ? ` Лимит на задание: $${limitUsd}.` : ''} Повторы одинаковых фраз берутся из кэша бесплатно.
        </div>
        {note && <div style={{ marginTop: 8 }}>{note}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onClose} data-testid={`${testId}-cancel`}>Отмена</button>
          <button type="button" className="btn primary" disabled={busy} onClick={onConfirm} data-testid={`${testId}-ok`}>{confirmLabel || 'Подтвердить и запустить'}</button>
        </div>
      </div>
    </div>
  );
}
