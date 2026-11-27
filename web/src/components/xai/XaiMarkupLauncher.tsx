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
import { estimate, runConfirmedRequest } from '@/api/xai-flow';
import { ISpark } from '@/components/Icons';

export interface XaiMarkupLauncherProps {
  projectId: string;
  /** empty = whole project */
  lineIds: string[];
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
}: XaiMarkupLauncherProps) {
  const nav = useNavigate();
  const { settings, patchSettings } = useAppState();
  const [activeMode, setActiveMode] = useState<XaiMode>(mode);
  const [open, setOpen] = useState(false);
  const [estimateData, setEstimateData] = useState<CostEstimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const disabledReason = !settings
    ? 'Настройки ещё загружаются'
    : !settings.module_enabled
      ? 'Модуль авторазметки выключен в настройках'
      : busy
        ? 'Запрос выполняется'
        : !projectId
          ? 'Сначала создайте проект'
          : '';

  async function send(_est: CostEstimate | null, confirmed: boolean) {
    setBusy(true);
    setError(null);
    try {
      const log = await runConfirmedRequest(projectId, {
        mode: activeMode,
        line_ids: lineIds.length ? lineIds : undefined,
        confirm: confirmed,
      });
      if (log.status === 'error') {
        setError(log.error || 'xAI вернул ошибку');
        return;
      }
      nav(`/project/${projectId}/diff?request=${encodeURIComponent(log.id)}`);
      const applied = log.result?.applied_line_ids;
      if (applied && applied.length) onApplied?.(applied);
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
      const est = await estimate(projectId, {
        mode: activeMode,
        line_ids: lineIds.length ? lineIds : undefined,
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
    autoOpened.current = true;
    if (disabledReason) {
      setError(`Авторазметку открыть нельзя: ${disabledReason}`);  // say why the deep link did nothing
      return;
    }
    void start(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoOpen, disabledReason]);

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
        />
      )}
    </span>
  );
}
