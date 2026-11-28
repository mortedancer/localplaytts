import { useState } from 'react';
import type { XaiMode, XaiSettings } from '@/types/models';
import { XAI_MODE_LABEL } from '@/types/models';
import {
  projectBudgetShare,
  shouldConfirm,
  wouldExceedBudget,
  type CostEstimate,
} from '@/lib/xai-cost';
import { formatTokens, formatUsd } from '@/lib/format';
import { IWarn, IXmark, LogoMark, ISpark, IClock, IUser, IDoc, IWallet, IWave } from './Icons';

const PROMPT_STYLES = [
  { id: 'balanced', label: 'По умолчанию (сбалансированный)' },
  { id: 'strict', label: 'Строгий (минимум правок)' },
  { id: 'rich', label: 'Богатый (эмоции и паузы)' },
];

export interface XaiConfirmDialogProps {
  open: boolean;
  estimate: CostEstimate | null;
  settings: XaiSettings;
  mode?: XaiMode;
  onClose: () => void;
  onConfirm: () => void;
  onChangeSkipBelow?: (tokens: number) => void;
  onChangeStyle?: (style: string) => void;
  onChangeScope?: (scope: "scene" | "selection" | "project") => void;
  allowScopeSelect?: boolean;
}

export default function XaiConfirmDialog({
  open,
  estimate,
  settings,
  mode,
  onClose,
  onConfirm,
  onChangeSkipBelow,
  onChangeStyle,
  onChangeScope,
  allowScopeSelect = false,
}: XaiConfirmDialogProps) {
  const [dontAsk, setDontAsk] = useState(settings.skip_confirm_below_tokens >= 2000);
  if (!open || !estimate) return null;

  const usedMode = mode ?? estimate.mode;
  const share = projectBudgetShare(estimate);
  const exceeds = wouldExceedBudget(estimate);
  const decision = shouldConfirm(estimate, { ...settings, skip_confirm_below_tokens: dontAsk ? 2000 : 0 });
  void decision;

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose} data-testid="xai-confirm-backdrop">
      <div
        className="modal xai-confirm"
        role="dialog"
        aria-labelledby="xai-confirm-title"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
        data-testid="xai-confirm-dialog"
      >
        <header className="modal-head">
          <div className="modal-brand">
            <LogoMark size={20} />
            <span>LocalPlayTTS</span>
            <span className="muted">×</span>
            <span>xAI</span>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Закрыть">
            <IXmark />
          </button>
        </header>

        <h2 id="xai-confirm-title">Подтверждение запроса к xAI</h2>

        <div className="confirm-warn" role="alert" data-testid="xai-leave-warning">
          <IWarn size={16} />
          <span>Текст будет отправлен на серверы xAI</span>
        </div>

        <div className="confirm-mode">
          <ISpark size={14} />
          <span className="muted">Выбранный режим</span>
          <strong>{XAI_MODE_LABEL[usedMode]}</strong>
        </div>

        <div className="confirm-scope" data-testid="xai-confirm-scope">
          <IDoc size={14} />
          {allowScopeSelect && onChangeScope ? (
            <label>
              <span className="muted">Что отправить</span>
              <select
                data-testid="xai-confirm-scope-select"
                value={estimate.scope || "scene"}
                onChange={(e) => onChangeScope(e.target.value as "scene" | "selection" | "project")}
              >
                <option value="scene">текущая сцена</option>
                <option value="selection">выбранные реплики</option>
                <option value="project">весь проект</option>
              </select>
            </label>
          ) : null}
          <div data-testid="xai-confirm-scope-text">{scopeSummary(estimate)}</div>
          {!!estimate.line_count && (
            <div data-testid="xai-confirm-line-count">{scopeCountLine(estimate)}</div>
          )}
          {estimate.scope === "project" && (estimate.line_count || 0) > 0 && (
            <div className="warn" data-testid="xai-confirm-project-warn">
              Будут отправлены все {estimate.line_count} реплик во всех {estimate.scene_count ?? "—"} сценах
            </div>
          )}
        </div>

        <div className="confirm-grid">
          <div className="confirm-stats">
            <h3>Оценка стоимости</h3>
            <ul>
              <li>
                <IClock size={14} /> Символы <b>{formatTokens(estimate.chars)}</b>
              </li>
              <li>
                <ISpark size={14} /> Оценка входных токенов <b>~ {formatTokens(estimate.est_tokens_in)}</b>
              </li>
              <li>
                <IUser size={14} /> Оценка выходных токенов <b>~ {formatTokens(estimate.est_tokens_out)}</b>
              </li>
              {(estimate.est_reasoning_tokens ?? 0) > 0 && (
                <li>
                  <ISpark size={14} /> Reasoning (как output) <b>~ {formatTokens(estimate.est_reasoning_tokens ?? 0)}</b>
                </li>
              )}
              <li className="total">
                <IUser size={14} /> Итого токенов <b className="accent">~ {formatTokens(estimate.est_tokens_total)}</b>
              </li>
            </ul>
            <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>
              Модель {estimate.model}
              {estimate.long_context ? ' · длинный контекст (≥ 200k)' : ' · короткий контекст (< 200k)'}
              {estimate.rates_per_1m_usd && (
                <>
                  {' '}· тариф ${estimate.rates_per_1m_usd.input.toFixed(2)} / ${estimate.rates_per_1m_usd.cached_input.toFixed(2)} / ${estimate.rates_per_1m_usd.output.toFixed(2)} за 1M
                </>
              )}
              <div>
                <a href={estimate.price_table_source || 'https://docs.x.ai/developers/pricing'} target="_blank" rel="noreferrer">
                  docs.x.ai/developers/pricing
                </a>
                {estimate.price_table_retrieved ? ` · снято ${estimate.price_table_retrieved}` : ''}
              </div>
            </div>
          </div>
          <div className="confirm-cost">
            <div className="muted">Ожидаемая стоимость</div>
            <div className="cost-num" data-testid="xai-est-cost">
              {formatUsd(estimate.est_cost_usd, 3)}
            </div>
            <div className="muted">USD</div>
          </div>
        </div>

        <div className="confirm-spent">
          <div>
            <IWallet size={14} /> Потрачено в проекте{' '}
            <b>
              {formatUsd(estimate.project_spent_usd)} / {formatUsd(estimate.project_budget_usd)}
            </b>
            <div className="bar">
              <i style={{ width: `${Math.round(share * 1000) / 10}%` }} />
            </div>
            <span className="muted">{(share * 100).toFixed(1)}%</span>
          </div>
          <div>
            <IWave size={14} /> Потрачено в сессии <b>{formatUsd(estimate.session_spent_usd)}</b>
          </div>
        </div>

        <div className="confirm-wait" data-testid="xai-confirm-wait">
          {(estimate.chunks ?? 1) > 1 && (
            <div data-testid="xai-confirm-chunks">
              <IDoc size={14} /> Текст разбит на <b>{estimate.chunks} частей</b> по ~80 реплик; каждая отправляется и оплачивается отдельно; цена — сумма частей.
            </div>
          )}
          {estimate.est_wait_s != null && (
            <div>
              <IClock size={14} /> Ожидание ответа: <b data-testid="xai-confirm-wait-time">{formatWait(estimate.est_wait_s)}</b>
            </div>
          )}
          <div className="muted" data-testid="xai-confirm-wait-note">
            Ответ может готовиться несколько минут. Страницу можно закрыть — ответ сохранится и появится в карточке запроса.
          </div>
          {(estimate.possibly_spent_usd ?? 0) > 0 && (
            <div className="warn" data-testid="xai-confirm-maybe-spent">
              <IWarn size={14} /> {formatUsd(estimate.possibly_spent_usd ?? 0, 2)} могли списать по прошлым запросам с неизвестным исходом — они учтены в лимитах.
            </div>
          )}
        </div>

        {exceeds && (
          <div className="confirm-warn" data-testid="xai-budget-warn">
            <IWarn size={16} /> Запрос превысит бюджет проекта.
          </div>
        )}

        <label className="confirm-style">
          <span>
            <IDoc size={14} /> Стиль системного промпта
          </span>
          <select
            value={settings.system_prompt_style}
            onChange={(e) => onChangeStyle?.(e.target.value)}
          >
            {PROMPT_STYLES.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </label>

        <label className="check">
          <input
            type="checkbox"
            checked={dontAsk}
            onChange={(e) => {
              setDontAsk(e.target.checked);
              onChangeSkipBelow?.(e.target.checked ? 2000 : 0);
            }}
          />
          Больше не спрашивать для запросов &lt; 2000 токенов
        </label>

        <footer className="modal-actions">
          <button className="btn ghost" onClick={onClose}>
            Отмена
          </button>
          <button className="btn primary" onClick={onConfirm} data-testid="xai-confirm-submit">
            Подтвердить и отправить
          </button>
        </footer>
        {/* The API key is intentionally never rendered here. */}
      </div>
    </div>
  );
}


export function scopeSummary(est: CostEstimate): string {
  const n = est.line_count ?? 0;
  const titles = (est.scene_titles || []).filter(Boolean);
  if (est.scope === "project") {
    return `Весь проект${titles.length === 1 && titles[0] ? ` «${titles[0]}»` : ""}`;
  }
  if (est.scope === "selection") return n ? `Выбор, ${n} ${replicas(n)}` : "Выбор";
  if (titles.length === 1) return titles[0];
  if (titles.length > 1) return titles.join(", ");
  return "Текущая сцена";
}

export function scopeCountLine(est: CostEstimate): string {
  const n = est.line_count ?? 0;
  const b = est.breakdown || {};
  const bits: string[] = [];
  if (b.dialogue) bits.push(`диалогов ${b.dialogue}`);
  if (b.stage_direction) bits.push(`ремарок ${b.stage_direction}`);
  if (b.sfx) bits.push(`SFX ${b.sfx}`);
  if (b.heading) bits.push(`заголовков ${b.heading}`);
  const extra = bits.length ? ` (${bits.join(", ")})` : "";
  const scenes = est.scene_count && est.scope !== "scene" ? `, ${est.scene_count} сцен` : "";
  return `${n} ${replicas(n)}${scenes}${extra}`;
}

function replicas(n: number): string {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return "реплика";
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return "реплики";
  return "реплик";
}

/** «~3 мин», «~40 с», «~1 ч 5 мин» */
export function formatWait(sec: number): string {
  const s = Math.max(1, Math.round(sec));
  if (s < 60) return `~${s} с`;
  const m = Math.round(s / 60);
  if (m < 60) return `~${m} мин`;
  return `~${Math.floor(m / 60)} ч ${m % 60} мин`;
}
