import { useCallback, useEffect, useState } from 'react';
import { useAppState } from '@/store/AppState';
import {
  deleteRunpodKey, formatRunpodUsd, getRunpodStatus, saveRunpodKey, type RunpodStatus,
} from '@/api/runpod';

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
      setMsg('Ключ сохранён в data/secrets/runpod_key');
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось сохранить ключ');
    }
    setDraftKey('');
    await reload();
  }

  async function dropKey() {
    try {
      await deleteRunpodKey();
      setMsg('Ключ удалён');
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось удалить ключ');
    }
    await reload();
  }

  const key = st?.key;
  return (
    <div className="panel" style={{ marginBottom: 12 }} data-testid="runpod-panel">
      <b>Runpod · Fish Audio Drama 3</b>
      <div className="muted">
        Облачный синтез на Runpod Serverless (GPU 48 ГБ). Платно: GPU-секунды × цена. Ключ берётся из data/secrets/runpod_key
        или переменной RUNPOD_API_KEY и никогда не показывается.
      </div>
      <label style={{ display: 'block', marginTop: 10 }}>Endpoint ID
        <input className="field" data-testid="runpod-endpoint" defaultValue={String(s.runpod_fish_endpoint_id ?? '')}
          key={String(s.runpod_fish_endpoint_id ?? '')} placeholder="например abc123xyz"
          onBlur={(e) => { const v = e.target.value.trim(); if (v !== String(s.runpod_fish_endpoint_id ?? '')) void patchSettings({ runpod_fish_endpoint_id: v }).then(reload); }}
          style={{ width: '100%' }} />
      </label>
      <div className="key-row" style={{ marginTop: 10, display: 'flex', gap: 8, alignItems: 'center' }}>
        <input type="password" autoComplete="off" data-testid="runpod-key-input" className="field"
          placeholder={key?.has_key ? 'Ключ задан — вставьте новый, чтобы заменить' : 'Вставьте ключ Runpod'}
          value={draftKey} onChange={(e) => setDraftKey(e.target.value)} style={{ flex: 1 }} />
        <button className="btn primary sm" type="button" data-testid="runpod-key-save" disabled={!draftKey.trim()} title={draftKey.trim() ? 'Сохранить ключ в data/secrets/runpod_key' : 'Сначала вставьте ключ'} onClick={() => void saveKey()}>Сохранить ключ</button>
        {key?.has_key && key.source === 'file' && (
          <button className="btn sm" type="button" data-testid="runpod-key-delete" data-action="delete-runpod-key" title="Удалить data/secrets/runpod_key" onClick={() => void dropKey()}>Удалить</button>
        )}
      </div>
      <div className="muted" data-testid="runpod-key-status" style={{ marginTop: 4 }}>
        {st == null ? 'Статус ключа: нет данных' : key?.has_key ? `Ключ задан (${key.source === 'env' ? 'переменная RUNPOD_API_KEY' : 'файл'})` : 'Ключ не задан'}
      </div>
      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 10 }}>
        <label>Цена GPU, $/с
          <input className="field" type="number" step="0.00001" min={0} data-testid="runpod-price"
            value={num(s.runpod_fish_gpu_price_usd_per_s, 0.000525)}
            onChange={(e) => void patchSettings({ runpod_fish_gpu_price_usd_per_s: Math.max(0, Number(e.target.value) || 0) })}
            style={{ width: 110, marginLeft: 8 }} />
        </label>
        <label>Лимит на задание, $
          <input className="field" type="number" step="0.1" min={0} data-testid="runpod-job-limit"
            value={num(s.runpod_fish_job_limit_usd, 1)}
            onChange={(e) => void patchSettings({ runpod_fish_job_limit_usd: Math.max(0, Number(e.target.value) || 0) })}
            style={{ width: 90, marginLeft: 8 }} />
        </label>
        <label>Паузы
          <select data-testid="runpod-break-mode" value={String(s.runpod_fish_break_mode ?? 'tag')}
            onChange={(e) => void patchSettings({ runpod_fish_break_mode: e.target.value as 'tag' | 'split' })} style={{ marginLeft: 8 }}>
            <option value="tag">теги [pause] (дешевле)</option>
            <option value="split">точная тишина (длинные паузы — отдельный запрос)</option>
          </select>
        </label>
        <label>Ударения
          <select data-testid="runpod-stress-mode" value={String(s.runpod_fish_stress_mode ?? 'strip')}
            onChange={(e) => void patchSettings({ runpod_fish_stress_mode: e.target.value as 'strip' | 'keep' })} style={{ marginLeft: 8 }}>
            <option value="strip">убирать знаки ударения</option>
            <option value="keep">передавать как акут (о́)</option>
          </select>
        </label>
      </div>
      <div className="muted" style={{ marginTop: 6 }}>
        Жёсткий лимит: реплика не отправляется, если оценка её стоимости выводит задание за лимит; таймаут на Runpod
        урезается до остатка лимита.
      </div>
      <div data-testid="runpod-spend" style={{ marginTop: 10 }}>
        {st == null ? 'Расход Runpod: нет данных' : (
          <>Расход Runpod всего: <b data-testid="runpod-spend-total">{formatRunpodUsd(st.spent_total_usd)}</b>
            {' '}· GPU {Number(st.spent_gpu_s || 0).toFixed(1)} с · запросов {st.requests}
            {st.active_job ? <> · текущее задание {formatRunpodUsd(st.active_job.usd)} из {formatRunpodUsd(st.active_job.limit)}</> : null}
          </>
        )}
      </div>
      {st?.problem && settings.tts_backend === 'runpod_fish' && (
        <div data-testid="runpod-problem" style={{ marginTop: 6, color: 'var(--amber)' }}>{st.problem}</div>
      )}
      {msg && <div className="muted" style={{ marginTop: 6 }}>{msg}</div>}
    </div>
  );
}
