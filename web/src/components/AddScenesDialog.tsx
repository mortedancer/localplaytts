/**
 * pc-run-fixes-7 D8: «Добавить сцены в проект». Paste or pick a script with one or more scenes:
 * they are added at the end or after a chosen scene, speakers are matched to the project's
 * characters (their voices stay), and every existing scene, line and take is kept. Replacing the
 * whole script is a separate, explicit choice with a warning of what will be deleted.
 */
import { useMemo, useState } from 'react';
import { importScript, parsePreview, extFmt, type ParsePreviewResult } from '@/api/xai-flow';
import type { ProjectDetail } from '@/types/models';

export default function AddScenesDialog({ detail, currentSceneId, onClose, onDone }: {
  detail: ProjectDetail;
  currentSceneId?: string;
  onClose: () => void;
  onDone: (msg: string, firstNewSceneId?: string) => void;
}) {
  const [text, setText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<'append' | 'replace'>('append');
  const [after, setAfter] = useState<string>(''); // '' = в конец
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
        onDone(a ? `Добавлено сцен: ${a.scenes_added.length}, реплик: ${a.lines_added}${a.characters_matched.length ? `; свои персонажи: ${a.characters_matched.join(', ')}` : ''}${a.characters_added.length ? `; новые: ${a.characters_added.join(', ')}` : ''}. Прежние сцены и дубли не тронуты.` : 'Сцены добавлены', a?.scenes_added[0]);
      } else {
        await importScript(pid, input(), { mode: 'replace', confirmReplace: true });
        onDone('Сценарий заменён');
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  const hasInput = !!file || text.trim().length > 0;
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal add-scenes" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} data-testid="add-scenes">
        <h3>Добавить сцены в проект</h3>
        <textarea className="field" rows={6} placeholder={'Сцена 2\nКИРА: …\nФЁДОР: …'} value={text} disabled={!!file}
          onChange={(e) => { setText(e.target.value); setPreview(null); }} data-testid="add-scenes-text" />
        <label className="row small" style={{ gap: 6 }}>или файл
          <input type="file" accept=".txt,.md,.docx,.json,.srt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); }} data-testid="add-scenes-file" />
        </label>
        <div className="add-scenes-modes">
          <label><input type="radio" name="addmode" checked={mode === 'append'} onChange={() => setMode('append')} data-testid="add-scenes-mode-append" /> Добавить к имеющимся</label>
          <label><input type="radio" name="addmode" checked={mode === 'replace'} onChange={() => { setMode('replace'); setSure(false); }} data-testid="add-scenes-mode-replace" /> Заменить весь сценарий</label>
        </div>
        {mode === 'append' ? (
          <label className="ve-row">Куда
            <select className="field" value={after} onChange={(e) => setAfter(e.target.value)} data-testid="add-scenes-after">
              <option value="">В конец проекта</option>
              {detail.scenes.map((s) => <option key={s.id} value={s.id}>После «{s.title}»{s.id === currentSceneId ? ' (текущая)' : ''}</option>)}
            </select>
          </label>
        ) : (
          <div className="add-scenes-warn" role="alert" data-testid="add-scenes-replace-warn">
            Замена удалит все {detail.scenes.length} сцен, {detail.lines.length} реплик{voiced ? ` и ${takes} дублей (озвучено ${voiced})` : ''}, а также персонажей с их голосами. Вернуть их будет нельзя.
            <label className="row" style={{ gap: 6, marginTop: 6 }}>
              <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} data-testid="add-scenes-replace-sure" /> Понимаю, заменить всё
            </label>
          </div>
        )}
        {preview && (
          <div className="add-scenes-preview" data-testid="add-scenes-preview">
            Сцен: {preview.scenes.length} · реплик: {preview.lines.length}
            {matched.length > 0 && <div data-testid="add-scenes-matched">Свои персонажи (голоса сохранятся): {matched.map((c) => known.get(c.name.trim().toLowerCase())).join(', ')}</div>}
            {fresh.length > 0 && <div data-testid="add-scenes-new">Новые персонажи: {fresh.map((c) => c.name).join(', ')}</div>}
            {preview.scenes.length === 0 && <div className="err">В тексте не найдено ни одной сцены (нужен заголовок «Сцена …»).</div>}
          </div>
        )}
        {err && <div className="err" role="alert">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
          <button type="button" className="btn ghost" onClick={onClose}>Отмена</button>
          <button type="button" className="btn" disabled={!hasInput || busy} onClick={() => void check()} data-testid="add-scenes-check">Проверить</button>
          <button type="button" className={'btn ' + (mode === 'replace' ? 'danger' : 'primary')}
            disabled={!hasInput || busy || (mode === 'replace' && !sure) || (mode === 'append' && preview != null && preview.scenes.length === 0)}
            onClick={() => void apply()} data-testid="add-scenes-apply">
            {mode === 'append' ? 'Добавить сцены' : 'Заменить сценарий'}
          </button>
        </div>
      </div>
    </div>
  );
}
