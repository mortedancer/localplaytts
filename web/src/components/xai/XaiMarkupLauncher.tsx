/**
 * [ui-base contract] Entry point into the xAI markup flow
 * (estimate -> confirm dialog -> request -> diff page). Implementation: stream 03.
 * Stream 04 renders it in the editor toolbar / line menu; nobody else calls the
 * xAI endpoints directly.
 */
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { XaiMode } from '@/types/models';
import { XAI_MODE_LABEL } from '@/types/models';
import { useAppState } from '@/store/AppState';
import XaiConfirmDialog from '@/components/XaiConfirmDialog';
import type { CostEstimate } from '@/lib/xai-cost';
import type { XaiRequestLog } from '@/api/xai-flow';
import { confirmRequest, createRequest, estimate, isActive, listTickets, ticketErrorText, waitForResult } from '@/api/xai-flow';
import XaiTicketCard from '@/components/xai/XaiTicketCard';
import { ISpark } from '@/components/Icons';

export interface XaiMarkupLauncherProps {
  projectId: string;
  /** lines of the default scope (current scene or the checkbox selection). Never empty for the toolbar. */
  lineIds: string[];
  /** all play lines — used when the user picks «весь проект» */
  allLineIds?: string[];
  scope?: "scene" | "selection" | "project";
  allowScopeSelect?: boolean;
  mode: XaiMode;
  label?: string;
  className?: string;
  /** called after the user accepted (all or part of) the diff */
  onApplied?: (appliedLineIds: string[]) => void;
  /** optional: show a mode <select> next to the button (default hidden) */
  allowModeSelect?: boolean;
  /** pc-run-fixes-5 #7: open the estimate/confirm dialog once on mount (deep link ?confirm=1
   *  from «О приложении»). Never sends anything by itself — the user still confirms. */
  autoOpen?: boolean;
}

export default function XaiMarkupLauncher({
  projectId,
  lineIds,
  mode,
  label = 'Авторазметка',
  className = 'btn sm',
  onApplied,
  allowModeSelect = false,
  autoOpen = false,
  scope: initialScope = "selection",
  allowScopeSelect = false,
  allLineIds = [],
}: XaiMarkupLauncherProps) {
  const nav = useNavigate();
  const { settings, patchSettings } = useAppState();
  const [activeMode, setActiveMode] = useState<XaiMode>(mode);
  const [scope, setScope] = useState<"scene" | "selection" | "project">(initialScope);
  const [open, setOpen] = useState(false);
  const [estimateData, setEstimateData] = useState<CostEstimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ticket, setTicket] = useState<XaiRequestLog | null>(null);

  const disabledReason = !settings
    ? 'Настройки ещё загружаются'
    : !settings.module_enabled
      ? 'Модуль авторазметки выключен в настройках'
      : busy
        ? 'Запрос выполняется'
        : ticket && isActive(ticket)
          ? 'Запрос к xAI уже выполняется — дождитесь ответа'
        : !projectId
          ? 'Сначала создайте проект'
          : '';

  // pc-run-fixes-9: the request is a ticket on the server; the launcher shows its card and polls
  // it with no time limit (2.5 s). After a reload the open ticket comes back (listTickets).
  const followRef = useRef<AbortController | null>(null);

  function openDiff(t: XaiRequestLog) {
    nav(`/project/${projectId}/diff?request=${encodeURIComponent(t.id)}`);
    const applied = t.result?.applied_line_ids;
    if (applied && applied.length) onApplied?.(applied);
  }

  function follow(t: XaiRequestLog) {
    setTicket(t);
    if (!isActive(t)) return;
    followRef.current?.abort();
    const ctl = new AbortController();
    followRef.current = ctl;
    void waitForResult(t.id, { onUpdate: (u) => { if (!ctl.signal.aborted) setTicket(u); }, signal: ctl.signal })
      .then((done) => {
        if (ctl.signal.aborted) return;
        setTicket(done);
        if (done.status === 'sent' || done.status === 'cached') openDiff(done);
      })
      .catch(() => { /* unmounted or the ticket vanished */ });
  }

  useEffect(() => {
    if (!projectId) return undefined;
    let alive = true;
    void listTickets(projectId, true)
      .then((list) => { if (alive && list.length) follow(list[0]); })
      .catch(() => {});
    return () => { alive = false; followRef.current?.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  function idsFor(sc: "scene" | "selection" | "project"): string[] {
    if (sc === "project") return allLineIds.length ? allLineIds : lineIds;
    return lineIds;
  }

  async function send(_est: CostEstimate | null, confirmed: boolean, sc = scope) {
    const ids = idsFor(sc);
    if (!ids.length && sc !== "project") {
      setError("нечего отправлять: нет реплик в текущей области");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await createRequest(projectId, {
        mode: activeMode,
        line_ids: ids.length ? ids : undefined,
        scope: sc,
        confirm: confirmed,
      });
      let log = created.log;
      if (created.needsConfirm) log = await confirmRequest(log.id);
      if (log.status === 'sent' || log.status === 'cached') {
        setTicket(null);
        openDiff(log);
        return;
      }
      if (log.status === 'error') {
        setError(ticketErrorText(log));
        return;
      }
      follow(log);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось отправить запрос');
    } finally {
      setBusy(false);
      setOpen(false);
    }
  }

  async function start(forceDialog = false) {
    if (disabledReason) return;
    setBusy(true);
    setError(null);
    try {
      const sc = scope;
      const ids = idsFor(sc);
      if (!ids.length && sc !== "project") {
        setError("нечего отправлять: нет реплик в текущей области");
        return;
      }
      const est = await estimate(projectId, {
        mode: activeMode,
        line_ids: ids.length ? ids : undefined,
        scope: sc,
      });
      setEstimateData(est);
      const skipBelow = settings?.skip_confirm_below_tokens ?? 0;
      if (!forceDialog && skipBelow > 0 && est.est_tokens_total < skipBelow) {
        await send(est, true);
        return;
      }
      setOpen(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось оценить стоимость');
    } finally {
      setBusy(false);
    }
  }

  const autoOpened = useRef(false);
  useEffect(() => {
    if (!autoOpen || autoOpened.current || !settings || busy) return;
    if (disabledReason) {
      autoOpened.current = true;
      setError(`Авторазметку открыть нельзя: ${disabledReason}`);  // say why the deep link did nothing
      return;
    }
    // Editor sets sceneId only after detail loads; wait for those ids so ?confirm=1
    // still opens the dialog instead of "нечего отправлять".
    if (scope !== "project" && idsFor(scope).length === 0) return;
    autoOpened.current = true;
    void start(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoOpen, disabledReason, lineIds, allLineIds, scope, settings]);

  return (
    <span className="xai-launcher" data-testid="xai-markup-launcher">
      {allowModeSelect && (
        <select
          className="field"
          aria-label="Режим авторазметки"
          value={activeMode}
          onChange={(e) => setActiveMode(e.target.value as XaiMode)}
          disabled={Boolean(disabledReason)}
        >
          {(Object.keys(XAI_MODE_LABEL) as XaiMode[]).map((id) => (
            <option key={id} value={id}>{XAI_MODE_LABEL[id]}</option>
          ))}
        </select>
      )}
      <button
        className={className}
        type="button"
        onClick={() => void start()}
        disabled={Boolean(disabledReason)}
        title={disabledReason || label}
        data-testid="xai-markup-launch"
      >
        <ISpark size={13} /> {busy ? 'Отправка…' : label}
      </button>
      {error && <span className="err" role="alert">{error}</span>}
      {ticket && (
        <XaiTicketCard
          ticket={ticket}
          onTicket={(t) => follow(t)}
          onOpenDiff={(t) => openDiff(t)}
          onClose={() => setTicket(null)}
        />
      )}
      {settings && (
        <XaiConfirmDialog
          open={open}
          estimate={estimateData}
          settings={settings}
          mode={activeMode}
          onClose={() => setOpen(false)}
          onConfirm={() => void send(estimateData, true)}
          onChangeSkipBelow={(n) => void patchSettings({ skip_confirm_below_tokens: n })}
          onChangeStyle={(s) => void patchSettings({ system_prompt_style: s })}
          allowScopeSelect={allowScopeSelect}
          onChangeScope={allowScopeSelect ? (sc) => { setScope(sc); void (async () => {
            setBusy(true);
            try {
              const ids = idsFor(sc);
              const est = await estimate(projectId, { mode: activeMode, line_ids: ids.length ? ids : undefined, scope: sc });
              setEstimateData(est);
            } catch (e) {
              setError(e instanceof Error ? e.message : "Не удалось оценить стоимость");
            } finally {
              setBusy(false);
            }
          })(); } : undefined}
        />
      )}
    </span>
  );
}
