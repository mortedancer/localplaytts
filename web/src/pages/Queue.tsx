import { useCallback, useEffect, useMemo, useState } from 'react';
import { lineStateLabels, readyCount, type LineState } from '@/api/production';
import { Link } from 'react-router-dom';
import { api } from '@/api/client';
import {
  cancelJob,
  formatEta,
  getQueueState,
  jobIsActive,
  listAllJobs,
  mapJobStatus,
  pauseQueue,
  resumeQueue,
  retryJob,
  type EnrichedJob,
  type QueueState,
} from '@/api/production';
import { usePaidGenerate } from '@/lib/usePaidGenerate';
import type { QueueLogEntry } from '@/types/models';
import { AppShell, DefaultActions, EngineSideFooter } from '@/components/Chrome';
import { formatRuTime } from '@/lib/dates';
import { t as tu } from '@/i18n';

// pc-run-fixes-6: scope names in Russian (were line / scene / project)
const scopeLabel = (k: string) => ({ line: tu('s.800b0c7892'), scene: tu('s.08fcd06b1a'), character: tu('s.656799158d'), project: tu('s.bdb3f7c316') } as Record<string, string>)[k] ?? k;
import { IClock, IPlay, ICheck, IChip, IXmark, IRefresh, IPause } from '@/components/Icons';
import { useAppState } from '@/store/AppState';
import { formatRunpodUsd, getRunpodStatus, type RunpodStatus } from '@/api/runpod';

function jobProgressPct(j: EnrichedJob): number {
  const raw = Number(j.progress ?? 0);
  return raw <= 1 ? Math.round(raw * 100) : Math.round(raw);
}

export default function Queue() {
  const paidGen = usePaidGenerate();
  const { status } = useAppState();
  const [jobs, setJobs] = useState<EnrichedJob[]>([]);
  const [logs, setLogs] = useState<QueueLogEntry[]>([]);
  const [state, setState] = useState<QueueState>({ paused: false, active: 0, queued: 0 });
  const [level, setLevel] = useState('all');
  const [errorDetail, setErrorDetail] = useState<string | null>(null);
  const [openFailed, setOpenFailed] = useState<string | null>(null);

  // do_utra #6: «82 of 94 done, 12 with an error» → re-voice only those 12
  async function revoiceFailed(j: EnrichedJob) {
    const ids = (j.failed_lines ?? []).map((f) => f.line_id);
    if (!ids.length || !j.project_id) return;
    const job = await paidGen.run(j.project_id, 'line', ids, true, true, tu('t.dc082565d9', { p0: ids.length }));
    if (!job) return;
    setOpenFailed(null);
    await reload();
  }
  const [busy, setBusy] = useState<string | null>(null);
  const [runpod, setRunpod] = useState<RunpodStatus | null>(null);

  const vramUsed = status?.vram_used_gb ?? 0;
  const vramTotal = status?.vram_total_gb ?? 0;
  const gpu = status?.gpu_available ? (status.gpu_name || status.gpu_label || tu('s.fdc64e6ca7')) : (status?.gpu_label || tu('s.fdc64e6ca7'));

  const reload = useCallback(async () => {
    const [rows, qs, sys, rp] = await Promise.all([
      listAllJobs().catch(() => [] as EnrichedJob[]),
      getQueueState().catch(() => ({ paused: false, active: 0, queued: 0 } as QueueState)),
      api.getSystemStatus().catch(() => null),
      getRunpodStatus().catch(() => null),
    ]);
    setJobs(rows);
    setRunpod(rp && (rp.backend_active || rp.requests > 0) ? rp : null);
    setState(qs);
    const synthesized: QueueLogEntry[] = (qs.logs ?? []).map((l) => ({
      time: l.time ? formatRuTime(String(l.time)) : '—',
      level: (l.level as QueueLogEntry['level']) || 'INFO',
      message: String(l.message ?? ''),
    }));
    for (const j of rows) {
      if (j.error) synthesized.push({ time: j.finished_at ? formatRuTime(j.finished_at) : '—', level: 'ERROR', message: `${j.id}: ${j.error}` });
      else if (j.message) synthesized.push({ time: (j.finished_at || j.started_at) ? formatRuTime(String(j.finished_at || j.started_at)) : '—', level: 'INFO', message: `${j.id}: ${j.message}` });
    }
    setLogs(synthesized);
    void sys;
  }, []);

  const hasActive = jobs.some((j) => jobIsActive(j.status)) || state.active > 0 || state.queued > 0;
  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => {
    const ms = hasActive ? 1500 : 10000;
    const t = window.setInterval(() => { void reload(); }, ms);
    return () => window.clearInterval(t);
  }, [hasActive, reload]);

  const doneToday = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10);
    return jobs.filter((j) => mapJobStatus(j.status) === 'done' && String(j.finished_at || j.created_at || '').startsWith(today)).length;
  }, [jobs]);

  const pct = vramTotal > 0 ? (vramUsed / vramTotal) * 100 : 0;
  const visibleLogs = logs.filter((l) => level === 'all' || l.level === level);
  const speeds = jobs
    .filter((j) => mapJobStatus(j.status) === 'done' && j.started_at && j.finished_at && (j.total_count || 0) > 0)
    .map((j) => {
      const sec = (Date.parse(j.finished_at!) - Date.parse(j.started_at!)) / 1000;
      return sec > 0 ? (j.total_count || 1) / sec : 0;
    })
    .filter((x) => x > 0);
  const avgPerSec = speeds.length ? speeds.reduce((a, b) => a + b, 0) / speeds.length : 0;

  async function onPauseResume() {
    setBusy('pause');
    try {
      if (state.paused) await resumeQueue();
      else await pauseQueue();
      await reload();
    } finally {
      setBusy(null);
    }
  }

  return (
    <AppShell
      dataScreen="queue"
      actions={<DefaultActions />}
      sideFooter={
        <div>
          <EngineSideFooter status={status} />
          <div>{tu('s.1901be01b6')}</div>
          <div>{state.paused ? tu('s.09c8c1c162') : tu('s.b9f4621d8d')}</div>
        </div>
      }
    >
      <div className="page" data-testid="queue-page">
        {paidGen.dialog}
        <h1 style={{ marginBottom: 14 }}>{tu('s.dffa517cc0')}</h1>
        <div className="kpi-row">
          <div className="kpi" data-testid="kpi-active"><div className="muted"><IPlay size={13} /> {tu('s.26316ca353')}</div><div className="n">{state.active}</div></div>
          <div className="kpi" data-testid="kpi-queued"><div className="muted"><IClock size={13} /> {tu('s.b3c34fea24')}</div><div className="n">{state.queued}</div></div>
          <div className="kpi" data-testid="kpi-done"><div className="muted"><ICheck size={13} /> {tu('s.28c7b8ffa8')}</div><div className="n ok">{doneToday}</div></div>
          <div className="kpi">
            <div className="muted"><IChip size={13} /> VRAM {vramTotal > 0 ? tu('t.cc5551adce', { p0: vramUsed.toFixed(1), p1: vramTotal.toFixed(1) }) : tu('s.fdc64e6ca7')}</div>
            <div className={'progress ' + (pct > 0 ? 'busy' : '')} style={{ marginTop: 8 }}><i style={{ width: `${Math.min(100, pct)}%` }} /></div>
            <div className="muted">{vramTotal > 0 ? `${pct.toFixed(1)}%` : gpu}</div>
          </div>
          {runpod && (
            <div className="kpi" data-testid="kpi-runpod" title={tu('s.4d3a650af0')}>
              <div className="muted">{tu('s.899b0869be')}</div>
              <div className="n" data-testid="kpi-runpod-total">{formatRunpodUsd(runpod.spent_total_usd)}</div>
              <div className="muted">
                {runpod.active_job
                  ? tu('t.0c2dfe5318', { p0: formatRunpodUsd(runpod.active_job.usd), p1: formatRunpodUsd(runpod.active_job.limit) })
                  : tu('t.ab62f640f1', { p0: Number(runpod.spent_gpu_s || 0).toFixed(0), p1: runpod.requests })}
              </div>
            </div>
          )}
        </div>
        <table className="job-table" data-testid="job-table">
          <thead>
            <tr>
              <th>ID</th><th>{tu('s.48b486d9c5')}</th><th>{tu('s.ecf9896fbd')}</th><th>{tu('s.88d59af4fe')}</th><th>{tu('s.f7f293b5c5')}</th><th>ETA</th><th>{tu('s.9978ac34b2')}</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((j) => {
              const st = mapJobStatus(j.status);
              const progress = jobProgressPct(j);
              const remaining = Math.max(0, (j.total_count || 0) - (j.done_count || 0));
              const eta = st === 'generating' || st === 'queued'
                ? formatEta(avgPerSec > 0 ? remaining / avgPerSec : null)
                : (j.started_at && j.finished_at
                  ? formatEta((Date.parse(j.finished_at) - Date.parse(j.started_at)) / 1000)
                  : null);
              return [
                <tr key={j.id} className={st === 'generating' ? 'active-row' : ''} data-testid={`job-${j.id}`} data-status={st}>
                  <td>#{j.id.slice(0, 8)}</td>
                  <td>{j.project_name || j.project_id}</td>
                  <td>
                    <span className="tag" title={j.scope}>{scopeLabel(String(j.scope)) ?? j.scope}</span>{typeof j.done_count === 'number' && <span className="muted"> {j.done_count}/{j.total_count}</span>}
                    {j.line_states && Object.keys(j.line_states).length > 0 && (() => {
                      // pc8: «N of M ready» + how many lines are in each state right now
                      const rc = readyCount(j.line_states);
                      const counts: Partial<Record<LineState, number>> = {};
                      for (const v of Object.values(j.line_states)) counts[v] = (counts[v] || 0) + 1;
                      return (
                        <div className="job-line-states" data-testid={`job-states-${j.id}`}>
                          <b>{rc.ready} {tu('s.beed168817')} {rc.total} {tu('s.15465696c6')}{' '}</b>
                          {(Object.keys(counts) as LineState[]).filter((k) => k !== 'ready').map((k) => (
                            <span key={k} className={`line-state-badge st-${k}`}>{lineStateLabels()[k]}: {counts[k]}</span>
                          ))}
                        </div>
                      );
                    })()}
                    {(j.failed_lines?.length ?? 0) > 0 && !jobIsActive(j.status) && (
                      <div className="job-failed-sum" data-testid={`job-failed-sum-${j.id}`}>
                        {tu('s.15465696c6')} {Math.max(0, (j.total_count ?? 0) - j.failed_lines!.length)} {tu('s.beed168817')} {j.total_count ?? '?'}, {j.failed_lines!.length} {tu('s.e3878846e1')} {' '}
                        <button type="button" className="link-btn" onClick={() => setOpenFailed((o) => (o === j.id ? null : j.id))} data-testid={`job-failed-toggle-${j.id}`}>
                          {openFailed === j.id ? tu('s.b9577488f6') : tu('s.232f797464')}
                        </button>
                      </div>
                    )}
                  </td>
                  <td style={{ minWidth: 120 }}>
                    <div className={'progress ' + (st === 'generating' ? 'busy' : '')}><i style={{ width: `${progress}%` }} /></div>
                    <span className="muted">{progress}%</span>
                  </td>
                  <td><Status s={st} /></td>
                  <td className="muted">{eta ?? '—'}</td>
                  <td>
                    {st === 'queued' || st === 'generating' ? (
                      <button className="btn sm danger" type="button" data-testid={`job-cancel-${j.id}`} data-action="cancel-job" onClick={() => void cancelJob(j.id).then(reload)}><IXmark size={12} /> {tu('s.555ad1c0c3')}</button>
                    ) : (
                      <button className="btn sm" type="button" data-testid={`job-retry-${j.id}`} onClick={() => void retryJob(j.id).then(reload)}><IRefresh size={12} /> {tu('s.9e506acb19')}</button>
                    )}
                    {j.error && (
                      <button className="btn sm" type="button" data-testid={`job-error-${j.id}`} onClick={() => setErrorDetail(j.error)}>{tu('s.a72fdfe911')}</button>
                    )}
                    {(j.failed_lines?.length ?? 0) > 0 && !jobIsActive(j.status) && (
                      <button className="btn sm primary" type="button" data-testid={`job-revoice-failed-${j.id}`} onClick={() => void revoiceFailed(j)} title={tu('s.0fae629cce')}>
                        <IRefresh size={12} /> {tu('s.7967c47378')}{j.failed_lines!.length})
                      </button>
                    )}
                  </td>
                </tr>,
                openFailed === j.id && (j.failed_lines?.length ?? 0) > 0 ? (
                  <tr key={j.id + '-failed'} className="job-failed-row" data-testid={`job-failed-list-${j.id}`}>
                    <td colSpan={7}>
                      <ul className="job-failed-list">
                        {j.failed_lines!.map((f) => (
                          <li key={f.line_id}>
                            <span className={'badge ' + (f.kind === 'quality' ? 'warn' : 'err')}>{f.kind === 'quality' ? tu('s.bcaa5fccf6') : tu('s.c394f7f85f')}</span>{' '}
                            <Link to={`/project/${j.project_id}?line=${f.line_id}`} data-testid={`job-failed-line-${f.line_id}`}>{tu('s.800b0c7892')} {f.line_id.slice(0, 8)}</Link>
                            <span className="muted"> — {f.message.split('\n')[0].slice(0, 160)}</span>
                          </li>
                        ))}
                      </ul>
                    </td>
                  </tr>
                ) : null,
              ];
            })}
            {jobs.length === 0 && (
              <tr><td colSpan={7} className="muted">{tu('s.6e1a1d08e3')}</td></tr>
            )}
          </tbody>
        </table>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 8 }}>
          <button
            className="btn sm danger"
            type="button"
            data-testid="queue-cancel-all"
            data-action="cancel-all-jobs"
            onClick={() => void Promise.all(jobs.filter((j) => jobIsActive(j.status)).map((j) => cancelJob(j.id))).then(reload)}
            disabled={!jobs.some((j) => jobIsActive(j.status))}
            title={!jobs.some((j) => jobIsActive(j.status)) ? tu('s.0e250f2c37') : tu('s.4c891fe582')}
          >
            {tu('s.6ba48440ab')}</button>
          <button
            className="btn sm"
            type="button"
            data-testid={state.paused ? 'queue-resume' : 'queue-pause'}
            onClick={() => void onPauseResume()}
            disabled={busy === 'pause'}
          >
            {state.paused ? <><IPlay size={12} /> {tu('s.cfe819e35c')}</> : <><IPause size={12} /> {tu('s.3099888846')}</>}
          </button>
        </div>
        <div className="log-box" data-testid="queue-log">
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
            <b>{tu('s.9b4d3b31c9')}</b>
            <span>
              <select value={level} onChange={(e) => setLevel(e.target.value)} data-testid="log-level">
                <option value="all">{tu('s.31de016361')}</option>
                <option value="INFO">INFO</option>
                <option value="WARN">WARN</option>
                <option value="ERROR">ERROR</option>
              </select>
              <button className="btn sm" type="button" style={{ marginLeft: 8 }} onClick={() => void reload()} data-testid="log-refresh">{tu('s.c2f668e54f')}</button>
            </span>
          </div>
          {visibleLogs.map((l, i) => (
            <div key={i} className={l.level}>{l.time}: [{l.level}] {l.message}</div>
          ))}
          {errorDetail && (
            <div className="error-detail" data-testid="error-detail">
              <b>{tu('s.a72fdfe911')}</b>
              {'\n'}{errorDetail}
              <div><button className="btn sm" type="button" onClick={() => setErrorDetail(null)}>{tu('s.10729118a0')}</button></div>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}

function Status({ s }: { s: string }) {
  const map: Record<string, [string, string]> = {
    generating: [tu('s.f8a6cd0a6f'), 'badge busy'],
    queued: [tu('s.307429dd84'), 'badge'],
    done: [tu('s.398c7d4f7b'), 'badge ok'],
    partial: [tu('s.804e2540c3'), 'badge warn'],
    error: [tu('s.72aecd9ad8'), 'badge'],
    cancelled: [tu('s.5ebee19fe9'), 'badge'],
  };
  const [label, cls] = map[s] ?? [s, 'badge'];
  return <span className={cls} style={s === 'error' ? { color: 'var(--red)', background: 'var(--red-dim)' } : undefined}>{label}</span>;
}
