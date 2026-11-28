/** pc-run-fixes-7: «Голоса» — two libraries (this project / shared). Every voice is a card with
 *  «Открыть / Редактировать / Дублировать / Удалить»; built-in voices are read-only (duplicate only). */
import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import type { Project } from '@/types/models';
import {
  deleteEditorVoice,
  deleteVoiceAvatar,
  duplicateEditorVoice,
  importEditorVoice,
  listEditorVoices,
  ORIGIN_LABEL,
  uploadVoiceAvatar,
  voiceAvatarUrl,
  type VoiceCard,
  type VoiceLibraries,
} from '@/api/voiceEditor';
import { Avatar } from '@/components/Avatar';
import { lastProjectId } from '@/lib/last-project';
import { createVoiceFromDraft, deleteDrafts, listBatches, listDrafts, type Batch, type Draft } from '@/api/voiceEditor';
import { BatchPanel, BatchProgress, DraftStrip } from './VoiceWorkshop';

const GENDER: Record<string, string> = { female: 'женский', male: 'мужской', other: '' };

export default function VoiceCards({ projects }: { projects: Project[] }) {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [projectId, setProjectId] = useState<string>(() => sp.get('project') || lastProjectId() || '');
  const [lib, setLib] = useState<VoiceLibraries | null>(null);
  const [tab, setTab] = useState<'project' | 'shared' | 'drafts'>('shared');
  const [showBatch, setShowBatch] = useState(false);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [batchFilter, setBatchFilter] = useState('all');
  const [voiceFilter, setVoiceFilter] = useState('all');
  const [q, setQ] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId && projects[0]) setProjectId(projects[0].id);
  }, [projects, projectId]);

  async function reload() {
    try {
      setLib(await listEditorVoices(projectId || null));
      setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'библиотека не загрузилась');
    }
  }
  useEffect(() => { void reload(); }, [projectId]);

  async function reloadDrafts() {
    try {
      const [b, d] = await Promise.all([listBatches(), listDrafts()]);
      setBatches(b);
      setDrafts(d);
    } catch {
      /* keep */
    }
  }
  useEffect(() => { void reloadDrafts(); }, []);
  const runningBatches = batches.filter((b) => ['queued', 'running'].includes(b.status));
  useEffect(() => {
    if (!runningBatches.length) return;
    const t = window.setTimeout(() => void reloadDrafts(), 800);
    return () => window.clearTimeout(t);
  }, [batches]);
  const shownDrafts = drafts.filter((d) => (batchFilter === 'all' || d.batch_id === batchFilter) && (voiceFilter === 'all' || (d.voice_id || '') === (voiceFilter === '__none__' ? '' : voiceFilter)));
  const draftVoices = Array.from(new Map(drafts.map((d) => [d.voice_id || '__none__', d.voice_name])).entries());

  async function saveDraft(d: Draft) {
    try {
      const v = await createVoiceFromDraft({ ...d.params, name: `${d.voice_name} · seed ${d.seed}`, seed: d.seed } as never, d.id, 'shared', null);
      setMsg(`Вариант сохранён как голос «${v.name}»`);
      await Promise.all([reload(), reloadDrafts()]);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось сохранить вариант');
    }
  }
  async function delDraft(d: Draft) {
    if (!window.confirm(`Удалить вариант seed ${d.seed}? Файл удалится навсегда.`)) return;
    await deleteDrafts({ ids: [d.id] });
    void reloadDrafts();
  }

  const cards = useMemo(() => {
    const list = (tab === 'project' ? lib?.project : lib?.shared) || [];
    const s = q.trim().toLowerCase();
    return s ? list.filter((c) => `${c.name} ${c.params.description || ''} ${c.tags.join(' ')}`.toLowerCase().includes(s)) : list;
  }, [lib, tab, q]);

  const editHref = (c: VoiceCard) => `/voices/edit/${encodeURIComponent(c.id)}${projectId ? `?project=${projectId}` : ''}`;

  async function duplicate(c: VoiceCard) {
    try {
      const v = await duplicateEditorVoice(c.id, { scope: tab === 'project' && projectId ? 'project' : 'shared', project_id: projectId || null });
      setMsg(`Копия «${v.name}» создана`);
      nav(`/voices/edit/${encodeURIComponent(v.id)}${projectId ? `?project=${projectId}` : ''}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось дублировать');
    }
  }

  async function remove(c: VoiceCard) {
    const who = (c.assigned || []).map((a) => a.character_name).join(', ');
    if (!window.confirm(`Удалить голос «${c.name}»?${who ? ` Он назначен: ${who} — их озвучка не изменится.` : ''}`)) return;
    try {
      await deleteEditorVoice(c.id);
      setMsg(`Голос «${c.name}» удалён`);
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось удалить');
    }
  }

  async function onAvatar(c: VoiceCard, f: File | null) {
    if (!f) return;
    try {
      await uploadVoiceAvatar(c.id, f);
      setMsg(`Фото для «${c.name}» сохранено`);
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось загрузить фото');
    }
  }
  async function onAvatarDelete(c: VoiceCard) {
    try {
      await deleteVoiceAvatar(c.id);
      setMsg(`Фото для «${c.name}» убрано`);
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось убрать фото');
    }
  }

  async function onImportFile(f: File | null) {
    if (!f) return;
    try {
      const v = await importEditorVoice(f);
      setMsg(`Голос «${v.name}» загружен из файла`);
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'файл голоса не загрузился');
    }
  }

  return (
    <section className="panel vcards" data-testid="voice-libraries">
      <div className="vcards-head">
        <div className="seg" role="tablist">
          <button type="button" role="tab" className={tab === 'project' ? 'on' : ''} onClick={() => setTab('project')} data-testid="vlibs-tab-project">
            Голоса проекта{lib ? ` (${lib.project.length})` : ''}
          </button>
          <button type="button" role="tab" className={tab === 'shared' ? 'on' : ''} onClick={() => setTab('shared')} data-testid="vlibs-tab-shared">
            Общая библиотека{lib ? ` (${lib.shared.length})` : ''}
          </button>
          <button type="button" role="tab" className={tab === 'drafts' ? 'on' : ''} onClick={() => setTab('drafts')} data-testid="vlibs-tab-drafts">
            Варианты ({drafts.length})
          </button>
        </div>
        {tab === 'project' && (
          <select className="field" value={projectId} onChange={(e) => setProjectId(e.target.value)} data-testid="vlibs-project" aria-label="Проект">
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        <input className="field vcards-search" placeholder="Найти голос…" value={q} onChange={(e) => setQ(e.target.value)} data-testid="vlibs-search" />
        <button type="button" className="btn ghost sm" onClick={() => setShowBatch((v) => !v)} data-testid="vlibs-batch">Пакетная генерация…</button>
        <Link className="btn primary sm" to={`/voices/new${projectId ? `?project=${projectId}` : ''}`} data-testid="vlibs-new">+ Новый голос</Link>
        <label className="btn ghost sm" title="Файл .voice.json (параметры + якорь)">
          Загрузить из файла
          <input type="file" accept=".json,application/json" hidden onChange={(e) => void onImportFile(e.target.files?.[0] ?? null)} data-testid="vlibs-import-file" />
        </label>
      </div>
      {showBatch && lib && (
        <BatchPanel cards={[...lib.project, ...lib.shared.filter((c) => !lib.project.some((x) => x.id === c.id))]}
          defaultPhrase="Добрый вечер. Сегодня тихая ночь, и мне есть что рассказать." projectId={projectId || null}
          onStarted={(b) => { setShowBatch(false); setTab('drafts'); setBatchFilter(b.id); setMsg(`${b.label}: ${b.jobs} заданий в очереди`); void reloadDrafts(); }}
          onError={(m) => setErr(m)} onClose={() => setShowBatch(false)} />
      )}
      {runningBatches.map((b) => <BatchProgress key={b.id} batch={b} />)}
      {msg && <div className="ok-msg" data-testid="vlibs-msg">{msg}</div>}
      {err && <div className="err" role="alert">{err}</div>}
      {tab === 'project' && lib && !lib.project.length && (
        <div className="muted" style={{ padding: 8 }}>В этом проекте пока нет своих голосов. Назначенные персонажам голоса появятся здесь.</div>
      )}
      {tab === 'drafts' && (
        <div data-testid="vlibs-drafts">
          <div className="ve-drafts-head">
            <select className="field" value={batchFilter} onChange={(e) => setBatchFilter(e.target.value)} data-testid="vlibs-draft-batch" aria-label="Пакет">
              <option value="all">все пакеты</option>
              {batches.map((b) => <option key={b.id} value={b.id}>{b.label} · {b.status === 'done' ? 'готово' : b.status} ({typeof b.drafts === 'number' ? b.drafts : b.done})</option>)}
            </select>
            <select className="field" value={voiceFilter} onChange={(e) => setVoiceFilter(e.target.value)} data-testid="vlibs-draft-voice" aria-label="Голос">
              <option value="all">все голоса</option>
              {draftVoices.map(([id, name]) => <option key={id} value={id}>{name}{id === '__none__' ? ' (не сохранён)' : ''}</option>)}
            </select>
            {batchFilter !== 'all' && <button type="button" className="btn ghost sm danger" data-testid="vlibs-drafts-del-unpicked"
              onClick={async () => { if (window.confirm('Удалить невыбранные варианты этого пакета?')) { await deleteDrafts({ batch_id: batchFilter, unpicked: true }); void reloadDrafts(); } }}>Удалить невыбранные</button>}
          </div>
          {shownDrafts.length
            ? <DraftStrip drafts={shownDrafts} showDrift={shownDrafts.every((d) => d.kind === 'stability')} onSaveAsVoice={(d) => void saveDraft(d)} onDelete={(d) => void delDraft(d)} />
            : <div className="muted" style={{ padding: 8 }}>Вариантов нет. «Пакетная генерация…» — несколько голосов, фраз и seed за одно подтверждение.</div>}
        </div>
      )}
      <div className="vcards-grid" hidden={tab === 'drafts'}>
        {cards.map((c) => (
          <article key={c.id} className="vcard" data-testid={`vcard-${c.id}`}>
            <div className="vcard-top">
              <label className="vcard-avatar" title="Загрузить фото (PNG, JPEG или WebP)" data-testid={`vcard-avatar-${c.id}`}>
                <Avatar src={voiceAvatarUrl(c.avatar_url)} name={c.name} size="lg" testId={`vcard-avatar-img-${c.id}`} />
                <input type="file" accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp" hidden
                  onChange={(e) => { void onAvatar(c, e.target.files?.[0] ?? null); e.target.value = ''; }}
                  data-testid={`vcard-avatar-file-${c.id}`} />
              </label>
              <div className="vcard-name" title={c.name}>{c.name}</div>
              <span className={'vlib-badge ' + (c.engine === 'fish' ? 'fish' : '')}>{c.engine === 'fish' ? 'Fish' : 'Qwen'}</span>
            </div>
            <div className="vcard-sub muted">
              {[ORIGIN_LABEL[c.origin], GENDER[c.gender] || '', c.engine === 'fish' && c.params.seed != null ? `seed ${c.params.seed}` : '', `v${c.version}${c.versions > 1 ? ` из ${c.versions}` : ''}`, c.has_anchor ? 'якорь' : ''].filter(Boolean).join(' · ')}
            </div>
            {c.params.description && <div className="vcard-desc">[{c.params.description}]</div>}
            {!!c.assigned?.length && (
              <div className="vcard-assigned" data-testid={`vcard-assigned-${c.id}`}>Назначен: {c.assigned.map((a) => a.character_name).join(', ')}</div>
            )}
            <div className="vcard-actions">
              <Link className="btn sm" to={editHref(c)} data-testid={`vcard-open-${c.id}`}>Открыть</Link>
              {c.readonly
                ? <span className="muted vcard-ro" title="Встроенный голос нельзя менять — сделайте копию">только чтение</span>
                : <Link className="btn ghost sm" to={editHref(c) + (editHref(c).includes('?') ? '&' : '?') + 'edit=1'} data-testid={`vcard-edit-${c.id}`}>Редактировать</Link>}
              <button type="button" className="btn ghost sm" onClick={() => void duplicate(c)} data-testid={`vcard-dup-${c.id}`}>Дублировать</button>
              {c.has_avatar && <button type="button" className="btn ghost sm" onClick={() => void onAvatarDelete(c)} data-testid={`vcard-avatar-del-${c.id}`}>Убрать фото</button>}
              {!c.readonly && <button type="button" className="btn ghost sm danger" onClick={() => void remove(c)} data-testid={`vcard-del-${c.id}`}>Удалить</button>}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
