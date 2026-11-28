/**
 * pc-run-fixes-7 D8: «Add scenes to the project». Paste or pick a script with one or more scenes:
 * they are added at the end or after a chosen scene, speakers are matched to the project's
 * characters (their voices stay), and every existing scene, line and take is kept. Replacing the
 * whole script is a separate, explicit choice with a warning of what will be deleted.
 */
import { useMemo, useState } from 'react';
import { importScript, parsePreview, extFmt, type ParsePreviewResult } from '@/api/xai-flow';
import type { ProjectDetail } from '@/types/models';
import { t as tu } from '@/i18n';

export default function AddScenesDialog({ detail, currentSceneId, onClose, onDone }: {
  detail: ProjectDetail;
  currentSceneId?: string;
  onClose: () => void;
  onDone: (msg: string, firstNewSceneId?: string) => void;
}) {
  const [text, setText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<'append' | 'replace'>('append');
  const [after, setAfter] = useState<string>(''); // '' = at the end
  const [preview, setPreview] = useState<ParsePreviewResult | null>(null);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const pid = detail.project.id;
  const voiced = detail.lines.filter((l) => l.audio_path).length;
  const takes = detail.lines.reduce((n, l) => n + Math.max(l.audio_path ? 1 : 0, ((l.params as { takes?: unknown[] } | undefined)?.takes ?? []).length), 0);

  const known = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of detail.characters) {
      m.set(c.name.trim().toLowerCase(), c.name);
      for (const a of (c as { aliases?: string[] }).aliases ?? []) m.set(String(a).trim().toLowerCase(), c.name);
    }
    return m;
  }, [detail.characters]);
  const matched = (preview?.characters ?? []).filter((c) => known.has(c.name.trim().toLowerCase()));
  const fresh = (preview?.characters ?? []).filter((c) => !known.has(c.name.trim().toLowerCase()));
  const input = () => ({ text: file ? undefined : text, file: file || undefined, fmt: extFmt(file?.name) || 'txt' });

  async function check() {
    setBusy(true); setErr(null);
    try { setPreview(await parsePreview({ ...input(), projectId: pid })); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  }

  async function apply() {
    setBusy(true); setErr(null);
    try {
      if (mode === 'append') {
        const r = await importScript(pid, input(), { mode: 'append', afterSceneId: after || null });
        const a = r.appended;
        onDone(a ? tu('t.e2667e285b', { p0: a.scenes_added.length, p1: a.lines_added, p2: a.characters_matched.length ? tu('t.99b7404ee4', { p0: a.characters_matched.join(', ') }) : '', p3: a.characters_added.length ? tu('t.6754e2d72a', { p0: a.characters_added.join(', ') }) : '' }) : tu('s.fc2479b054'), a?.scenes_added[0]);
      } else {
        await importScript(pid, input(), { mode: 'replace', confirmReplace: true });
        onDone(tu('s.87f62ddca8'));
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  const hasInput = !!file || text.trim().length > 0;
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal add-scenes" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} data-testid="add-scenes">
        <h3>{tu('s.8b0b198bad')}</h3>
        <textarea className="field" rows={6} placeholder={tu('s.a08763dd10')} value={text} disabled={!!file}
          onChange={(e) => { setText(e.target.value); setPreview(null); }} data-testid="add-scenes-text" />
        <label className="row small" style={{ gap: 6 }}>{tu('s.88dab4fefd')}<input type="file" accept=".txt,.md,.docx,.json,.srt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); }} data-testid="add-scenes-file" />
        </label>
        <div className="add-scenes-modes">
          <label><input type="radio" name="addmode" checked={mode === 'append'} onChange={() => setMode('append')} data-testid="add-scenes-mode-append" /> {tu('s.031fd6b95b')}</label>
          <label><input type="radio" name="addmode" checked={mode === 'replace'} onChange={() => { setMode('replace'); setSure(false); }} data-testid="add-scenes-mode-replace" /> {tu('s.0dae865985')}</label>
        </div>
        {mode === 'append' ? (
          <label className="ve-row">{tu('s.25d37afc18')}<select className="field" value={after} onChange={(e) => setAfter(e.target.value)} data-testid="add-scenes-after">
              <option value="">{tu('s.62e3957d96')}</option>
              {detail.scenes.map((s) => <option key={s.id} value={s.id}>{tu('s.fd71254ba2')}{s.title}»{s.id === currentSceneId ? tu('s.355edf5398') : ''}</option>)}
            </select>
          </label>
        ) : (
          <div className="add-scenes-warn" role="alert" data-testid="add-scenes-replace-warn">
            {tu('s.f17b823abb')} {detail.scenes.length} {tu('s.51ff0e8596')} {detail.lines.length} {tu('s.5f40a8cc80')} {voiced ? tu('t.54f78a775e', { p0: takes, p1: voiced }) : ''}{tu('s.ada3ae0727')}<label className="row" style={{ gap: 6, marginTop: 6 }}>
              <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} data-testid="add-scenes-replace-sure" /> {tu('s.d411c7a2f0')}</label>
          </div>
        )}
        {preview && (
          <div className="add-scenes-preview" data-testid="add-scenes-preview">
            {tu('s.21a36734fc')} {preview.scenes.length} {tu('s.c8caa0337b')} {preview.lines.length}
            {matched.length > 0 && <div data-testid="add-scenes-matched">{tu('s.826a39de45')} {matched.map((c) => known.get(c.name.trim().toLowerCase())).join(', ')}</div>}
            {fresh.length > 0 && <div data-testid="add-scenes-new">{tu('s.fdfedfc669')} {fresh.map((c) => c.name).join(', ')}</div>}
            {preview.scenes.length === 0 && <div className="err">{tu('s.4fa2ec869f')}</div>}
          </div>
        )}
        {err && <div className="err" role="alert">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
          <button type="button" className="btn ghost" onClick={onClose}>{tu('s.0ec753be8d')}</button>
          <button type="button" className="btn" disabled={!hasInput || busy} onClick={() => void check()} data-testid="add-scenes-check">{tu('s.52dec92eda')}</button>
          <button type="button" className={'btn ' + (mode === 'replace' ? 'danger' : 'primary')}
            disabled={!hasInput || busy || (mode === 'replace' && !sure) || (mode === 'append' && preview != null && preview.scenes.length === 0)}
            onClick={() => void apply()} data-testid="add-scenes-apply">
            {mode === 'append' ? tu('s.1c0648ab14') : tu('s.20b2c51663')}
          </button>
        </div>
      </div>
    </div>
  );
}
