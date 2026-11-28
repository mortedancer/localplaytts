/** pc-run-fixes-7: «Voices» — two libraries (this project / shared). Every voice is a card with
 *  «Open / Edit / Duplicate / Delete»; built-in voices are read-only (duplicate only). */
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
import { t as tu } from '@/i18n';

const genderLabel = (g: string) => ({ female: tu('s.7120e5a607'), male: tu('s.503e2dabea'), other: '' } as Record<string, string>)[g] ?? g;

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
      setErr(e instanceof Error ? e.message : tu('s.5093b90046'));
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
      setMsg(tu('t.f91b68e0b7', { p0: v.name }));
      await Promise.all([reload(), reloadDrafts()]);
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.800d51f543'));
    }
  }
  async function delDraft(d: Draft) {
    if (!window.confirm(tu('t.11c24f3ba0', { p0: d.seed }))) return;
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
      setMsg(tu('t.7faffac840', { p0: v.name }));
      nav(`/voices/edit/${encodeURIComponent(v.id)}${projectId ? `?project=${projectId}` : ''}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.a004e6df04'));
    }
  }

  async function remove(c: VoiceCard) {
    const who = (c.assigned || []).map((a) => a.character_name).join(', ');
    if (!window.confirm(tu('t.0b9b04f7d2', { p0: c.name, p1: who ? tu('t.b742c9c5a6', { p0: who }) : '' }))) return;
    try {
      await deleteEditorVoice(c.id);
      setMsg(tu('t.862e5c500d', { p0: c.name }));
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.83c837dcf9'));
    }
  }

  async function onAvatar(c: VoiceCard, f: File | null) {
    if (!f) return;
    try {
      await uploadVoiceAvatar(c.id, f);
      setMsg(tu('t.402976c078', { p0: c.name }));
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.c58f725b4d'));
    }
  }
  async function onAvatarDelete(c: VoiceCard) {
    try {
      await deleteVoiceAvatar(c.id);
      setMsg(tu('t.6c6dcecdfe', { p0: c.name }));
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.e87ad41f1f'));
    }
  }

  async function onImportFile(f: File | null) {
    if (!f) return;
    try {
      const v = await importEditorVoice(f);
      setMsg(tu('t.b092e6028d', { p0: v.name }));
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.8a6a52b3be'));
    }
  }

  return (
    <section className="panel vcards" data-testid="voice-libraries">
      <div className="vcards-head">
        <div className="seg" role="tablist">
          <button type="button" role="tab" className={tab === 'project' ? 'on' : ''} onClick={() => setTab('project')} data-testid="vlibs-tab-project">
            {tu('s.2b884bc61c')} {lib ? ` (${lib.project.length})` : ''}
          </button>
          <button type="button" role="tab" className={tab === 'shared' ? 'on' : ''} onClick={() => setTab('shared')} data-testid="vlibs-tab-shared">
            {tu('s.c69ef0f156')} {lib ? ` (${lib.shared.length})` : ''}
          </button>
          <button type="button" role="tab" className={tab === 'drafts' ? 'on' : ''} onClick={() => setTab('drafts')} data-testid="vlibs-tab-drafts">
            {tu('s.bac48ef2a5')}{drafts.length})
          </button>
        </div>
        {tab === 'project' && (
          <select className="field" value={projectId} onChange={(e) => setProjectId(e.target.value)} data-testid="vlibs-project" aria-label={tu('s.48b486d9c5')}>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        <input className="field vcards-search" placeholder={tu('s.a3c0af6c51')} value={q} onChange={(e) => setQ(e.target.value)} data-testid="vlibs-search" />
        <button type="button" className="btn ghost sm" onClick={() => setShowBatch((v) => !v)} data-testid="vlibs-batch">{tu('s.ac22167230')}</button>
        <Link className="btn primary sm" to={`/voices/new${projectId ? `?project=${projectId}` : ''}`} data-testid="vlibs-new">{tu('s.30f755cd8d')}</Link>
        <label className="btn ghost sm" title={tu('s.1e5aae0837')}>
          {tu('s.e47fd38a60')}<input type="file" accept=".json,application/json" hidden onChange={(e) => void onImportFile(e.target.files?.[0] ?? null)} data-testid="vlibs-import-file" />
        </label>
      </div>
      {showBatch && lib && (
        <BatchPanel cards={[...lib.project, ...lib.shared.filter((c) => !lib.project.some((x) => x.id === c.id))]}
          defaultPhrase={tu('s.f15f81d908')} projectId={projectId || null}
          onStarted={(b) => { setShowBatch(false); setTab('drafts'); setBatchFilter(b.id); setMsg(tu('t.0c101b7ccb', { p0: b.label, p1: b.jobs })); void reloadDrafts(); }}
          onError={(m) => setErr(m)} onClose={() => setShowBatch(false)} />
      )}
      {runningBatches.map((b) => <BatchProgress key={b.id} batch={b} />)}
      {msg && <div className="ok-msg" data-testid="vlibs-msg">{msg}</div>}
      {err && <div className="err" role="alert">{err}</div>}
      {tab === 'project' && lib && !lib.project.length && (
        <div className="muted" style={{ padding: 8 }}>{tu('s.effdfd5e6f')}</div>
      )}
      {tab === 'drafts' && (
        <div data-testid="vlibs-drafts">
          <div className="ve-drafts-head">
            <select className="field" value={batchFilter} onChange={(e) => setBatchFilter(e.target.value)} data-testid="vlibs-draft-batch" aria-label={tu('s.56c8082579')}>
              <option value="all">{tu('s.16e7febc48')}</option>
              {batches.map((b) => <option key={b.id} value={b.id}>{b.label} · {b.status === 'done' ? tu('s.15465696c6') : b.status} ({typeof b.drafts === 'number' ? b.drafts : b.done})</option>)}
            </select>
            <select className="field" value={voiceFilter} onChange={(e) => setVoiceFilter(e.target.value)} data-testid="vlibs-draft-voice" aria-label={tu('s.c6167f6c09')}>
              <option value="all">{tu('s.d50ebdee8e')}</option>
              {draftVoices.map(([id, name]) => <option key={id} value={id}>{name}{id === '__none__' ? tu('s.bff9453709') : ''}</option>)}
            </select>
            {batchFilter !== 'all' && <button type="button" className="btn ghost sm danger" data-testid="vlibs-drafts-del-unpicked"
              onClick={async () => { if (window.confirm(tu('s.d54bfbb4e6'))) { await deleteDrafts({ batch_id: batchFilter, unpicked: true }); void reloadDrafts(); } }}>{tu('s.116e09b050')}</button>}
          </div>
          {shownDrafts.length
            ? <DraftStrip drafts={shownDrafts} showDrift={shownDrafts.every((d) => d.kind === 'stability')} onSaveAsVoice={(d) => void saveDraft(d)} onDelete={(d) => void delDraft(d)} />
            : <div className="muted" style={{ padding: 8 }}>{tu('s.48867e8bf7')}</div>}
        </div>
      )}
      <div className="vcards-grid" hidden={tab === 'drafts'}>
        {cards.map((c) => (
          <article key={c.id} className="vcard" data-testid={`vcard-${c.id}`}>
            <div className="vcard-top">
              <label className="vcard-avatar" title={tu('s.cd9b416b7e')} data-testid={`vcard-avatar-${c.id}`}>
                <Avatar src={voiceAvatarUrl(c.avatar_url)} name={c.name} size="lg" testId={`vcard-avatar-img-${c.id}`} />
                <input type="file" accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp" hidden
                  onChange={(e) => { void onAvatar(c, e.target.files?.[0] ?? null); e.target.value = ''; }}
                  data-testid={`vcard-avatar-file-${c.id}`} />
              </label>
              <div className="vcard-name" title={c.name}>{c.name}</div>
              <span className={'vlib-badge ' + (c.engine === 'fish' ? 'fish' : '')}>{c.engine === 'fish' ? 'Fish' : 'Qwen'}</span>
            </div>
            <div className="vcard-sub muted">
              {[ORIGIN_LABEL[c.origin], genderLabel(c.gender) || '', c.engine === 'fish' && c.params.seed != null ? `seed ${c.params.seed}` : '', tu('t.e7ba87b096', { p0: c.version, p1: c.versions > 1 ? tu('t.792596ea7a', { p0: c.versions }) : '' }), c.has_anchor ? tu('s.fd90be2056') : ''].filter(Boolean).join(' · ')}
            </div>
            {c.params.description && <div className="vcard-desc">[{c.params.description}]</div>}
            {!!c.assigned?.length && (
              <div className="vcard-assigned" data-testid={`vcard-assigned-${c.id}`}>{tu('s.d6c8369cb7')} {c.assigned.map((a) => a.character_name).join(', ')}</div>
            )}
            <div className="vcard-actions">
              <Link className="btn sm" to={editHref(c)} data-testid={`vcard-open-${c.id}`}>{tu('s.1259571a15')}</Link>
              {c.readonly
                ? <span className="muted vcard-ro" title={tu('s.42f974c707')}>{tu('s.eecfd204d7')}</span>
                : <Link className="btn ghost sm" to={editHref(c) + (editHref(c).includes('?') ? '&' : '?') + 'edit=1'} data-testid={`vcard-edit-${c.id}`}>{tu('s.901beb5fcd')}</Link>}
              <button type="button" className="btn ghost sm" onClick={() => void duplicate(c)} data-testid={`vcard-dup-${c.id}`}>{tu('s.c9a3458cb5')}</button>
              {c.has_avatar && <button type="button" className="btn ghost sm" onClick={() => void onAvatarDelete(c)} data-testid={`vcard-avatar-del-${c.id}`} data-action="delete-avatar">{tu('s.a9bce25e60')}</button>}
              {!c.readonly && <button type="button" className="btn ghost sm danger" onClick={() => void remove(c)} data-testid={`vcard-del-${c.id}`} data-action="delete-voice">{tu('s.86ea33aef5')}</button>}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
