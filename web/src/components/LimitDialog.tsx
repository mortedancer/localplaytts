/** pc-run-fixes-8 #6: the job limit stopped sending — say it plainly (a modal, not a toast). */
import { IWarn, IXmark } from './Icons';
import { fmtUsd } from '@/api/voiceEditor';
import type { LimitInfo } from '@/api/production';

export function limitText(i: LimitInfo): string {
  const lim = i.limit_usd != null ? `$${i.limit_usd}` : 'на задание';
  return `Лимит задания ${lim} исчерпан: озвучено ${i.done} из ${i.total}, потрачено ≈ ${fmtUsd(i.usd)}. `
    + `Осталось ${i.remaining} ${i.remaining === 1 ? 'реплика' : (i.remaining >= 2 && i.remaining <= 4 ? 'реплики' : 'реплик')} ≈ ${fmtUsd(i.remaining_usd)}.`;
}

export default function LimitDialog({ info, onClose, onSendRest, onSettings }: {
  info: LimitInfo; onClose: () => void; onSendRest: () => void; onSettings: () => void;
}) {
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal paid-confirm" role="dialog" aria-modal="true" aria-labelledby="limit-title" onClick={(e) => e.stopPropagation()} data-testid="limit-dialog">
        <header className="modal-head">
          <h2 id="limit-title" style={{ fontSize: 18 }}>Остановлено по лимиту</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Закрыть"><IXmark /></button>
        </header>
        <div className="confirm-warn" role="alert"><IWarn size={16} /><span data-testid="limit-text">{limitText(info)}</span></div>
        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
          Оставшиеся реплики не отправлялись и денег не стоили — у них статус «не отправлено (лимит)», это не ошибка синтеза.
          {info.bad ? ` С браком или ошибкой: ${info.bad}.` : ''}
        </div>
        <div className="modal-actions" style={{ flexWrap: 'wrap' }}>
          <button type="button" className="btn ghost" onClick={onSettings} data-testid="limit-settings">Открыть настройки лимита</button>
          <button type="button" className="btn primary" disabled={!info.remaining} onClick={onSendRest} data-testid="limit-send-rest">Дослать остаток (≈ {fmtUsd(info.remaining_usd)})</button>
        </div>
      </div>
    </div>
  );
}
