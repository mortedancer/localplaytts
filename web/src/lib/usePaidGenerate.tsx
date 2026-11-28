/**
 * pc-run-fixes-7/8: any run with lines on the paid runpod_fish backend (even ONE line) shows the
 * job count, the price (first request cold when the worker is cold, the rest warm — the same
 * estimate the job limit uses), the job limit and the selected lines that will be skipped, and
 * waits for «Voice». Nothing is sent before that. A 428 from the server (stale token, the
 * selection changed, an outdated price) opens the dialog again with a fresh estimate.
 * Free runs (Qwen / mock) start right away.
 */
import { useRef, useState } from 'react';
import PaidConfirmDialog from '@/components/PaidConfirmDialog';
import { replicasWord } from '@/api/voiceEditor';
import { enqueueGenerate, estimateGenerate, type EnrichedJob, type GenerateEstimate } from '@/api/production';
import { ApiError } from '@/api/base';
import { t as tu } from '@/i18n';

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
          <h2 style={{ fontSize: 18 }}>{tu('s.22efa08221')}</h2>
        </header>
        <p data-testid="gen-skipped-all-text">{tu('s.64159617c1')}</p>
        <ul style={{ margin: '8px 0 0 16px', padding: 0 }}>
          {skipped.slice(0, 30).map((s) => <li key={s.line_id}>{s.text ? `«${s.text}» — ` : ''}{s.reason}</li>)}
        </ul>
        <div className="modal-actions">
          <button type="button" className="btn primary" data-testid="gen-skipped-all-ok" onClick={() => pending.resolve(false)}>{tu('s.f127f2a1ee')}</button>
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
        { label: tu('t.00578b18a0', { p0: est.paid_lines, p1: est.free_lines ? tu('t.dc8400ca94', { p0: est.free_lines }) : '' }), jobs: est.paid_lines, usd: est.usd_total },
        ...(est.auto_retry && est.usd_max && est.usd_max > est.usd_total
          ? [{ label: tu('t.10cb460022', { p0: est.auto_retry + 1 }), jobs: est.jobs * (est.auto_retry + 1), usd: est.usd_max }]
          : []),
      ] : []}
      coldStart={est?.cold_start}
      limitUsd={est?.limit_usd ?? null}
      note={est ? (
        <div style={{ fontSize: 12 }} data-testid="gen-confirm-details">
          {est.text && <div data-testid="gen-confirm-requests">{est.text}</div>}
          {!!est.cached_pieces && <div data-testid="gen-confirm-cached">{tu('s.2024da128c')} {est.cached_pieces} {tu('s.91cefcbfde')}</div>}
          <div data-testid="gen-confirm-cold">{tu('s.a4d67e157a')} {est.cold_start ? tu('s.be1a0feaf6') : tu('s.b48a9fc31c')}</div>
          {!est.auto_retry && <div style={{ color: 'var(--muted)' }}>{tu('s.6ea4fc6d88')}</div>}
          {est.free_lines > 0 && <div>{tu('s.9b63583ede')} {est.free_lines}</div>}
          {pending?.again && <div className="warn" data-testid="gen-confirm-again">{tu('s.0762e9a0ce')}</div>}
          {skipped.length > 0 && (
            <details data-testid="gen-confirm-skipped" open={skipped.length <= 5}>
              <summary>{tu('s.8a000032df')} {skipped.length}</summary>
              <ul style={{ margin: '4px 0 0 16px', padding: 0 }}>
                {skipped.slice(0, 30).map((s) => <li key={s.line_id}>{s.text ? `«${s.text}» — ` : ''}{s.reason}</li>)}
              </ul>
            </details>
          )}
        </div>
      ) : undefined}
      onConfirm={() => { if (!busy.current) pending?.resolve(true); }}
      onClose={() => pending?.resolve(false)}
      confirmLabel={tu('s.8cd8ba82f5')}
      countWord={replicasWord}
    />
    </>
  );
  return { run, dialog };
}
