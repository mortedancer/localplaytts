/**
 * pc-run-fixes-7/8: any run with lines on the paid runpod_fish backend (even ONE line) shows the
 * job count, the price (first request cold when the worker is cold, the rest warm — the same
 * estimate the job limit uses), the job limit and the selected lines that will be skipped, and
 * waits for «Озвучить». Nothing is sent before that. A 428 from the server (stale token, the
 * selection changed, an outdated price) opens the dialog again with a fresh estimate.
 * Free runs (Qwen / mock) start right away.
 */
import { useRef, useState } from 'react';
import PaidConfirmDialog from '@/components/PaidConfirmDialog';
import { replicasWord } from '@/api/voiceEditor';
import { enqueueGenerate, estimateGenerate, type EnrichedJob, type GenerateEstimate } from '@/api/production';
import { ApiError } from '@/api/base';

type Scope = 'line' | 'scene' | 'character' | 'project';
interface Pending { est: GenerateEstimate; title: string; again: boolean; resolve: (ok: boolean) => void; kind?: 'confirm' | 'skipped' }

export function is428(e: unknown): boolean {
  return e instanceof ApiError && e.status === 428;
}

export function usePaidGenerate() {
  const [pending, setPending] = useState<Pending | null>(null);
  const busy = useRef(false);

  async function ask(est: GenerateEstimate, title: string, again: boolean, kind: Pending['kind'] = 'confirm'): Promise<boolean> {
    const ok = await new Promise<boolean>((resolve) => setPending({ est, title, again, resolve, kind }));
    setPending(null);
    return ok;
  }

  async function run(projectId: string, scope: Scope, ids: string[], force: boolean, requireVoice: boolean, title: string): Promise<EnrichedJob | null> {
    let again = false;
    for (let attempt = 0; attempt < 4; attempt++) {
      let est: GenerateEstimate | null = null;
      try {
        est = await estimateGenerate(projectId, scope, ids, force);
      } catch {
        est = null; // estimate unavailable (old server) → plain run; the server still guards paid runs
      }
      // pc8 nit: only stage directions / empty text / already-ready → a message, nothing is sent
      if (est && !est.paid && !(est.free_lines > 0) && ((est.skipped || []).length > 0 || (est.lines || 0) > 0)) {
        await ask(est, title, false, 'skipped');
        return null;
      }
      if (est?.paid && !(await ask(est, title, again))) return null;
      try {
        return await enqueueGenerate(projectId, scope, ids, force, requireVoice, est?.confirm_token);
      } catch (e) {
        if (!is428(e)) throw e;
        again = true; // the server wants a (new) confirmation: show the fresh price again
      }
    }
    return null;
  }

  const est = pending?.est;
  const skipped = est?.skipped || [];
  const skippedDialog = pending?.kind === 'skipped' ? (
    <div className="modal-backdrop" role="presentation" onClick={() => pending.resolve(false)} data-testid="gen-skipped-all-backdrop">
      <div className="modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} data-testid="gen-skipped-all">
        <header className="modal-head">
          <h2 style={{ fontSize: 18 }}>Нечего озвучивать</h2>
        </header>
        <p data-testid="gen-skipped-all-text">Все выбранные реплики пропущены, ничего не отправлено.</p>
        <ul style={{ margin: '8px 0 0 16px', padding: 0 }}>
          {skipped.slice(0, 30).map((s) => <li key={s.line_id}>{s.text ? `«${s.text}» — ` : ''}{s.reason}</li>)}
        </ul>
        <div className="modal-actions">
          <button type="button" className="btn primary" data-testid="gen-skipped-all-ok" onClick={() => pending.resolve(false)}>Понятно</button>
        </div>
      </div>
    </div>
  ) : null;
  const dialog = (
    <>
    {skippedDialog}
    <PaidConfirmDialog
      open={!!pending && pending.kind !== 'skipped'}
      title={pending?.title || ''}
      testId="gen-confirm"
      lines={est ? [
        { label: `Запросы на Runpod Fish (реплик ${est.paid_lines}${est.free_lines ? `, ещё ${est.free_lines} бесплатно` : ''})`, jobs: est.paid_lines, usd: est.usd_total },
        ...(est.auto_retry && est.usd_max && est.usd_max > est.usd_total
          ? [{ label: `Максимум с автоповторами брака (×${est.auto_retry + 1})`, jobs: est.jobs * (est.auto_retry + 1), usd: est.usd_max }]
          : []),
      ] : []}
      coldStart={est?.cold_start}
      limitUsd={est?.limit_usd ?? null}
      note={est ? (
        <div style={{ fontSize: 12 }} data-testid="gen-confirm-details">
          {est.text && <div data-testid="gen-confirm-requests">{est.text}</div>}
          {!!est.cached_pieces && <div data-testid="gen-confirm-cached">Уже оплаченные куски из кэша: {est.cached_pieces} — бесплатно</div>}
          <div data-testid="gen-confirm-cold">Холодный старт воркера: {est.cold_start ? 'да (первая реплика)' : 'нет — воркер тёплый'}</div>
          {!est.auto_retry && <div style={{ color: 'var(--muted)' }}>Брак по проверке не переозвучивается сам: дубль сохраняется, «Повторить брак» — с новым подтверждением цены.</div>}
          {est.free_lines > 0 && <div>Бесплатно (локально): {est.free_lines}</div>}
          {pending?.again && <div className="warn" data-testid="gen-confirm-again">Сервер попросил подтвердить заново: цена или состав изменились.</div>}
          {skipped.length > 0 && (
            <details data-testid="gen-confirm-skipped" open={skipped.length <= 5}>
              <summary>Не будут озвучены: {skipped.length}</summary>
              <ul style={{ margin: '4px 0 0 16px', padding: 0 }}>
                {skipped.slice(0, 30).map((s) => <li key={s.line_id}>{s.text ? `«${s.text}» — ` : ''}{s.reason}</li>)}
              </ul>
            </details>
          )}
        </div>
      ) : undefined}
      onConfirm={() => { if (!busy.current) pending?.resolve(true); }}
      onClose={() => pending?.resolve(false)}
      confirmLabel="Озвучить"
      countWord={replicasWord}
    />
    </>
  );
  return { run, dialog };
}
