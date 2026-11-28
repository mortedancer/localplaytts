import { useState } from 'react';
import { importSfxCues, type SfxImportReport } from '@/api/timeline';
import type { Scene } from '@/types/models';
import { t as tu } from '@/i18n';

/** pc-run-fixes-7 (maintainer): «Import SFX markup» — a cue sheet JSON onto the timeline. */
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
        <h3 id="sfx-import-title">{tu('s.14f278cd66')}</h3>
        <p className="muted small">{tu('s.d50e91a6ec')}</p>
        <label className="ve-row">{tu('s.ac45994b11')}<input type="file" accept=".json,application/json" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setReport(null); }} data-testid="sfx-import-file" />
        </label>
        <label className="ve-row">{tu('s.83c09a9be6')}<select className="field" value={sceneId} onChange={(e) => setSceneId(e.target.value)} data-testid="sfx-import-scene">
            <option value="">{tu('s.5ca39e5e7a')}</option>
            {scenes.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
        </label>
        <label className="ve-row">{tu('s.de571b4e9d')}<input className="field" value={dir} onChange={(e) => setDir(e.target.value)} placeholder={tu('s.0217f9639b')} data-testid="sfx-import-dir" />
        </label>
        {report && (
          <div className="sfx-import-result" data-testid="sfx-import-result" role="status">
            {tu('s.fe73dd27e4')}{' '}<b>{report.cues}</b> {tu('s.7f3ee3b80c')}{' '}<b>{report.files}</b> {tu('s.150466daa6')}{' '}<b>{report.placeholders}</b>
            {report.replaced > 0 && <> {tu('s.045456cebd')} {report.replaced}</>}
            {report.missing_files.length > 0 && <div className="warn" data-testid="sfx-import-missing">{tu('s.ec59224e28')} {report.missing_files.map((m) => m.cue_id).join(', ')} {tu('s.ed45fad231')}</div>}
            {report.unresolved.length > 0 && <div className="warn" data-testid="sfx-import-unresolved">{tu('s.8832ca47c3')} {report.unresolved.map((u) => u.cue_id).join(', ')} {tu('s.b9ca735e4b')}</div>}
          </div>
        )}
        {err && <div className="err" role="alert">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
          <button type="button" className="btn ghost" onClick={onClose} data-testid="sfx-import-close">{report ? tu('s.398c7d4f7b') : tu('s.0ec753be8d')}</button>
          <button type="button" className="btn primary" disabled={!file || busy} onClick={() => void run()} data-testid="sfx-import-submit">
            {busy ? tu('s.29dba31907') : report ? tu('s.5150baeb67') : tu('s.55fd5f8a6a')}
          </button>
        </div>
      </div>
    </div>
  );
}
