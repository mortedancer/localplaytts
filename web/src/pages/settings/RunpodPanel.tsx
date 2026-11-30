import { useCallback, useEffect, useState } from 'react';
import { useAppState } from '@/store/AppState';
import {
  deleteRunpodKey, formatRunpodUsd, getRunpodStatus, reconcileRunpod, saveRunpodKey, settleRunpodTicket, type RunpodStatus,
} from '@/api/runpod';
import { t as tu } from '@/i18n';

/** runpod-fish: endpoint, key (never shown), price, hard per-job limit and money spent so far. */
export default function RunpodPanel() {
  const { settings, patchSettings } = useAppState();
  const [st, setSt] = useState<RunpodStatus | null>(null);
  const [draftKey, setDraftKey] = useState('');
  const [msg, setMsg] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      setSt(await getRunpodStatus());
    } catch {
      setSt(null);
    }
  }, []);
  useEffect(() => { void reload(); }, [reload]);

  if (!settings) return null;
  const s = settings;
  const num = (v: number | undefined | null, d: number) => (v == null || Number.isNaN(Number(v)) ? d : Number(v));

  async function saveKey() {
    if (!draftKey.trim()) return;
    try {
      await saveRunpodKey(draftKey.trim());
      setMsg(tu('s.64c5e8164a'));
    } catch (e) {
      setMsg(e instanceof Error ? e.message : tu('s.ee3b23ecb5'));
    }
    setDraftKey('');
    await reload();
  }

  async function dropKey() {
    try {
      await deleteRunpodKey();
      setMsg(tu('s.1ff7fccb82'));
    } catch (e) {
      setMsg(e instanceof Error ? e.message : tu('s.24a33836a6'));
    }
    await reload();
  }

  const key = st?.key;
  return (
    <div className="panel" style={{ marginBottom: 12 }} data-testid="runpod-panel">
      <b>Runpod · Fish Audio Drama 3</b>
      <div className="muted">
        {tu('s.a8e9cf3b7a')}</div>
      <label style={{ display: 'block', marginTop: 10 }}>Endpoint ID
        <input className="field" data-testid="runpod-endpoint" defaultValue={String(s.runpod_fish_endpoint_id ?? '')}
          key={String(s.runpod_fish_endpoint_id ?? '')} placeholder={tu('s.87cde781fa')}
          onBlur={(e) => { const v = e.target.value.trim(); if (v !== String(s.runpod_fish_endpoint_id ?? '')) void patchSettings({ runpod_fish_endpoint_id: v }).then(reload); }}
          style={{ width: '100%' }} />
      </label>
      <div className="key-row" style={{ marginTop: 10, display: 'flex', gap: 8, alignItems: 'center' }}>
        <input type="password" autoComplete="off" data-testid="runpod-key-input" className="field"
          placeholder={key?.has_key ? tu('s.d108ccd3b7') : tu('s.3afb7ce2e0')}
          value={draftKey} onChange={(e) => setDraftKey(e.target.value)} style={{ flex: 1 }} />
        <button className="btn primary sm" type="button" data-testid="runpod-key-save" disabled={!draftKey.trim()} title={draftKey.trim() ? tu('s.98bf8b9e4c') : tu('s.58bea1b579')} onClick={() => void saveKey()}>{tu('s.d3719f25bc')}</button>
        {key?.has_key && key.source === 'file' && (
          <button className="btn sm" type="button" data-testid="runpod-key-delete" data-action="delete-runpod-key" title={tu('s.7d99ea21ea')} onClick={() => void dropKey()}>{tu('s.86ea33aef5')}</button>
        )}
      </div>
      <div className="muted" data-testid="runpod-key-status" style={{ marginTop: 4 }}>
        {st == null ? tu('s.1b3734cc80') : key?.has_key ? tu('t.967d5d2b1b', { p0: key.source === 'env' ? tu('s.8cff508e4c') : tu('s.2ba78e8e01') }) : tu('s.59b94e657c')}
      </div>
      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 10 }}>
        <label>{tu('s.3810736a6a')}<input className="field" type="number" step="0.00001" min={0} data-testid="runpod-price"
            value={num(s.runpod_fish_gpu_price_usd_per_s, 0.000525)}
            onChange={(e) => void patchSettings({ runpod_fish_gpu_price_usd_per_s: Math.max(0, Number(e.target.value) || 0) })}
            style={{ width: 110, marginLeft: 8 }} />
        </label>
        <label>{tu('s.493550b175')}<input className="field" type="number" step="0.1" min={0} data-testid="runpod-job-limit"
            value={num(s.runpod_fish_job_limit_usd, 1)}
            onChange={(e) => void patchSettings({ runpod_fish_job_limit_usd: Math.max(0, Number(e.target.value) || 0) })}
            style={{ width: 90, marginLeft: 8 }} />
        </label>
        <label>{tu('s.prefetchN')}<input className="field" type="number" step="1" min={2} max={8} data-testid="runpod-prefetch"
            value={num(s.runpod_fish_prefetch, 4)}
            onChange={(e) => {
              const n = Math.max(2, Math.min(8, Math.round(Number(e.target.value) || 4)));
              void patchSettings({ runpod_fish_prefetch: n });
            }}
            style={{ width: 70, marginLeft: 8 }} />
        </label>
        <label>{tu('s.92aacaa839')}<select data-testid="runpod-break-mode" value={String(s.runpod_fish_break_mode ?? 'tag')}
            onChange={(e) => void patchSettings({ runpod_fish_break_mode: e.target.value as 'tag' | 'split' })} style={{ marginLeft: 8 }}>
            <option value="tag">{tu('s.3fb9e5bd7b')}</option>
            <option value="split">{tu('s.d5b400e9e1')}</option>
          </select>
        </label>
        <label>{tu('s.0f92faf5f2')}<select data-testid="runpod-stress-mode" value={String(s.runpod_fish_stress_mode ?? 'strip')}
            onChange={(e) => void patchSettings({ runpod_fish_stress_mode: e.target.value as 'strip' | 'keep' })} style={{ marginLeft: 8 }}>
            <option value="strip">{tu('s.2a0c6a2d78')}</option>
            <option value="keep">{tu('s.a3aeec609f')}</option>
          </select>
        </label>
      </div>
      <div className="muted" style={{ marginTop: 6 }}>
        {tu('s.295d248657')} {tu('s.limitLive')} {tu('s.prefetchHelp')}</div>
      <div data-testid="runpod-spend" style={{ marginTop: 10 }}>
        {st == null ? tu('s.63884ca57f') : (
          <>{tu('s.78c962f39b')}{' '}<b data-testid="runpod-spend-total">{formatRunpodUsd(st.spent_total_usd)}</b>
            {' '}· GPU {Number(st.spent_gpu_s || 0).toFixed(1)} {tu('s.f4468315fe')} {st.requests}
            {st.active_job ? <> {tu('s.8bd8ee8006')} {formatRunpodUsd(st.active_job.usd)} {tu('s.beed168817')} {formatRunpodUsd(st.active_job.limit)}</> : null}
          </>
        )}
      </div>
      {st && (
        <div data-testid="runpod-billing" style={{ marginTop: 6 }}>
          {tu('s.cd04ea7cc8')}{' '}<b>{formatRunpodUsd(st.app_usd_24h ?? 0)}</b>
          {' · '}{tu('s.51c62584a5')}{' '}<b data-testid="runpod-provider-24h">{st.provider_usd_24h != null ? formatRunpodUsd(st.provider_usd_24h) : '—'}</b>
          {' '}<button type="button" className="btn ghost sm" data-testid="runpod-reconcile"
            onClick={() => void (async () => {
              try { const r = await reconcileRunpod(); setMsg(r.error ? tu('t.0dc85ddfd9', { p0: r.error }) : tu('s.e8df59aeab')); } catch (e) { setMsg(e instanceof Error ? e.message : tu('s.482763134e')); }
              await reload();
            })()}>{tu('s.b15f7fa645')}</button>
          {st.provider_error && <div className="muted" data-testid="runpod-provider-error">{tu('s.81777c6205')} {st.provider_error}</div>}
          {st.billing_warning && <div data-testid="runpod-billing-warning" style={{ color: 'var(--amber)' }}>{st.billing_warning}</div>}
          <div className="muted" data-testid="runpod-idle">{tu('s.6f17f39977')} {st.idle_timeout_s ?? '—'} {tu('s.fe16abf291')}{st.idle_source === 'runpod' ? tu('s.51c62584a5') : tu('s.82c60e2341')})</div>
        </div>
      )}
      {!!st?.possibly_spent_usd && (
        <div data-testid="runpod-possibly" style={{ marginTop: 6, color: 'var(--amber)' }}>
          {tu('s.c6f84b43bc')}{' '}<b>{formatRunpodUsd(st.possibly_spent_usd)}</b> {tu('s.96d37dee69')}<ul style={{ margin: '4px 0 0 16px', padding: 0 }}>
            {(st.tickets_unknown || []).slice(0, 10).map((t) => (
              <li key={t.id} data-testid={`runpod-unknown-${t.id}`}>
                #{t.id.slice(0, 8)} ≈{formatRunpodUsd(t.est_usd ?? 0)}{' '}
                <button type="button" className="btn ghost sm" onClick={() => void settleRunpodTicket(t.id, 0).then(reload)}>{tu('s.a81ab12517')}</button>{' '}
                <button type="button" className="btn ghost sm" onClick={() => void settleRunpodTicket(t.id, Number(t.est_usd || 0)).then(reload)}>{tu('s.2016a80fc4')} {formatRunpodUsd(t.est_usd ?? 0)}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {st?.problem && settings.tts_backend === 'runpod_fish' && (
        <div data-testid="runpod-problem" style={{ marginTop: 6, color: 'var(--amber)' }}>{st.problem}</div>
      )}
      {msg && <div className="muted" style={{ marginTop: 6 }}>{msg}</div>}
    </div>
  );
}
