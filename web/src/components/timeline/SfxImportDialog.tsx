import { useState } from 'react';
import { importSfxCues, type SfxImportReport } from '@/api/timeline';
import type { Scene } from '@/types/models';

/** pc-run-fixes-7 (maintainer): «Импорт SFX-разметки» — a cue sheet JSON onto the timeline. */
export default function SfxImportDialog({
  projectId, scenes, defaultSceneId, onClose, onDone,
}: {
  projectId: string;
  scenes: Scene[];
  defaultSceneId?: string | null;
  onClose: () => void;
  onDone: (r: SfxImportReport) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [sceneId, setSceneId] = useState<string>(defaultSceneId ?? '');
  const [dir, setDir] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [report, setReport] = useState<SfxImportReport | null>(null);

  async function run() {
    if (!file) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await importSfxCues(projectId, file, sceneId || undefined, dir.trim() || undefined);
      setReport(r);
      onDone(r);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal sfx-import" role="dialog" aria-modal="true" aria-labelledby="sfx-import-title" onClick={(e) => e.stopPropagation()} data-testid="sfx-import">
        <h3 id="sfx-import-title">Импорт SFX-разметки</h3>
        <p className="muted small">JSON со списком меток (cues): атмосферы и точечные звуки, привязанные к репликам. Метки без файла станут подписанными заглушками — файл можно подставить позже.</p>
        <label className="ve-row">Файл разметки
          <input type="file" accept=".json,application/json" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setReport(null); }} data-testid="sfx-import-file" />
        </label>
        <label className="ve-row">Сцена
          <select className="field" value={sceneId} onChange={(e) => setSceneId(e.target.value)} data-testid="sfx-import-scene">
            <option value="">Определить по репликам</option>
            {scenes.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
        </label>
        <label className="ve-row">Папка со звуками (необязательно)
          <input className="field" value={dir} onChange={(e) => setDir(e.target.value)} placeholder="если файлы лежат не там, где указано в разметке" data-testid="sfx-import-dir" />
        </label>
        {report && (
          <div className="sfx-import-result" data-testid="sfx-import-result" role="status">
            Меток: <b>{report.cues}</b> · с файлом: <b>{report.files}</b> · заглушек: <b>{report.placeholders}</b>
            {report.replaced > 0 && <> · обновлено: {report.replaced}</>}
            {report.missing_files.length > 0 && <div className="warn" data-testid="sfx-import-missing">Нет файла для: {report.missing_files.map((m) => m.cue_id).join(', ')} — стоят заглушки.</div>}
            {report.unresolved.length > 0 && <div className="warn" data-testid="sfx-import-unresolved">Не найдена реплика для: {report.unresolved.map((u) => u.cue_id).join(', ')} — метка стоит от начала сцены.</div>}
          </div>
        )}
        {err && <div className="err" role="alert">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
          <button type="button" className="btn ghost" onClick={onClose} data-testid="sfx-import-close">{report ? 'Готово' : 'Отмена'}</button>
          <button type="button" className="btn primary" disabled={!file || busy} onClick={() => void run()} data-testid="sfx-import-submit">
            {busy ? 'Импорт…' : report ? 'Импортировать заново' : 'Импортировать'}
          </button>
        </div>
      </div>
    </div>
  );
}
