/**
 * pc-run-fixes-9: the card of one xAI ticket (instead of a spinner). The ticket lives on the
 * server; the card can be closed / the page reloaded — it comes back while the ticket is open.
 * Also the «possibly charged» row (fixes-10 J1) and the free actions: «Разобрать заново»,
 * «Проверить ответ», and «Повторить (≈$X, нужно подтверждение)» = a NEW ticket after a fresh
 * price confirmation (never automatic).
 */
import { useEffect, useState } from 'react';
import type { XaiRequestLog } from '@/api/xai-flow';
import { checkTicket, confirmRequest, isActive, reparseTicket, retryTicket, settleTicket, ticketErrorText } from '@/api/xai-flow';
import { formatUsd } from '@/lib/format';
import { formatWait } from '@/components/XaiConfirmDialog';

export interface XaiTicketCardProps {
  ticket: XaiRequestLog;
  /** a newer copy of a ticket or a new ticket (retry) → the parent follows it */
  onTicket: (t: XaiRequestLog) => void;
  onOpenDiff: (t: XaiRequestLog) => void;
  onClose?: () => void;
}

export function fmtElapsed(sec: number | null | undefined): string {
  if (sec == null) return '—';
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m ? `${m} мин ${String(r).padStart(2, '0')} с` : `${r} с`;
}

export default function XaiTicketCard({ ticket, onTicket, onOpenDiff, onClose }: XaiTicketCardProps) {
  const active = isActive(ticket);
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [retryOffer, setRetryOffer] = useState<XaiRequestLog | null>(null);
  const [consoleUrl, setConsoleUrl] = useState<string | null>(null);
  // pc-run-fixes-10 (review): at 390 px the card covered the bottom of the screen
  // while the ticket was open — it can be folded into a one-line pill at any time
  const [folded, setFolded] = useState(false);
  useEffect(() => { setTick(0); }, [ticket.elapsed_s, ticket.status]);
  useEffect(() => {
    if (!active) return undefined;
    const t = window.setInterval(() => setTick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, [active]);

  const elapsed = ticket.elapsed_s != null ? ticket.elapsed_s + (active ? tick : 0) : null;
  const cost = ticket.actual_cost ?? ticket.estimated_cost ?? 0;
  const chunked = (ticket.chunk_total ?? 0) > 1 && ticket.transport === 'chunks';
  const failed = ['transport_error_unknown', 'expired', 'error', 'parse_error'].includes(ticket.status) || (ticket.status === 'partial' && chunked);
  const maybe = ticket.possibly_spent_usd ?? 0;

  async function run(fn: () => Promise<void>) {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e) { setErr(e instanceof Error ? e.message : 'Не получилось'); } finally { setBusy(false); }
  }

  if (folded) {
    return (
      <button type="button" className={`xai-ticket-card folded${failed ? ' bad' : ''}`} data-testid="xai-ticket-folded"
        data-status={ticket.status} onClick={() => setFolded(false)} title="Развернуть карточку xAI">
        {active && <span className="spin-dot" aria-hidden />}
        <span>xAI: {failed ? 'ошибка' : (ticket.status_text || ticket.status)} · {fmtElapsed(elapsed)}</span>
      </button>
    );
  }

  return (
    <div className={`xai-ticket-card${failed ? ' bad' : ''}`} data-testid="xai-ticket-card" data-status={ticket.status} role="status" aria-live="polite">
      <div className="xai-ticket-head">
        <strong>Авторазметка xAI</strong>
        <span className="muted mono" data-testid="xai-ticket-id" title={ticket.id}>#{ticket.id.slice(0, 8)}</span>
        {(ticket.attempt ?? 1) > 1 && <span className="muted">попытка {ticket.attempt}</span>}
        <button className="icon-btn sm" type="button" aria-label="Свернуть" title="Свернуть" data-testid="xai-ticket-fold" onClick={() => setFolded(true)}>–</button>
        {onClose && !active && <button className="icon-btn sm" type="button" aria-label="Скрыть" data-testid="xai-ticket-close" onClick={onClose}>×</button>}
      </div>
      <div className="xai-ticket-status" data-testid="xai-ticket-status">
        {active && <span className="spin-dot" aria-hidden />}
        {failed ? ticketErrorText(ticket) : (ticket.status_text || ticket.status)}
      </div>
      <dl className="xai-ticket-facts">
        {chunked && (<><dt>Части</dt><dd data-testid="xai-ticket-chunks">{ticket.chunks_done ?? 0} из {ticket.chunk_total}{ticket.chunks_failed ? ` · не получилось ${ticket.chunks_failed}` : ''}</dd></>)}
        <dt>Прошло</dt><dd data-testid="xai-ticket-elapsed">{fmtElapsed(elapsed)}{active && ticket.est_wait_s ? ` из ${formatWait(ticket.est_wait_s)}` : ''}</dd>
        <dt>{ticket.actual_cost != null ? 'Стоимость' : 'Оценка'}</dt><dd data-testid="xai-ticket-cost">{formatUsd(cost, 3)}</dd>
      </dl>
      {active && <div className="muted xai-ticket-note" data-testid="xai-ticket-note">Можно закрыть страницу — ответ сохранится.</div>}
      {maybe > 0 && ticket.spend_state === 'possible' && (
        <div className="warn xai-ticket-maybe" data-testid="xai-ticket-maybe-spent">
          <span>{formatUsd(maybe, 3)} могли списать — проверьте <a href="https://console.x.ai/" target="_blank" rel="noreferrer">console.x.ai → Usage</a>.</span>
          <span className="xai-ticket-settle">
            <button className="btn ghost sm" type="button" disabled={busy} data-testid="xai-ticket-settle-0"
              onClick={() => void run(async () => onTicket(await settleTicket(ticket.id, 0)))}>Проверено: не списано</button>
            <button className="btn ghost sm" type="button" disabled={busy} data-testid="xai-ticket-settle-est"
              onClick={() => void run(async () => onTicket(await settleTicket(ticket.id, maybe)))}>Списано ≈{formatUsd(maybe, 3)}</button>
          </span>
        </div>
      )}
      <div className="xai-ticket-actions">
        {(ticket.status === 'sent' || ticket.status === 'cached' || (ticket.status === 'partial' && chunked)) && (
          <button className="btn primary sm" type="button" data-testid="xai-ticket-open-diff" onClick={() => onOpenDiff(ticket)}>Открыть Diff</button>
        )}
        {ticket.status === 'parse_error' && (
          <button className="btn sm" type="button" disabled={busy} data-testid="xai-ticket-reparse"
            onClick={() => void run(async () => onTicket(await reparseTicket(ticket.id)))}>Разобрать заново (бесплатно)</button>
        )}
        {(ticket.status === 'transport_error_unknown' || ticket.status === 'expired') && (
          <button className="btn sm" type="button" disabled={busy} data-testid="xai-ticket-check"
            onClick={() => void run(async () => {
              const t = await checkTicket(ticket.id);
              if (t.console_url) setConsoleUrl(t.console_url);
              onTicket(t);
            })}>Проверить ответ</button>
        )}
        {failed && !retryOffer && (
          <button className="btn sm" type="button" disabled={busy} data-testid="xai-ticket-retry"
            onClick={() => void run(async () => {
              const r = await retryTicket(ticket.id, false);
              if (r.needsConfirm) setRetryOffer(r.log); else onTicket(r.log);
            })}>Повторить (≈{formatUsd(ticket.estimated_cost ?? 0, 3)}, нужно подтверждение)</button>
        )}
      </div>
      {consoleUrl && (
        <div className="muted" data-testid="xai-ticket-console">
          xAI не вернул номер запроса — проверить можно только в <a href={consoleUrl} target="_blank" rel="noreferrer">console.x.ai → Usage</a>.
        </div>
      )}
      {retryOffer && (
        <div className="xai-ticket-retry-confirm" data-testid="xai-ticket-retry-confirm">
          <span>Отправить заново — новый платный запрос ≈ <b>{formatUsd(retryOffer.estimated_cost ?? 0, 3)}</b>?</span>
          <span>
            <button className="btn ghost sm" type="button" onClick={() => setRetryOffer(null)}>Отмена</button>
            <button className="btn primary sm" type="button" disabled={busy} data-testid="xai-ticket-retry-ok"
              onClick={() => void run(async () => { const t = await confirmRequest(retryOffer.id); setRetryOffer(null); onTicket(t); })}>Подтвердить и отправить</button>
          </span>
        </div>
      )}
      {err && <div className="err" role="alert">{err}</div>}
    </div>
  );
}
