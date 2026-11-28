import { useEffect, useState } from 'react';
import { api } from '@/api/client';
import { getTempo, setTempo, type TempoState } from '@/api/tempo';
import TempoSelect from './TempoSelect';
import { formatClock } from '@/lib/format';

async function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

async function downloadText(text: string, name: string, type: string) {
  await downloadBlob(new Blob([text], { type }), name);
}

function safeFilename(name: string, fallback = 'проект'): string {
  const cleaned = name.replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim();
  return cleaned || fallback;
}

function humanError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  if (/failed to fetch|networkerror|load failed/i.test(raw)) {
    return 'Не удалось связаться с сервером. Проверьте, что API запущен, и попробуйте ещё раз.';
  }
  if (/\b404\b/.test(raw)) return 'Файл микса не найден. Сначала сгенерируйте реплики или соберите микс.';
  if (/\b507\b/.test(raw) || /память|vram|oom/i.test(raw)) {
    return 'Не хватило памяти GPU. Нажмите «Освободить память GPU» и повторите.';
  }
  if (/ffmpeg/i.test(raw)) return 'Не удалось обработать микс (ffmpeg). Подробности: ' + raw.slice(0, 280);
  if (raw.trim()) return 'Не удалось выполнить экспорт: ' + raw.slice(0, 280);
  return 'Не удалось выполнить экспорт.';
}

export default function ExportDialog({
  projectId,
  open,
  onClose,
  projectName,
}: {
  projectId: string;
  open: boolean;
  onClose: () => void;
  projectName?: string;
}) {
  const [includeAudio, setIncludeAudio] = useState(true);
  // pc-run-fixes-6 (review #9): the xAI log is a debugging aid — off unless asked for
  const [includeLog, setIncludeLog] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<string | null>(null);
  const [name, setName] = useState(projectName || 'проект');
  const [fmt, setFmt] = useState('wav');
  const [tempo, setTempoState] = useState<TempoState | null>(null);

  useEffect(() => {
    if (!open) return;
    setMsg(null);
    setProgress(null);
    if (projectName) setName(projectName);
    let cancelled = false;
    api.getProject(projectId).then((d) => {
      if (cancelled) return;
      setName(d.project.name || projectName || 'проект');
      const f = String(d.mix?.format || 'wav').toLowerCase();
      setFmt(f === 'flac' || f === 'mp3' || f === 'wav' ? f : 'wav');
    }).catch(() => { /* keep current name */ });
    getTempo(projectId).then((t) => { if (!cancelled) setTempoState(t); }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [open, projectId, projectName]);

  if (!open) return null;

  const base = safeFilename(name);

  async function run(kind: string) {
    setBusy(true);
    setMsg(null);
    setProgress(null);
    try {
      if (kind === 'zip') {
        setProgress('Собираю ZIP проекта…');
        const blob = await api.exportZip(projectId, { include_audio: includeAudio, include_xai_log: includeLog });
        setProgress('Скачиваю архив…');
        await downloadBlob(blob, `${base}.zip`);
        setProgress(null);
        setMsg('Архив скачан.');
      } else if (kind === 'marked') {
        setProgress('Готовлю размеченный текст…');
        await downloadText(await api.exportMarkedText(projectId), `${base}_marked.txt`, 'text/plain');
        setProgress(null);
        setMsg('Текст скачан.');
      } else if (kind === 'csv' || kind === 'json' || kind === 'srt') {
        setProgress('Готовлю таймкоды…');
        const text = await api.exportTimecodes(projectId, kind);
        await downloadText(text, `${base}_timecodes.${kind}`, 'text/plain');
        setProgress(null);
        setMsg('Таймкоды скачаны.');
      } else if (kind === 'lines') {
        setProgress('Собираю WAV по репликам…');
        await api.exportAudio(projectId, 'per-line');
        setProgress(null);
        setMsg('Порепликовые WAV записаны в каталог проекта.');
      } else if (kind === 'mix' || kind === 'render') {
        setProgress('Собираю микс (рендер)…');
        const blob = await api.renderMix(projectId);
        const filename = `${base}_mix.${fmt}`;
        setProgress('Скачиваю микс…');
        await downloadBlob(blob, filename);
        setProgress(null);
        setMsg(`Микс сохранён как ${filename}.`);
      }
    } catch (e) {
      setProgress(null);
      setMsg(humanError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop audio-export-backdrop" data-screen="export" data-testid="export-dialog" onClick={onClose}>
      <div className="modal audio-export-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
        <h2>Экспорт</h2>
        <div className="muted">Ключ xAI в архив никогда не попадает.</div>
        {tempo && (
          <div className="tempo-row" style={{ marginTop: 12 }} data-testid="export-tempo">
            <TempoSelect label="Темп экспорта проекта" value={tempo.project_set ?? 1} testId="export-tempo-project"
              onChange={(t) => void setTempo(projectId, 'project', t).then(setTempoState)} />
            {tempo.timing && (
              <span className="muted" data-testid="export-tempo-timing">
                {formatClock(tempo.timing.duration_1x, 1)} → {formatClock(tempo.timing.duration_tempo, 1)}
                {(Object.keys(tempo.scenes).length || Object.keys(tempo.lines).length) ? ` · свой темп: сцен ${Object.keys(tempo.scenes).length}, реплик ${Object.keys(tempo.lines).length}` : ''}
              </span>
            )}
          </div>
        )}
        <label style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <input type="checkbox" checked={includeAudio} onChange={(e) => setIncludeAudio(e.target.checked)} />
          Включить аудио в ZIP
        </label>
        <label style={{ display: 'flex', gap: 8, marginTop: 6 }}>
          <input type="checkbox" checked={includeLog} onChange={(e) => setIncludeLog(e.target.checked)} />
          Положить служебный журнал разметки (xAI) — для отладки
        </label>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 16 }}>
          {/* pc-run-fixes-6 (review #9): the mix is the main result, so it comes first and is primary */}
          <button className="btn primary sm" data-testid="export-mix" disabled={busy} onClick={() => void run('render')}>Микс (готовый звук)</button>
          <button className="btn sm" data-testid="export-zip" disabled={busy} onClick={() => void run('zip')}>ZIP проекта</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('marked')}>Размеченный текст</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('csv')}>CSV</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('json')}>JSON</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('srt')}>SRT</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('lines')}>WAV по репликам</button>
        </div>
        {progress && <div className="muted" data-testid="export-progress" style={{ marginTop: 10 }}>{progress}</div>}
        {msg && <div className={msg.startsWith('Не удалось') ? 'err' : 'muted'} data-testid="export-msg" style={{ marginTop: 10 }}>{msg}</div>}
        <div style={{ marginTop: 16, textAlign: 'right' }}>
          <button className="btn sm" onClick={onClose} disabled={busy && !msg}>Закрыть</button>
        </div>
      </div>
    </div>
  );
}
