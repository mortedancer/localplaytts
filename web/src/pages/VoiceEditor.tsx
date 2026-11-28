/** pc-run-fixes-7: full voice editor (maintainer: «create, edit… listen before applying»). */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { apiJson } from '@/api/base';
import type { ProjectDetail } from '@/types/models';
import { AppShell, DefaultActions, EngineSideFooter, projectNav, appNav } from '@/components/Chrome';
import {
  createEditorVoice,
  duplicateEditorVoice,
  draftAudioUrl,
  editorAnchorUrl,
  deleteVoiceAvatar,
  editorExportUrl,
  getEditorVoice,
  uploadVoiceAvatar,
  voiceAvatarUrl,
  listEditorVoices,
  ORIGIN_LABEL,
  rollbackEditorVoice,
  saveEditorVoice,
  type ParamRange,
  type VoiceFull,
  type VoiceLibraries,
  type VoiceParams,
} from '@/api/voiceEditor';
import { presetSpeakers as qwenSpeakers } from '@/lib/voice-modes';
import { formatRuDateTime } from '@/lib/dates';
import { useAppState } from '@/store/AppState';
import {
  createVoiceFromDraft,
  deleteDrafts,
  getBatch,
  listBatches,
  listDrafts,
  startBatch,
  type Batch,
  type BatchEstimate,
  type Draft,
} from '@/api/voiceEditor';
import { AssignDialog, BatchPanel, BatchProgress, DraftStrip, useBatchRunner, useOnePlayer } from '@/components/VoiceWorkshop';
import { AvatarEditor } from '@/components/Avatar';
import { t as tu } from '@/i18n';

const TERMINAL = ['done', 'partial', 'error', 'cancelled', 'interrupted'];

const EMPTY: VoiceParams = { name: '', gender: 'female', notes: '', engine: 'fish', description: '', temperature: 0.7, top_p: 0.7, tempo: 1.0, test_phrase: '' };
const DEFAULT_RANGES: VoiceLibraries['ranges'] = {
  temperature: { min: 0.1, max: 1, step: 0.01, default: 0.7 },
  top_p: { min: 0.1, max: 1, step: 0.01, default: 0.7 },
  max_new_tokens: { min: 256, max: 4096, step: 64, default: 1024 },
  tempo: { min: 1, max: 1.6, step: 0.05, default: 1 },
};
const hintLabel = (k: string) => ({ age: tu('s.f73f17a2bf'), timbre: tu('s.2e39d79f1e'), manner: tu('s.0ec25c7acd') } as Record<string, string>)[k] ?? k;

interface Estimate { jobs: number; usd_total: number; usd_each: number; paid: boolean; cold_start?: boolean }

function randomSeed() {
  return Math.floor(1 + Math.random() * 2147483646);
}

function Slider({ label, k, value, range, onChange, disabled, hint, fmt }: {
  label: string; k: string; value: number | undefined; range: ParamRange; onChange: (v: number) => void;
  disabled?: boolean; hint?: string; fmt?: (v: number) => string;
}) {
  const v = value ?? range.default;
  return (
    <div className="slider" title={hint}>
      <span>{label}</span>
      <input type="range" min={range.min} max={range.max} step={range.step} value={v} disabled={disabled}
        onChange={(e) => onChange(+e.target.value)} data-testid={`ve-${k}`} aria-label={label} />
      <b className="val" data-testid={`ve-${k}-val`}>{fmt ? fmt(v) : v}</b>
    </div>
  );
}

export default function VoiceEditor() {
  const { voiceId } = useParams();
  const [sp] = useSearchParams();
  const projectId = sp.get('project');
  const nav = useNavigate();
  const { status } = useAppState();
  const isNew = !voiceId;
  const [voice, setVoice] = useState<VoiceFull | null>(null);
  const [p, setP] = useState<VoiceParams>(EMPTY);
  const [dirty, setDirty] = useState(false);
  const [lib, setLib] = useState<VoiceLibraries | null>(null);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [n, setN] = useState(4);
  const [est, setEst] = useState<Estimate | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [bust, setBust] = useState(0);
  const loc = useLocation();
  const shownNavMsg = useRef<string | null>(null);
  // workshop: batches of variants (drafts), pending anchor, one-confirm stability, assign
  const [batches, setBatches] = useState<Batch[]>([]);
  const [sessionBatches, setSessionBatches] = useState<string[]>([]);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [draftFilter, setDraftFilter] = useState<string>('all');
  const [pendingAnchor, setPendingAnchor] = useState<Draft | null>(null);
  const [stabilityToken, setStabilityToken] = useState<string | null>(null);
  const [stabilityBatch, setStabilityBatch] = useState<string | null>(null);
  const [showBatch, setShowBatch] = useState(false);
  const [assignOpen, setAssignOpen] = useState(false);
  const anchorPlayer = useOnePlayer();

  const readonly = !!voice?.readonly;
  const ranges = lib?.ranges ?? DEFAULT_RANGES;

  async function load() {
    try {
      const [l, v] = await Promise.all([listEditorVoices(projectId), voiceId ? getEditorVoice(voiceId) : Promise.resolve(null)]);
      setLib(l);
      if (v) {
        setVoice(v);
        setP({ ...EMPTY, ...v.params });
      } else {
        setP({ ...EMPTY, seed: randomSeed() });
      }
      setDirty(false);
      setErr(null);
      setPendingAnchor(null);
      const navMsg = (loc.state as { msg?: string } | null)?.msg;
      if (navMsg && shownNavMsg.current !== loc.key) { shownNavMsg.current = loc.key; setMsg(navMsg); }
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.b73de85d29'));
    }
  }
  useEffect(() => { void load(); }, [voiceId]);

  async function refreshDrafts(extra: string[] = sessionBatches) {
    try {
      const [bs, mine] = await Promise.all([
        voiceId ? listBatches(voiceId) : Promise.resolve([] as Batch[]),
        voiceId ? listDrafts({ voice_id: voiceId }) : Promise.resolve([] as Draft[]),
      ]);
      const sess = await Promise.all(extra.filter((b) => !bs.some((x) => x.id === b)).map((b) => getBatch(b).catch(() => null)));
      const all = [...bs, ...sess.filter((b): b is Batch & { drafts: Draft[] } => !!b).map((b) => ({ ...b, drafts: b.drafts.length }))];
      setBatches(all.sort((a, b) => (b.created_at || '').localeCompare(a.created_at || '')));
      const sessDrafts = sess.flatMap((b) => (b ? b.drafts : []));
      const seen = new Set<string>();
      setDrafts([...mine, ...sessDrafts].filter((d) => (seen.has(d.id) ? false : (seen.add(d.id), true))));
    } catch {
      /* the strip just stays as is */
    }
  }
  useEffect(() => { void refreshDrafts(); }, [voiceId]);
  const running = batches.filter((b) => !TERMINAL.includes(b.status));
  useEffect(() => {
    if (!running.length) return;
    const t = window.setTimeout(() => void refreshDrafts(), 700);
    return () => window.clearTimeout(t);
  }, [batches]);

  function onStarted(b: Batch, e: BatchEstimate) {
    setSessionBatches((s) => [...s, b.id]);
    if (e.stability_token) setStabilityToken(e.stability_token);
    setDraftFilter(b.kind === 'stability' ? draftFilter : b.id);
    setMsg(tu('t.0c101b7ccb', { p0: b.label, p1: b.jobs }));
    void refreshDrafts([...sessionBatches, b.id]);
  }
  const runner = useBatchRunner(onStarted, (m) => setErr(m));
  useEffect(() => {
    if (!projectId) return;
    api.getProject(projectId).then(setDetail).catch(() => setDetail(null));
  }, [projectId]);

  // price before any paid action (c): N Fish jobs for the test phrase
  const phrase = (p.test_phrase || '').trim() || tu('s.f15f81d908');
  useEffect(() => {
    let cancel = false;
    apiJson<Estimate>('/api/v1/voice-editor/estimate', { method: 'POST', body: JSON.stringify({ engine: p.engine, text: phrase, n }) })
      .then((r) => { if (!cancel) setEst(r); })
      .catch(() => { if (!cancel) setEst(null); });
    return () => { cancel = true; };
  }, [p.engine, phrase, n]);

  const speechLines = useMemo(() => (detail?.lines || []).filter((l) => l.character_id && (l.original_text || '').trim().length > 3).slice(0, 200), [detail]);
  const charName = (id?: string | null) => detail?.characters.find((c) => c.id === id)?.name || '';

  function set<K extends keyof VoiceParams>(k: K, v: VoiceParams[K]) {
    setP((x) => ({ ...x, [k]: v }));
    setDirty(true);
  }

  function addHint(word: string) {
    const cur = (p.description || '').trim();
    if (cur.toLowerCase().includes(word.toLowerCase())) return;
    set('description', cur ? `${cur}, ${word}` : word);
  }

  function generate() {
    setErr(null);
    const item = voice ? { voice_id: voice.id, params: p } : { params: p };
    void runner.request({ kind: 'variants', voices: [item], texts: [phrase], n, project_id: projectId,
      with_stability: p.engine === 'fish' }, tu('t.718f3552bb', { p0: n, p1: n === 1 ? tu('s.dc33c0546a') : n < 5 ? tu('s.288ac1952d') : tu('s.28e7a4c37b') }));
  }

  async function checkStability() {
    setErr(null);
    const item = { ...(voice ? { voice_id: voice.id } : {}), params: p, anchor_draft: pendingAnchor?.id ?? null };
    const req = { kind: 'stability' as const, voices: [item], project_id: projectId };
    if (stabilityToken) {
      try {
        const b = await startBatch({ ...req, confirm_token: stabilityToken });
        setStabilityToken(null);
        setStabilityBatch(b.id);
        onStarted(b, {} as BatchEstimate);
        return;
      } catch {
        setStabilityToken(null); // expired or used: ask again with the price
      }
    }
    void runner.request(req, tu('s.5aa2767014'));
  }

  function makeAnchor(d: Draft) {
    setPendingAnchor(d);
    setP((x) => ({ ...x, seed: d.seed, test_phrase: x.test_phrase || d.spoken || d.text }));
    setDirty(true);
    setMsg(tu('t.353b98a088', { p0: d.seed }));
  }

  async function saveDraftAsVoice(d: Draft) {
    try {
      const v = await createVoiceFromDraft({ ...p, name: tu('t.a35dd7fca0', { p0: p.name || tu('s.c6167f6c09'), p1: d.seed }), seed: d.seed }, d.id, projectId ? 'project' : 'shared', projectId, isNew ? sessionBatches : []);
      nav(`/voices/edit/${encodeURIComponent(v.id)}${projectId ? `?project=${projectId}` : ''}`, { state: { msg: tu('t.f91b68e0b7', { p0: v.name }) } });
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.800d51f543'));
    }
  }

  async function removeDraft(d: Draft) {
    if (!window.confirm(tu('t.11c24f3ba0', { p0: d.seed }))) return;
    await deleteDrafts({ ids: [d.id] });
    if (pendingAnchor?.id === d.id) setPendingAnchor(null);
    void refreshDrafts();
  }

  async function removeUnpicked(bid: string) {
    if (!window.confirm(tu('s.0122864bc9'))) return;
    const r = await deleteDrafts({ batch_id: bid, unpicked: true });
    setMsg(tu('t.778d878866', { p0: r.deleted }));
    void refreshDrafts();
  }

  async function save() {
    setBusy(true);
    setErr(null);
    try {
      if (isNew) {
        const v = pendingAnchor || sessionBatches.length
          ? await createVoiceFromDraft(p, pendingAnchor?.id ?? null, projectId ? 'project' : 'shared', projectId, sessionBatches)
          : await createEditorVoice(p, projectId ? 'project' : 'shared', projectId);
        nav(`/voices/edit/${encodeURIComponent(v.id)}${projectId ? `?project=${projectId}` : ''}`, { replace: true, state: { msg: tu('t.fdd6833582', { p0: v.name, p1: v.has_anchor ? tu('s.e1df95a9e9') : '' }) } });
        return;
      }
      const v = await saveEditorVoice(voice!.id, p, pendingAnchor ? { anchor: { draft: pendingAnchor.id }, note: tu('t.346715ae30', { p0: pendingAnchor.seed }) } : {});
      setPendingAnchor(null);
      setVoice(v);
      setP({ ...EMPTY, ...v.params });
      setDirty(false);
      setMsg(tu('t.1906359e04', { p0: v.version }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.f99bb71585'));
    } finally {
      setBusy(false);
    }
  }

  async function dropAnchor() {
    if (!voice || !window.confirm(tu('s.38828317aa'))) return;
    try {
      const v = await saveEditorVoice(voice.id, {}, { anchor: null, note: tu('s.5d4e72e7fe') });
      setVoice(v);
      setMsg(tu('t.b3101214a9', { p0: v.version }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.96bbf72ffe'));
    }
  }

  async function rollback(version: number) {
    if (!voice) return;
    try {
      const v = await rollbackEditorVoice(voice.id, version);
      setVoice(v);
      setP({ ...EMPTY, ...v.params });
      setDirty(false);
      setBust((b) => b + 1);
      setMsg(tu('t.c3428f126e', { p0: version }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.37db3d8823'));
    }
  }

  async function duplicate() {
    if (!voice) return;
    try {
      const v = await duplicateEditorVoice(voice.id, { scope: projectId ? 'project' : 'shared', project_id: projectId });
      nav(`/voices/edit/${encodeURIComponent(v.id)}${projectId ? `?project=${projectId}` : ''}`);
      setMsg(tu('t.bf87c2c0f8', { p0: v.name }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.a004e6df04'));
    }
  }

  const navItems = projectId && detail ? projectNav(projectId, detail.project.name) : appNav();
  const price = est ? (est.paid ? tu('t.7e4ada5536', { p0: est.jobs, p1: est.jobs === 1 ? tu('s.01e3750e1b') : est.jobs < 5 ? tu('s.a5ae179056') : tu('s.c136bb217e'), p2: est.usd_total.toFixed(3), p3: est.cold_start ? tu('s.74006da5c5') : '' }) : tu('t.cf8c16e669', { p0: est.jobs })) : '…';

  return (
    <AppShell
      dataScreen="voice-editor"
      nav={navItems}
      title={<div><h1 style={{ fontSize: 20 }}>{isNew ? tu('s.59e65573ca') : tu('t.eacb6ea831', { p0: voice?.name ?? '…' })}</h1>
        <div className="muted">{isNew ? tu('s.61f2939e6d') : voice ? tu('t.5ca94522f6', { p0: ORIGIN_LABEL[voice.origin], p1: voice.version, p2: voice.versions > 1 ? tu('t.792596ea7a', { p0: voice.versions }) : '', p3: voice.has_anchor ? tu('s.61ef777f45') : '' }) : ''}</div></div>}
      actions={<DefaultActions />}
      sideFooter={<EngineSideFooter status={status} showVersion />}
    >
      <div className="page voice-editor" data-testid="voice-editor">
        <Link to="/voices" className="back-link" data-testid="ve-back">{tu('s.0516e6d7f1')}</Link>
        {readonly && (
          <div className="info-banner" data-testid="ve-readonly">{tu('s.de4fc33a91')}{' '}<button type="button" className="btn sm" onClick={() => void duplicate()} data-testid="ve-dup-banner">{tu('s.c9a3458cb5')}</button></div>
        )}
        {msg && <div className="ok-msg" data-testid="ve-msg">{msg}</div>}
        {err && <div className="err" role="alert" data-testid="ve-err">{err}</div>}

        <div className="ve-grid">
          <section className="panel ve-form">
            <h3>{tu('s.c6167f6c09')}</h3>
            {voice && (
              <AvatarEditor
                src={voiceAvatarUrl(voice.avatar_url)}
                name={voice.name}
                testId="ve-avatar"
                hint={tu('s.a30dddebcd')}
                onUpload={(f) => { void uploadVoiceAvatar(voice.id, f).then((updated) => { setVoice(updated); setMsg(tu('s.8f505f8246')); }).catch((e) => setErr(e instanceof Error ? e.message : tu('s.c58f725b4d'))); }}
                onDelete={voice.has_avatar ? () => { void deleteVoiceAvatar(voice.id).then((updated) => { setVoice(updated); setMsg(tu('s.b551e8e1e0')); }).catch((e) => setErr(e instanceof Error ? e.message : tu('s.e87ad41f1f'))); } : undefined}
              />
            )}
            <label className="ve-row">{tu('s.aee78fe860')}<input className="field" value={p.name} disabled={readonly} onChange={(e) => set('name', e.target.value)} data-testid="ve-name" placeholder={tu('s.4a80432f84')} />
            </label>
            <div className="ve-row2">
              <label className="ve-row">{tu('s.31c8bce4fe')}<select className="field" value={p.gender || 'other'} disabled={readonly} onChange={(e) => set('gender', e.target.value as VoiceParams['gender'])} data-testid="ve-gender">
                  <option value="female">{tu('s.7120e5a607')}</option><option value="male">{tu('s.503e2dabea')}</option><option value="other">{tu('s.6a2ee6a845')}</option>
                </select>
              </label>
              <div className="ve-row">{tu('s.8b6c780030')}<div className="seg" role="radiogroup" data-testid="ve-engine">
                  <button type="button" className={p.engine === 'fish' ? 'on' : ''} disabled={readonly} onClick={() => set('engine', 'fish')} data-testid="ve-engine-fish">Fish Drama 3</button>
                  <button type="button" className={p.engine === 'qwen' ? 'on' : ''} disabled={readonly} onClick={() => set('engine', 'qwen')} data-testid="ve-engine-qwen">Qwen</button>
                </div>
              </div>
            </div>

            {p.engine === 'qwen' ? (
              <label className="ve-row">{tu('s.b288a401d7')}<select className="field" value={p.qwen_speaker || ''} disabled={readonly} onChange={(e) => set('qwen_speaker', e.target.value)} data-testid="ve-qwen-speaker">
                  <option value="">{tu('s.533af9f788')}</option>
                  {qwenSpeakers().map((s) => <option key={s.id} value={s.id}>{s.name} — {s.tags}</option>)}
                </select>
              </label>
            ) : (
              <>
                <label className="ve-row">{tu('s.bd90756c3d')}<textarea className="field" rows={3} value={p.description || ''} disabled={readonly} onChange={(e) => set('description', e.target.value)} data-testid="ve-description"
                    placeholder={tu('s.f9e957217a')} />
                </label>
                <div className="ve-hints" data-testid="ve-hints">
                  {lib && (Object.keys(lib.hints) as Array<keyof VoiceLibraries['hints']>).map((g) => (
                    <div key={g} className="ve-hint-group"><span className="muted">{hintLabel(g)}:</span>
                      {lib.hints[g].map((h) => <button key={h} type="button" className="chip" disabled={readonly} onClick={() => addHint(h)} data-testid={`ve-hint-${h}`}>{h}</button>)}
                    </div>
                  ))}
                </div>
                <div className="ve-row ve-seed">Seed
                  <input className="field" type="number" value={p.seed ?? ''} disabled={readonly} onChange={(e) => set('seed', e.target.value === '' ? undefined : Math.max(0, Math.floor(+e.target.value)))} data-testid="ve-seed" />
                  <button type="button" className="btn ghost sm" disabled={readonly} onClick={() => set('seed', randomSeed())} data-testid="ve-seed-random">{tu('s.4457141c67')}</button>
                </div>
                {voice?.anchor?.design_seed != null && voice.anchor.design_seed !== voice.anchor.seed && (
                  <div className="muted small" data-testid="ve-seed-confirmed">
                    Seed {voice.anchor.seed} {tu('s.78bf42ebba')} {voice.anchor.design_seed}{tu('s.4a5ce0f000')}</div>
                )}
                <Slider label={tu('s.56f7653b88')} k="temperature" value={p.temperature} range={ranges.temperature} disabled={readonly} onChange={(v) => set('temperature', v)} hint={tu('s.f4206a36ab')} fmt={(v) => v.toFixed(2)} />
                <Slider label="Top P" k="top_p" value={p.top_p} range={ranges.top_p} disabled={readonly} onChange={(v) => set('top_p', v)} hint={tu('s.cd30646438')} fmt={(v) => v.toFixed(2)} />
                <Slider label={tu('s.74d192c22d')} k="max_new_tokens" value={p.max_new_tokens} range={ranges.max_new_tokens} disabled={readonly} onChange={(v) => set('max_new_tokens', v)} hint={tu('s.6f53181984')} fmt={(v) => String(Math.round(v))} />
              </>
            )}
            <Slider label={tu('s.d51a9c59fa')} k="tempo" value={p.tempo} range={ranges.tempo} disabled={readonly} onChange={(v) => set('tempo', v)} hint={tu('s.57cc5a0704')} fmt={(v) => `×${v.toFixed(2)}`} />
            <label className="ve-row">{tu('s.bbcf06b3c9')}<textarea className="field" rows={2} value={p.notes || ''} disabled={readonly} onChange={(e) => set('notes', e.target.value)} data-testid="ve-notes" />
            </label>
          </section>

          <section className="panel ve-listen">
            <h3>{tu('s.21a0c6068c')}</h3>
            <label className="ve-row">{tu('s.347194a5ae')}<textarea className="field" rows={2} value={p.test_phrase || ''} onChange={(e) => set('test_phrase', e.target.value)} data-testid="ve-phrase" placeholder={phrase} />
            </label>
            {projectId && (
              <label className="ve-row">{tu('s.1efeba3572')}<select className="field" value="" onChange={(e) => e.target.value && set('test_phrase', e.target.value)} data-testid="ve-phrase-line">
                  <option value="">{tu('s.3b94e3d933')}</option>
                  {speechLines.map((l) => <option key={l.id} value={l.original_text}>{charName(l.character_id)}: {l.original_text.slice(0, 70)}</option>)}
                </select>
              </label>
            )}
            <div className="ve-variants-bar">
              <label>{tu('s.3cee46ca0b')}<select className="field" value={n} onChange={(e) => setN(+e.target.value)} data-testid="ve-n">
                  {[1, 2, 3, 4].map((x) => <option key={x} value={x}>{x}</option>)}
                </select>
              </label>
              <button type="button" className="btn primary" disabled={readonly && p.engine === 'fish' && !p.description} onClick={generate} data-testid="ve-generate">{tu('s.ecfd95afa7')} {n} {n === 1 ? tu('s.dc33c0546a') : n < 5 ? tu('s.288ac1952d') : tu('s.28e7a4c37b')}</button>
              <span className="ve-price" data-testid="ve-price">{price}</span>
              <button type="button" className="btn ghost sm" onClick={() => setShowBatch((v) => !v)} data-testid="ve-batch-toggle">{tu('s.ac22167230')}</button>
            </div>
            {showBatch && lib && (
              <BatchPanel
                cards={[...lib.project, ...lib.shared.filter((c) => !lib.project.some((x) => x.id === c.id))]}
                currentId={voice?.id ?? null}
                currentParams={p}
                defaultPhrase={phrase}
                phraseOptions={speechLines.map((l) => l.original_text)}
                projectId={projectId}
                onStarted={(b, e) => { onStarted(b, e); setShowBatch(false); }}
                onError={(m) => setErr(m)}
                onClose={() => setShowBatch(false)}
              />
            )}
            {running.map((b) => <BatchProgress key={b.id} batch={b} />)}
            {batches.filter((b) => TERMINAL.includes(b.status) && (b.id === draftFilter || b.id === stabilityBatch)).map((b) => <BatchProgress key={b.id} batch={b} />)}

            <div className="ve-drafts-head">
              <b>{tu('s.393b99dec4')}</b>
              <select className="field" value={draftFilter} onChange={(e) => setDraftFilter(e.target.value)} data-testid="ve-draft-filter" aria-label={tu('s.0517763329')}>
                <option value="all">{tu('s.8f9fa73fe8')}{drafts.filter((d) => d.kind !== 'stability').length})</option>
                {batches.map((b) => <option key={b.id} value={b.id}>{b.label} · {b.kind === 'stability' ? tu('s.a680f9f6d6') : tu('s.d691dcf9bd')} ({typeof b.drafts === 'number' ? b.drafts : b.done})</option>)}
              </select>
              {draftFilter !== 'all' && <button type="button" className="btn ghost sm danger" onClick={() => void removeUnpicked(draftFilter)} data-testid="ve-drafts-del-unpicked">{tu('s.116e09b050')}</button>}
            </div>
            {(() => {
              const shown = drafts.filter((d) => (draftFilter === 'all' ? d.kind !== 'stability' : d.batch_id === draftFilter));
              const isStab = draftFilter !== 'all' && shown.every((d) => d.kind === 'stability');
              return shown.length ? (
                <DraftStrip drafts={shown} anchorDraftId={pendingAnchor?.id ?? null} showDrift={isStab} readonly={readonly && false}
                  onAnchor={readonly ? undefined : makeAnchor} onSaveAsVoice={saveDraftAsVoice} onDelete={(d) => void removeDraft(d)} />
              ) : (
                <div className="ve-strip muted" data-testid="ve-strip">{tu('s.7dde92b7fe')}</div>
              );
            })()}

            <h3 style={{ marginTop: 16 }}>{tu('s.c3e43f7e91')}</h3>
            {pendingAnchor ? (
              <div className="ve-anchor pending" data-testid="ve-anchor-pending">
                <div><button type="button" className="icon-btn" onClick={() => anchorPlayer.toggle(pendingAnchor.id, draftAudioUrl(pendingAnchor.id))} aria-label={tu('s.82a6ff97f6')}>▶</button> {tu('s.6068807856')} {pendingAnchor.seed}, {(pendingAnchor.duration_ms / 1000).toFixed(2)} {tu('s.b40bbca36d')} {pendingAnchor.pitch_hz ? tu('t.be2d851cd1', { p0: Math.round(pendingAnchor.pitch_hz) }) : ''}</div>
                <div className="ve-anchor-text">«{pendingAnchor.spoken || pendingAnchor.text}»</div>
                <div className="muted">{tu('s.352e15ea12')}{' '}<button type="button" className="btn ghost sm" onClick={() => setPendingAnchor(null)}>{tu('s.cd92027459')}</button></div>
              </div>
            ) : voice?.anchor ? (
              <div className="ve-anchor" data-testid="ve-anchor">
                <audio controls preload="none" src={editorAnchorUrl(voice.id, voice.version, `${voice.version}-${bust}`)} data-testid="ve-anchor-audio" />
                <div className="ve-anchor-text">«{voice.anchor.text}»</div>
                <div className="muted">{[voice.anchor.seed != null ? `seed ${voice.anchor.seed}` : '', voice.anchor.from || ''].filter(Boolean).join(' · ')}</div>
                {!readonly && <button type="button" className="btn ghost sm" onClick={() => void dropAnchor()} data-testid="ve-anchor-drop">{tu('s.9fd92b4a6d')}</button>}
              </div>
            ) : (
              <div className="muted" data-testid="ve-anchor-none">{tu('s.2ffc74ebbc')}</div>
            )}
            <button type="button" className="btn ghost sm" disabled={!pendingAnchor && !voice?.has_anchor && p.engine === 'fish'} onClick={() => void checkStability()} data-testid="ve-stability"
              title={tu('s.db1e3b5315')}>
              {tu('s.5aa2767014')} {stabilityToken ? tu('s.596684c519') : ''}
            </button>

            {voice && (
              <>
                <h3 style={{ marginTop: 16 }}>{tu('s.c9717889d5')}</h3>
                <ol className="ve-versions" data-testid="ve-versions">
                  {voice.history.slice().reverse().map((h) => (
                    <li key={h.v} className={h.current ? 'current' : ''} data-testid={`ve-version-${h.v}`}>
                      <b>v{h.v}</b> <span className="muted">{h.note || ''}{h.created_at ? ` · ${formatRuDateTime(h.created_at)}` : ''}</span>
                      {h.current ? <span className="badge ok">{tu('s.99e3a858b6')}</span>
                        : !readonly && <button type="button" className="btn ghost sm" onClick={() => void rollback(h.v)} data-testid={`ve-rollback-${h.v}`}>{tu('s.c7aaa96778')}</button>}
                    </li>
                  ))}
                </ol>
              </>
            )}
            {!!voice?.assigned?.length && (
              <div className="muted" data-testid="ve-assigned">{tu('s.d6c8369cb7')} {voice.assigned.map((a) => `${a.character_name} (${a.project_name})`).join(', ')}</div>
            )}
          </section>
        </div>

        <div className="ve-actions">
          {!readonly && <button type="button" className="btn primary" disabled={busy || (!dirty && !isNew)} onClick={() => void save()} data-testid="ve-save">
            {isNew ? tu('s.879bbb932a') : tu('t.99a75e2fe9', { p0: (voice ? Math.max(...voice.history.map((h) => h.v)) : 0) + 1 })}
          </button>}
          {voice && <button type="button" className="btn" onClick={() => void duplicate()} data-testid="ve-duplicate">{tu('s.c9a3458cb5')}</button>}
          {voice && <a className="btn ghost" href={editorExportUrl(voice.id)} download data-testid="ve-export">{tu('s.5ba2dad57f')}</a>}
          {voice && <button type="button" className="btn ghost" disabled={dirty} title={dirty ? tu('s.46e4f90770') : tu('s.aa6b4ee6ed')} onClick={() => setAssignOpen(true)} data-testid="ve-assign">{tu('s.630e419115')}</button>}
        </div>
        {voice && (
          <AssignDialog open={assignOpen} voiceId={voice.id} voiceName={voice.name} voiceRef={`${voice.id}@v${voice.version}`} projectId={projectId}
            onClose={() => setAssignOpen(false)} onDone={(m) => { setAssignOpen(false); setMsg(m); void load(); }} />
        )}
        {runner.dialog}
      </div>
    </AppShell>
  );
}
