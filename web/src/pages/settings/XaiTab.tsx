import { useEffect, useMemo, useState } from 'react';
import { api } from '@/api/client';
import type { XAIRequestLog } from '@/types/models';
import { xaiModeLabels } from '@/types/models';
import { IKey, ICheck, IDownload, IWarn } from '@/components/Icons';
import { formatUsd, formatTokens, maskKey } from '@/lib/format';
import { entryCost, monthSpend, modeShare, spendByDay } from '@/lib/xai-spend';
import { formatRuDateTime } from '@/lib/dates';
import { isKeyFullyMasked } from '@/lib/xai-cost';
import { useAppState } from '@/store/AppState';
import { getPublicSettings, patchRawSettings } from '@/api/xai-flow';
import { logTokenTotals } from '@/lib/xai-tokens';
import { t as tu } from '@/i18n';

export default function XaiTab() {
  const { settings, patchSettings, refreshSettings } = useAppState();
  const [logs, setLogs] = useState<XAIRequestLog[]>([]);
  const [draftKey, setDraftKey] = useState('');
  const [verify, setVerify] = useState('');
  const [range, setRange] = useState('7d');
  const [splitOn, setSplitOn] = useState(false);
  const [splitMax, setSplitMax] = useState(400);
  const [autoExpand, setAutoExpand] = useState(false);

  useEffect(() => {
    void api.listXaiLogs().then(setLogs);
    void getPublicSettings().then((s) => {
      setSplitOn(Boolean(s.xai_expand_split_long_lines));
      setAutoExpand(Boolean(s.xai_full_auto_expand));
      setSplitMax(Number(s.xai_expand_split_max_chars ?? 400));
    });
  }, []);

  useEffect(() => {
    if (!settings) return;
    if (settings.key_configured) {
      void api.getXaiKeyStatus().then((s) => setVerify(s.label));
    } else {
      setVerify('');
    }
  }, [settings, settings?.key_configured]);

  const daily = useMemo(() => spendByDay(logs, range === '30d' ? 30 : 7), [logs, range]);
  const modes = useMemo(() => modeShare(logs), [logs]);
  const month = useMemo(() => monthSpend(logs), [logs]);
  const maxBar = Math.max(0, ...daily.map((d) => d.usd));
  const hasSpend = logs.length > 0 && daily.some((d) => d.usd > 0);

  if (!settings) return <div>{tu('common.loading')}</div>;
  const preview = settings.key_preview || maskKey();

  async function saveKey() {
    if (!draftKey.trim()) return;
    const next = await api.saveXaiKey(draftKey);
    setDraftKey('');
    await patchSettings(next);
    await refreshSettings();
  }

  async function exportCsv() {
    const csv = await api.exportXaiLogsCsv();
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'xai-usage.csv';
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div>
      <div className="panel" style={{ marginBottom: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><IKey /> <b>{tu('s.6c2c9d61a9')}</b></div>
        <div className="muted" style={{ margin: '4px 0 8px' }}>{tu('s.c6bc5dc84a')}</div>
        <div className="key-row">
          <input
            type="password"
            autoComplete="off"
            placeholder={settings.key_configured ? preview : tu('s.dbf8bbe621')}
            value={draftKey}
            onChange={(e) => setDraftKey(e.target.value)}
            aria-label={tu('s.6c2c9d61a9')}
            data-testid="xai-key-input"
          />
          <button className="btn primary" type="button" onClick={() => void (draftKey ? saveKey() : api.verifyXaiKey().then((r) => setVerify(r.label)))}>
            {draftKey ? tu('s.d3719f25bc') : tu('s.9ffdf31e11')}
          </button>
        </div>
        {verify ? <div className="key-ok" data-testid="xai-key-status"><ICheck size={14} /> {verify}</div> : null}
        <span data-testid="xai-key-preview" hidden={!isKeyFullyMasked(preview)} />
      </div>

      <div className="settings-grid">
        <div className="panel" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <b>{tu('s.9c87ba7dd6')}</b>
            <div className="muted">{tu('s.64c6af42d2')}</div>
          </div>
          <label className="switch">
            <input type="checkbox" checked={settings.module_enabled} onChange={(e) => void patchSettings({ module_enabled: e.target.checked })} />
            <span />
          </label>
        </div>
        <div className="panel">
          <b>{tu('s.572fae0079')}</b>
          <div className="limits" style={{ marginTop: 10 }}>
            <label>{tu('s.117655a529')}<input type="number" step="0.01" value={settings.daily_budget_usd} onChange={(e) => void patchSettings({ daily_budget_usd: +e.target.value })} />
              <span className="muted">{tu('s.ef21225f73')}</span>
            </label>
            <label>{tu('s.842fe7c875')}<input type="number" step="0.01" value={settings.project_budget_usd} onChange={(e) => void patchSettings({ project_budget_usd: +e.target.value })} />
              <span className="muted">USD</span>
            </label>
            <label>{tu('s.f36d9672c4')}<input type="number" value={settings.confirm_threshold_tokens} onChange={(e) => void patchSettings({ confirm_threshold_tokens: +e.target.value })} />
              <span className="muted">{tu('s.7f5ab653c6')}</span>
            </label>
            <label>{tu('s.ea7f23de01')}<input type="number" step="0.01" value={settings.confirm_threshold_usd} onChange={(e) => void patchSettings({ confirm_threshold_usd: +e.target.value })} />
              <span className="muted">{tu('s.a2b51393c5')}</span>
            </label>
            <label>{tu('s.16958013b3')}<input type="number" value={settings.skip_confirm_below_tokens} onChange={(e) => void patchSettings({ skip_confirm_below_tokens: +e.target.value })} />
              <span className="muted">{tu('s.f1a429a772')}</span>
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={splitOn}
                onChange={(e) => {
                  setSplitOn(e.target.checked);
                  void patchRawSettings({ xai_expand_split_long_lines: e.target.checked });
                }}
              />
              {tu('s.6d5d377dc3')}</label>
            <label className="check">
              <input
                type="checkbox"
                data-testid="xai-full-auto-expand"
                checked={autoExpand}
                onChange={(e) => {
                  setAutoExpand(e.target.checked);
                  void patchRawSettings({ xai_full_auto_expand: e.target.checked });
                }}
              />
              {tu('s.e807436325')}</label>
            {splitOn && (
              <label>{tu('s.e2822b58ba')}<input
                  type="number"
                  value={splitMax}
                  onChange={(e) => {
                    const n = +e.target.value;
                    setSplitMax(n);
                    void patchRawSettings({ xai_expand_split_max_chars: n });
                  }}
                />
              </label>
            )}
          </div>
        </div>
      </div>

      <div className="settings-grid" style={{ marginTop: 12, gridTemplateColumns: '1.1fr 0.8fr 0.8fr' }}>
        <div className="panel">
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <b>{tu('s.ae18423232')}</b>
            <select value={range} onChange={(e) => setRange(e.target.value)}>
              <option value="7d">{tu('s.e65da6ce30')}</option>
              <option value="30d">{tu('s.fb925c5d79')}</option>
            </select>
          </div>
          {hasSpend ? (
            <div className="bar-chart">
              {daily.map((d) => (
                <div key={d.day} className="col">
                  <span>${d.usd.toFixed(2)}</span>
                  <i style={{ height: `${maxBar ? (d.usd / maxBar) * 100 : 0}%` }} />
                  <span>{d.day}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="muted empty-chart" data-testid="spend-empty">{tu('s.5144d7871c')}</div>
          )}
        </div>
        <div className="panel">
          <b>{tu('s.4f68e4bb26')}</b>
          {modes.length && hasSpend ? (
            <div className="donut-wrap" style={{ marginTop: 12 }}>
              <Donut slices={modes} />
              <ul>
                {modes.map((s) => (
                  <li key={s.mode} style={{ display: 'flex', gap: 6, alignItems: 'center', padding: '3px 0' }}>
                    <span style={{ width: 8, height: 8, borderRadius: 99, background: s.color }} />
                    {s.label} <span className="muted">{s.pct}%</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <div className="muted empty-chart" style={{ marginTop: 12 }}>{tu('s.5144d7871c')}</div>
          )}
        </div>
        <div className="panel">
          <div className="muted">{tu('s.68f9e7703e')}</div>
          {logs.length ? (
            <>
              <div className="cost-num" style={{ fontSize: 28 }}>{formatUsd(month.total)} USD</div>
              <div className="muted">{month.from.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })} — {month.to.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })}</div>
              {month.points.some((n) => n > 0) ? <Sparkline points={month.points} /> : null}
            </>
          ) : (
            <div className="muted empty-chart" style={{ marginTop: 12 }}>{tu('s.5144d7871c')}</div>
          )}
        </div>
      </div>

      <div className="panel" style={{ marginTop: 12 }} id="journal">
        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
          <b>{tu('s.8901e4a299')}</b>
          <button className="btn sm" type="button" onClick={() => void exportCsv()}><IDownload size={13} /> {tu('s.8ef2fb6d35')}</button>
        </div>
        {logs.length === 0 ? (
          <div className="muted" data-testid="journal-empty">{tu('s.5144d7871c')}</div>
        ) : (
          <table className="job-table">
            <thead>
              <tr>
                <th>{tu('s.0011621b7a')}</th><th>{tu('s.ff0fbd56f4')}</th><th>prompt_tokens</th><th>completion_tokens</th><th title="prompt + completion + reasoning">{tu('s.fdd4b4731d')}</th><th>{tu('s.0f57f86432')}</th><th>{tu('s.f7f293b5c5')}</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((r) => (
                <tr key={r.id}>
                  <td>{formatRuDateTime(r.timestamp)}</td>
                  <td><span className="tag">{xaiModeLabels()[r.mode] || r.mode}</span></td>
                  <td>{formatTokens(r.prompt_tokens)}</td>
                  <td>{formatTokens(r.completion_tokens)}</td>
                  <td data-testid="journal-total-tokens">{formatTokens(logTokenTotals(r).total)}</td>
                  <td>{formatUsd(entryCost(r), 4)}</td>
                  <td>
                    <span className={r.status === 'error' ? 'err' : r.status === 'partial' ? 'warn' : 'ok'}>
                      {statusLabel(r.status)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="warn-banner" data-testid="xai-privacy-banner">
        <IWarn />
        <div>
          <b>{tu('s.9c10412adf')}</b> {tu('s.de7ab694c6')}</div>
        <a href="https://x.ai" target="_blank" rel="noreferrer" className="btn sm ghost">{tu('s.cb8337807b')}</a>
      </div>
    </div>
  );
}

function statusLabel(status: string): string {
  if (status === 'error') return tu('s.72aecd9ad8');
  if (status === 'partial') return tu('s.804e2540c3');
  if (status === 'pending' || status === 'pending_confirm') return tu('s.db99ff5ca9');
  if (status === 'rejected') return tu('s.4909c5ca0e');
  return tu('s.503d1c9809');
}

function Donut({ slices }: { slices: { pct: number; color: string; label: string }[] }) {
  const r = 28;
  const c = 2 * Math.PI * r;
  let off = 0;
  return (
    <svg width="80" height="80" viewBox="0 0 80 80">
      {slices.map((s) => {
        const len = (s.pct / 100) * c;
        const el = (
          <circle key={s.label} cx="40" cy="40" r={r} fill="none" stroke={s.color} strokeWidth="10"
            strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-off} transform="rotate(-90 40 40)" />
        );
        off += len;
        return el;
      })}
    </svg>
  );
}

function Sparkline({ points }: { points: number[] }) {
  const max = Math.max(...points);
  const min = Math.min(...points);
  const w = 220, h = 48;
  const d = points.map((p, i) => {
    const x = (i / (points.length - 1)) * w;
    const y = h - ((p - min) / (max - min || 1)) * (h - 6) - 3;
    return `${i === 0 ? 'M' : 'L'}${x},${y}`;
  }).join(' ');
  return <svg width="100%" height="56" viewBox={`0 0 ${w} ${h}`}><path d={d} fill="none" stroke="#a78bfa" strokeWidth="2" /></svg>;
}
