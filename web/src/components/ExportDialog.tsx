import { useEffect, useState } from 'react';
import { api } from '@/api/client';
import { getTempo, setTempo, type TempoState } from '@/api/tempo';
import TempoSelect from './TempoSelect';
import { formatClock } from '@/lib/format';
import { t as tu } from '@/i18n';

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

function safeFilename(name: string, fallback = tu('s.67976486f0')): string {
  const cleaned = name.replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim();
  return cleaned || fallback;
}

function humanError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  if (/failed to fetch|networkerror|load failed/i.test(raw)) {
    return tu('s.4d2400e237');
  }
  if (/\b404\b/.test(raw)) return tu('s.00b8b25c10');
  if (/\b507\b/.test(raw) || /memory|vram|oom/i.test(raw)) {
    return tu('s.3df16a221b');
  }
  if (/ffmpeg/i.test(raw)) return raw.slice(0, 280);
  if (raw.trim()) return raw.slice(0, 280);
  return tu('s.1a724797f4');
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
  const [name, setName] = useState(projectName || tu('s.67976486f0'));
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
      setName(d.project.name || projectName || tu('s.67976486f0'));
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
        setProgress(tu('s.6c316ac0f8'));
        const blob = await api.exportZip(projectId, { include_audio: includeAudio, include_xai_log: includeLog });
        setProgress(tu('s.99c1c73477'));
        await downloadBlob(blob, `${base}.zip`);
        setProgress(null);
        setMsg(tu('s.86b942934f'));
      } else if (kind === 'marked') {
        setProgress(tu('s.6a999778d1'));
        await downloadText(await api.exportMarkedText(projectId), `${base}_marked.txt`, 'text/plain');
        setProgress(null);
        setMsg(tu('s.bd537c94e2'));
      } else if (kind === 'csv' || kind === 'json' || kind === 'srt') {
        setProgress(tu('s.e37a63bd91'));
        const text = await api.exportTimecodes(projectId, kind);
        await downloadText(text, `${base}_timecodes.${kind}`, 'text/plain');
        setProgress(null);
        setMsg(tu('s.22a8d229da'));
      } else if (kind === 'lines') {
        setProgress(tu('s.4fb9fb9887'));
        await api.exportAudio(projectId, 'per-line');
        setProgress(null);
        setMsg(tu('s.56f39187f1'));
      } else if (kind === 'mix' || kind === 'render') {
        setProgress(tu('s.d0a1f6823d'));
        const blob = await api.renderMix(projectId);
        const filename = `${base}_mix.${fmt}`;
        setProgress(tu('s.91c9e5f695'));
        await downloadBlob(blob, filename);
        setProgress(null);
        setMsg(tu('t.ec59e379ec', { p0: filename }));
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
        <h2>{tu('s.dd5016c829')}</h2>
        <div className="muted">{tu('s.2bf364fab8')}</div>
        {tempo && (
          <div className="tempo-row" style={{ marginTop: 12 }} data-testid="export-tempo">
            <TempoSelect label={tu('s.2f227c5876')} value={tempo.project_set ?? 1} testId="export-tempo-project"
              onChange={(t) => void setTempo(projectId, 'project', t).then(setTempoState)} />
            {tempo.timing && (
              <span className="muted" data-testid="export-tempo-timing">
                {formatClock(tempo.timing.duration_1x, 1)} → {formatClock(tempo.timing.duration_tempo, 1)}
                {(Object.keys(tempo.scenes).length || Object.keys(tempo.lines).length) ? tu('t.e59916e6ef', { p0: Object.keys(tempo.scenes).length, p1: Object.keys(tempo.lines).length }) : ''}
              </span>
            )}
          </div>
        )}
        <label style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <input type="checkbox" checked={includeAudio} onChange={(e) => setIncludeAudio(e.target.checked)} />
          {tu('s.03c465a5a6')}</label>
        <label style={{ display: 'flex', gap: 8, marginTop: 6 }}>
          <input type="checkbox" checked={includeLog} onChange={(e) => setIncludeLog(e.target.checked)} />
          {tu('s.2baf7982b6')}</label>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 16 }}>
          {/* pc-run-fixes-6 (review #9): the mix is the main result, so it comes first and is primary */}
          <button className="btn primary sm" data-testid="export-mix" disabled={busy} onClick={() => void run('render')}>{tu('s.4fd9ca492f')}</button>
          <button className="btn sm" data-testid="export-zip" disabled={busy} onClick={() => void run('zip')}>{tu('s.6238423961')}</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('marked')}>{tu('s.32fa461e81')}</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('csv')}>CSV</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('json')}>JSON</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('srt')}>SRT</button>
          <button className="btn sm" disabled={busy} onClick={() => void run('lines')}>{tu('s.b4f0be1bc5')}</button>
        </div>
        {progress && <div className="muted" data-testid="export-progress" style={{ marginTop: 10 }}>{progress}</div>}
        {msg && <div className={msg.startsWith(tu('s.7c3f2ca256')) ? 'err' : 'muted'} data-testid="export-msg" style={{ marginTop: 10 }}>{msg}</div>}
        <div style={{ marginTop: 16, textAlign: 'right' }}>
          <button className="btn sm" onClick={onClose} disabled={busy && !msg}>{tu('s.4ae50d3073')}</button>
        </div>
      </div>
    </div>
  );
}
