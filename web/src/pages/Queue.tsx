import { useCallback, useEffect, useMemo, useState } from 'react';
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
import type { QueueLogEntry } from '@/types/models';
import { AppShell, DefaultActions, EngineSideFooter } from '@/components/Chrome';
import { IClock, IPlay, ICheck, IChip, IXmark, IRefresh, IPause } from '@/components/Icons';
import { useAppState } from '@/store/AppState';
import { formatRunpodUsd, getRunpodStatus, type RunpodStatus } from '@/api/runpod';

function jobProgressPct(j: EnrichedJob): number {
  const raw = Number(j.progress ?? 0);
  return raw <= 1 ? Math.round(raw * 100) : Math.round(raw);
}

export default function Queue() {
  const { status } = useAppState();
  const [jobs, setJobs] = useState<EnrichedJob[]>([]);
  const [logs, setLogs] = useState<QueueLogEntry[]>([]);
  const [state, setState] = useState<QueueState>({ paused: false, active: 0, queued: 0 });
  const [level, setLevel] = useState('all');
  const [errorDetail, setErrorDetail] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [runpod, setRunpod] = useState<RunpodStatus | null>(null);

  const vramUsed = status?.vram_used_gb ?? 0;
  const vramTotal = status?.vram_total_gb ?? 0;
  const gpu = status?.gpu_available ? (status.gpu_name || status.gpu_label || 'нет данных') : (status?.gpu_label || 'нет данных');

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
      time: String(l.time ?? '').slice(11, 19) || String(l.time ?? ''),
      level: (l.level as QueueLogEntry['level']) || 'INFO',
      message: String(l.message ?? ''),
    }));
    for (const j of rows) {
      if (j.error) synthesized.push({ time: (j.finished_at || '').slice(11, 19) || '—', level: 'ERROR', message: `${j.id}: ${j.error}` });
      else if (j.message) synthesized.push({ time: (j.finished_at || j.started_at || '').slice(11, 19) || '—', level: 'INFO', message: `${j.id}: ${j.message}` });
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
          <div>Воркеры: 1</div>
          <div>{state.paused ? 'Очередь на паузе' : 'Очередь работает'}</div>
        </div>
      }
    >
      <div className="page" data-testid="queue-page">
        <h1 style={{ marginBottom: 14 }}>Очередь генерации</h1>
        <div className="kpi-row">
          <div className="kpi" data-testid="kpi-active"><div className="muted"><IPlay size={13} /> Активных:</div><div className="n">{state.active}</div></div>
          <div className="kpi" data-testid="kpi-queued"><div className="muted"><IClock size={13} /> В очереди:</div><div className="n">{state.queued}</div></div>
          <div className="kpi" data-testid="kpi-done"><div className="muted"><ICheck size={13} /> Завершено сегодня:</div><div className="n ok">{doneToday}</div></div>
          <div className="kpi">
            <div className="muted"><IChip size={13} /> VRAM {vramTotal > 0 ? `${vramUsed.toFixed(1)}/${vramTotal.toFixed(1)} ГБ` : 'нет данных'}</div>
            <div className={'progress ' + (pct > 0 ? 'busy' : '')} style={{ marginTop: 8 }}><i style={{ width: `${Math.min(100, pct)}%` }} /></div>
            <div className="muted">{vramTotal > 0 ? `${pct.toFixed(1)}%` : gpu}</div>
          </div>
          {runpod && (
            <div className="kpi" data-testid="kpi-runpod" title="GPU-секунды из ответов Runpod × цена из настроек (+ холодный старт и простой воркера)">
              <div className="muted">Runpod, расход:</div>
              <div className="n" data-testid="kpi-runpod-total">{formatRunpodUsd(runpod.spent_total_usd)}</div>
              <div className="muted">
                {runpod.active_job
                  ? `задание ${formatRunpodUsd(runpod.active_job.usd)} из ${formatRunpodUsd(runpod.active_job.limit)}`
                  : `GPU ${Number(runpod.spent_gpu_s || 0).toFixed(0)} с · ${runpod.requests} запр.`}
              </div>
            </div>
          )}
        </div>
        <table className="job-table" data-testid="job-table">
          <thead>
            <tr>
              <th>ID</th><th>Проект</th><th>Область</th><th>Прогресс</th><th>Статус</th><th>ETA</th><th>Действия</th>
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
              return (
                <tr key={j.id} className={st === 'generating' ? 'active-row' : ''} data-testid={`job-${j.id}`} data-status={st}>
                  <td>#{j.id.slice(0, 8)}</td>
                  <td>{j.project_name || j.project_id}</td>
                  <td><span className="tag">{j.scope}</span>{typeof j.done_count === 'number' && <span className="muted"> {j.done_count}/{j.total_count}</span>}</td>
                  <td style={{ minWidth: 120 }}>
                    <div className={'progress ' + (st === 'generating' ? 'busy' : '')}><i style={{ width: `${progress}%` }} /></div>
                    <span className="muted">{progress}%</span>
                  </td>
                  <td><Status s={st} /></td>
                  <td className="muted">{eta ?? '—'}</td>
                  <td>
                    {st === 'queued' || st === 'generating' ? (
                      <button className="btn sm danger" type="button" data-testid={`job-cancel-${j.id}`} data-action="cancel-job" onClick={() => void cancelJob(j.id).then(reload)}><IXmark size={12} /> Отменить</button>
                    ) : (
                      <button className="btn sm" type="button" data-testid={`job-retry-${j.id}`} onClick={() => void retryJob(j.id).then(reload)}><IRefresh size={12} /> Повторить</button>
                    )}
                    {j.error && (
                      <button className="btn sm" type="button" data-testid={`job-error-${j.id}`} onClick={() => setErrorDetail(j.error)}>Детали ошибки</button>
                    )}
                  </td>
                </tr>
              );
            })}
            {jobs.length === 0 && (
              <tr><td colSpan={7} className="muted">Очередь пуста</td></tr>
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
            title={!jobs.some((j) => jobIsActive(j.status)) ? 'нет активных задач' : 'Отменить все активные задачи'}
          >
            Отменить все
          </button>
          <button
            className="btn sm"
            type="button"
            data-testid={state.paused ? 'queue-resume' : 'queue-pause'}
            onClick={() => void onPauseResume()}
            disabled={busy === 'pause'}
          >
            {state.paused ? <><IPlay size={12} /> Продолжить очередь</> : <><IPause size={12} /> Приостановить очередь</>}
          </button>
        </div>
        <div className="log-box" data-testid="queue-log">
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
            <b>Журнал очереди</b>
            <span>
              <select value={level} onChange={(e) => setLevel(e.target.value)} data-testid="log-level">
                <option value="all">Все уровни</option>
                <option value="INFO">INFO</option>
                <option value="WARN">WARN</option>
                <option value="ERROR">ERROR</option>
              </select>
              <button className="btn sm" type="button" style={{ marginLeft: 8 }} onClick={() => void reload()} data-testid="log-refresh">Обновить</button>
            </span>
          </div>
          {visibleLogs.map((l, i) => (
            <div key={i} className={l.level}>{l.time}: [{l.level}] {l.message}</div>
          ))}
          {errorDetail && (
            <div className="error-detail" data-testid="error-detail">
              <b>Детали ошибки</b>
              {'\n'}{errorDetail}
              <div><button className="btn sm" type="button" onClick={() => setErrorDetail(null)}>Скрыть</button></div>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}

function Status({ s }: { s: string }) {
  const map: Record<string, [string, string]> = {
    generating: ['Генерация', 'badge busy'],
    queued: ['В очереди', 'badge'],
    done: ['Готово', 'badge ok'],
    error: ['Ошибка', 'badge'],
    cancelled: ['Отменено', 'badge'],
  };
  const [label, cls] = map[s] ?? [s, 'badge'];
  return <span className={cls} style={s === 'error' ? { color: 'var(--red)', background: 'var(--red-dim)' } : undefined}>{label}</span>;
}
