/**
 * pc-run-fixes-9: the card of one xAI ticket (instead of a spinner). The ticket lives on the
 * server; the card can be closed / the page reloaded — it comes back while the ticket is open.
 * Also the «possibly charged» row (fixes-10 J1) and the free actions: «Parse again»,
 * «Check the reply», and «Retry (≈$X, confirmation required)» = a NEW ticket after a fresh
 * price confirmation (never automatic).
 */
import { useEffect, useState } from 'react';
import type { XaiRequestLog } from '@/api/xai-flow';
import { checkTicket, confirmRequest, isActive, reparseTicket, retryTicket, serverErrorText, settleTicket, ticketErrorText } from '@/api/xai-flow';
import { formatUsd } from '@/lib/format';
import { formatWait } from '@/components/XaiConfirmDialog';
import { t as tu } from '@/i18n';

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
  return m ? tu('t.c36d1394a0', { p0: m, p1: String(r).padStart(2, '0') }) : tu('t.2dd8ed31ee', { p0: r });
}

export default function XaiTicketCard({ ticket, onTicket, onOpenDiff, onClose }: XaiTicketCardProps) {
  const active = isActive(ticket);
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [retryOffer, setRetryOffer] = useState<XaiRequestLog | null>(null);
  const [consoleUrl, setConsoleUrl] = useState<string | null>(null);
  // pc-run-fixes-10 (review #5): at 390 px the card covered the bottom of the screen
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
  const failed = ['transport_error_unknown', 'expired', 'error', 'parse_error', 'failed_parse'].includes(ticket.status) || (ticket.status === 'partial' && chunked);
  const maybe = ticket.possibly_spent_usd ?? 0;

  async function run(fn: () => Promise<void>) {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e) { setErr(e instanceof Error ? e.message : tu('s.0b5f48821f')); } finally { setBusy(false); }
  }

  if (folded) {
    return (
      <button type="button" className={`xai-ticket-card folded${failed ? ' bad' : ''}`} data-testid="xai-ticket-folded"
        data-status={ticket.status} onClick={() => setFolded(false)} title={tu('s.b8c985d3fb')}>
        {active && <span className="spin-dot" aria-hidden />}
        <span>xAI: {failed ? tu('s.c394f7f85f') : (ticket.status_text || ticket.status)} · {fmtElapsed(elapsed)}</span>
      </button>
    );
  }

  return (
    <div className={`xai-ticket-card${failed ? ' bad' : ''}`} data-testid="xai-ticket-card" data-status={ticket.status} role="status" aria-live="polite">
      <div className="xai-ticket-head">
        <strong>{tu('s.2dffd748f6')}</strong>
        <span className="muted mono" data-testid="xai-ticket-id" title={ticket.id}>#{ticket.id.slice(0, 8)}</span>
        {(ticket.attempt ?? 1) > 1 && <span className="muted">{tu('s.c0057f795b')} {ticket.attempt}</span>}
        <button className="icon-btn sm" type="button" aria-label={tu('s.4faa82f560')} title={tu('s.4faa82f560')} data-testid="xai-ticket-fold" onClick={() => setFolded(true)}>–</button>
        {onClose && !active && <button className="icon-btn sm" type="button" aria-label={tu('s.10729118a0')} data-testid="xai-ticket-close" onClick={onClose}>×</button>}
      </div>
      <div className="xai-ticket-status" data-testid="xai-ticket-status">
        {active && <span className="spin-dot" aria-hidden />}
        {failed ? ticketErrorText(ticket) : (ticket.status_text || ticket.status)}
      </div>
      {ticket.failed_parts && ticket.failed_parts.length > 0 && (
        <ul className="xai-ticket-failed-parts err" data-testid="xai-ticket-failed-parts">
          {ticket.failed_parts.map((p) => (
            <li key={String(p.chunk_index)} data-testid="xai-ticket-failed-part">
              {serverErrorText(p) || p.error_en}
            </li>
          ))}
        </ul>
      )}
      <dl className="xai-ticket-facts">
        {chunked && (<><dt>{tu('s.e6871d8720')}</dt><dd data-testid="xai-ticket-chunks">{ticket.chunks_done ?? 0} {tu('s.beed168817')} {ticket.chunk_total}{ticket.chunks_failed ? tu('t.e2457abe11', { p0: ticket.chunks_failed }) : ''}</dd></>)}
        <dt>{tu('s.e7d2ef425d')}</dt><dd data-testid="xai-ticket-elapsed">{fmtElapsed(elapsed)}{active && ticket.est_wait_s ? tu('t.792596ea7a', { p0: formatWait(ticket.est_wait_s) }) : ''}</dd>
        <dt>{ticket.actual_cost != null ? tu('s.2da1d17d10') : tu('s.bb3c79d715')}</dt><dd data-testid="xai-ticket-cost">{formatUsd(cost, 3)}</dd>
      </dl>
      {active && <div className="muted xai-ticket-note" data-testid="xai-ticket-note">{tu('s.1d157ff2d9')}</div>}
      {maybe > 0 && ticket.spend_state === 'possible' && (
        <div className="warn xai-ticket-maybe" data-testid="xai-ticket-maybe-spent">
          <span>{formatUsd(maybe, 3)} {tu('s.029fa764e6')}{' '}<a href="https://console.x.ai/" target="_blank" rel="noreferrer">console.x.ai → Usage</a>.</span>
          <span className="xai-ticket-settle">
            <button className="btn ghost sm" type="button" disabled={busy} data-testid="xai-ticket-settle-0"
              onClick={() => void run(async () => onTicket(await settleTicket(ticket.id, 0)))}>{tu('s.2b2106da0d')}</button>
            <button className="btn ghost sm" type="button" disabled={busy} data-testid="xai-ticket-settle-est"
              onClick={() => void run(async () => onTicket(await settleTicket(ticket.id, maybe)))}>{tu('s.539eef29a0')} {formatUsd(maybe, 3)}</button>
          </span>
        </div>
      )}
      <div className="xai-ticket-actions">
        {(ticket.status === 'sent' || ticket.status === 'cached' || (ticket.status === 'partial' && chunked)) && (
          <button className="btn primary sm" type="button" data-testid="xai-ticket-open-diff" onClick={() => onOpenDiff(ticket)}>{tu('s.0f28c0396a')}</button>
        )}
        {ticket.status === 'parse_error' && (
          <button className="btn sm" type="button" disabled={busy} data-testid="xai-ticket-reparse"
            onClick={() => void run(async () => onTicket(await reparseTicket(ticket.id)))}>{tu('s.17d26c5504')}</button>
        )}
        {(ticket.status === 'transport_error_unknown' || ticket.status === 'expired') && (
          <button className="btn sm" type="button" disabled={busy} data-testid="xai-ticket-check"
            onClick={() => void run(async () => {
              const t = await checkTicket(ticket.id);
              if (t.console_url) setConsoleUrl(t.console_url);
              onTicket(t);
            })}>{tu('s.858ddeb19e')}</button>
        )}
        {failed && !retryOffer && (
          <button className="btn sm" type="button" disabled={busy} data-testid="xai-ticket-retry"
            onClick={() => void run(async () => {
              const r = await retryTicket(ticket.id, false);
              if (r.needsConfirm) setRetryOffer(r.log); else onTicket(r.log);
            })}>{tu('s.a9c74e5af4')} {formatUsd(ticket.estimated_cost ?? 0, 3)}{tu('s.e8bf57d308')}</button>
        )}
      </div>
      {consoleUrl && (
        <div className="muted" data-testid="xai-ticket-console">
          {tu('s.055144d204')}{' '}<a href={consoleUrl} target="_blank" rel="noreferrer">console.x.ai → Usage</a>.
        </div>
      )}
      {retryOffer && (
        <div className="xai-ticket-retry-confirm" data-testid="xai-ticket-retry-confirm">
          <span>{tu('s.3214cadb2d')}{' '}<b>{formatUsd(retryOffer.estimated_cost ?? 0, 3)}</b>?</span>
          <span>
            <button className="btn ghost sm" type="button" onClick={() => setRetryOffer(null)}>{tu('s.0ec753be8d')}</button>
            <button className="btn primary sm" type="button" disabled={busy} data-testid="xai-ticket-retry-ok"
              onClick={() => void run(async () => { const t = await confirmRequest(retryOffer.id); setRetryOffer(null); onTicket(t); })}>{tu('s.b574c60be7')}</button>
          </span>
        </div>
      )}
      {err && <div className="err" role="alert">{err}</div>}
    </div>
  );
}
