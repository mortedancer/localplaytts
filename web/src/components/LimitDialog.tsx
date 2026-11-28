/** pc-run-fixes-8 #6: the job limit stopped sending — say it plainly (a modal, not a toast). */
import { IWarn, IXmark } from './Icons';
import { fmtUsd } from '@/api/voiceEditor';
import type { LimitInfo } from '@/api/production';
import { t as tu } from '@/i18n';

export function limitText(i: LimitInfo): string {
  const lim = i.limit_usd != null ? `$${i.limit_usd}` : tu('s.76890c4d0e');
  return tu('t.0fa311ada2', { p0: lim, p1: i.done, p2: i.total, p3: fmtUsd(i.usd) })
    + tu('t.7ab7e4cd40', { p0: i.remaining, p1: i.remaining === 1 ? tu('s.800b0c7892') : (i.remaining >= 2 && i.remaining <= 4 ? tu('s.5fca8c8090') : tu('s.5f40a8cc80')), p2: fmtUsd(i.remaining_usd) });
}

export default function LimitDialog({ info, onClose, onSendRest, onSettings }: {
  info: LimitInfo; onClose: () => void; onSendRest: () => void; onSettings: () => void;
}) {
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal paid-confirm" role="dialog" aria-modal="true" aria-labelledby="limit-title" onClick={(e) => e.stopPropagation()} data-testid="limit-dialog">
        <header className="modal-head">
          <h2 id="limit-title" style={{ fontSize: 18 }}>{tu('s.63f3e0d6b5')}</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label={tu('s.4ae50d3073')}><IXmark /></button>
        </header>
        <div className="confirm-warn" role="alert"><IWarn size={16} /><span data-testid="limit-text">{limitText(info)}</span></div>
        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
          {tu('s.0ae02ba4f1')} {info.bad ? tu('t.1c8e18683a', { p0: info.bad }) : ''}
        </div>
        <div className="modal-actions" style={{ flexWrap: 'wrap' }}>
          <button type="button" className="btn ghost" onClick={onSettings} data-testid="limit-settings">{tu('s.aa51a2b25d')}</button>
          <button type="button" className="btn primary" disabled={!info.remaining} onClick={onSendRest} data-testid="limit-send-rest">{tu('s.3dbeb89bbb')} {fmtUsd(info.remaining_usd)})</button>
        </div>
      </div>
    </div>
  );
}
