import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { takeFacts } from '@/lib/take-label';
import AddScenesDialog from '@/components/AddScenesDialog';
import { usePaidGenerate } from '@/lib/usePaidGenerate';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import {
  createCharacter,
  lineDurationSec,
  missingVoicesOf,
  patchCharacter,
  patchLine,
  patchProjectSettings,
  selectTake,
  labelTake,
  pinTake,
  startRecheck,
  getRecheck,
  type RecheckState,
  takeAudioUrl,
  type GenPreset,
  type MissingVoice,
} from '@/api/production';
import type { Line, LineTake, ProjectDetail } from '@/types/models';
import { garbleReason, isGarbleSuspect, isOldVoiceTake, linesWord, voiceProblem, voiceSummary } from '@/lib/voice-modes';
import { formatRuDateTime } from '@/lib/dates';
import { getJob } from '@/api/timeline';
import { LINE_STATE_LABEL, jobPollDelay, listActiveJobs, readyCount, type EnrichedJob, type LimitInfo, type LineState } from '@/api/production';
import { rangeSelect } from '@/lib/rangeSelect';
import LimitDialog from '@/components/LimitDialog';
import MarkupText from '@/components/MarkupText';
import ExportDialog from '@/components/ExportDialog';
import { APP_NAV, HelpButton, ThemeToggle, Bell, Brand } from '@/components/Chrome';
import LineMiniPlayer, { linePlayerSrc } from '@/components/LineMiniPlayer';
import XaiMarkupLauncher from '@/components/xai/XaiMarkupLauncher';
import {
  IPlay, IPause, ICheck, IClock, IRefresh, IDice, IDownload, ISettings,
  ISpark, IUpload, IChevronDown, IMore, ICopy, ILink, ITrash,
  IXmark, IFile, ISpeaker, IFilter, IPlus, IMic, IWarn,
} from '@/components/Icons';
import { formatClock } from '@/lib/format';
import { Avatar } from '@/components/Avatar';
import { characterAvatarUrl } from '@/api/production';
import { useAppState } from '@/store/AppState';
import { rememberProject } from '@/lib/last-project';
import { getTempo, setTempo, tempoLabel, type TempoState } from '@/api/tempo';
import TempoSelect from '@/components/TempoSelect';
import PlaybackRateControl from '@/components/PlaybackRateControl';

function StatusIcon({ status, reason, pending }: { status: Line['status']; reason?: string; pending?: string }) {
  // pc8: a line the job limit did not send is not a synthesis error
  if (pending === 'limit' && status !== 'ready') return <span title={reason || 'не отправлено: лимит задания Runpod'} className="line-state-badge st-not_sent" data-testid="line-not-sent">не отправлено (лимит)</span>;
  if (status === 'ready') return <span title="готово" className="ok"><ICheck size={14} /></span>;
  if (status === 'draft') return <span title="черновик" style={{ color: 'var(--muted)' }}>черновик</span>;
  if (status === 'marked') return <span title="размечено" style={{ color: 'var(--cyan)' }}>размечено</span>;
  if (status === 'stale') return <span title="требует перегенерации" style={{ color: 'var(--amber)' }}>устарело</span>;
  if (status === 'queued') return <span title="в очереди" style={{ color: 'var(--cyan)' }}><IClock size={14} /></span>;
  if (status === 'generating') return <span title="генерация" style={{ color: 'var(--accent-hot)' }}><IRefresh size={14} /></span>;
  if (status === 'error') return <span title={reason ? 'ошибка: ' + reason : 'ошибка'} data-testid="line-error" style={{ color: 'var(--red)' }}>ошибка</span>;
  if (status === 'skipped') return <span title="нечего произносить — синтез пропущен" style={{ color: 'var(--muted)' }}>пропуск</span>;
  return <span>{status}</span>;
}

function clipForLine(detail: ProjectDetail, lineId: string) {
  for (const tr of detail.tracks || []) {
    const c = (tr.clips || []).find((x) => x.line_id === lineId);
    if (c) return c;
  }
  return null;
}

function charName(detail: ProjectDetail, cid: string | null) {
  return detail.characters.find((c) => c.id === cid)?.name ?? '—';
}

function lineCountOf(detail: ProjectDetail, cid: string | null) {
  return detail.lines.filter((l) => (l.character_id ?? null) === cid).length;
}

export default function Editor({ mode = 'text' }: { mode?: 'text' | 'preview' }) {
  const { id = '' } = useParams();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const { status, settings } = useAppState();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [tab, setTab] = useState<'text' | 'diff' | 'preview'>(mode === 'preview' ? 'preview' : 'text');
  const [sel, setSel] = useState<string | null>(params.get('line'));
  // pc-run-fixes #7: row ▶ plays the line through the right mini-player.
  const [playReq, setPlayReq] = useState<number | null>(null);
  const [miniPlaying, setMiniPlaying] = useState(false);
  const [sceneId, setSceneId] = useState<string | null>(null);
  const [charFilter, setCharFilter] = useState<string | null>(null);
  // pc-run-fixes-6 (blocker 2): «Подозрение на брак» filter; ?filter=garble opens it.
  const [garbleOnly, setGarbleOnly] = useState(params.get('filter') === 'garble');
  const [recheck, setRecheck] = useState<RecheckState | null>(null);
  const [missing, setMissing] = useState<MissingVoice[] | null>(null);
  const [force, setForce] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [addScenes, setAddScenes] = useState(false);
  const paidGen = usePaidGenerate();
  const [menu, setMenu] = useState<{ x: number; y: number; line: Line } | null>(null);
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const checkAnchor = useRef<string | null>(null); // pc8: Shift range selection anchor
  const [lineStates, setLineStates] = useState<Record<string, LineState>>({}); // pc8: per-line job states
  const [limitInfo, setLimitInfo] = useState<LimitInfo | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [editText, setEditText] = useState('');
  const [toast, setToast] = useState<string | null>(null);
  // Yuzi #7: the toast follows the job — «Озвучиваю сцену… готово 4 из 6» → «Готово: 6 из 6» → closes itself
  const jobWatch = useRef(0);
  useEffect(() => () => { jobWatch.current += 1; }, []);
  const [scope, setScope] = useState<'line' | 'character'>('line');
  const [instruct, setInstruct] = useState('');
  const [temp, setTemp] = useState(0.65);
  const [topP, setTopP] = useState(0.9);
  const [speed, setSpeed] = useState(1);
  const [seed, setSeed] = useState<number | null>(null);
  const [presetName, setPresetName] = useState('');
  const lineRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const [tempo, setTempoSt] = useState<TempoState | null>(null);
  const reload = useCallback(async () => {
    if (!id) return;
    const next = await api.getProject(id);
    setDetail(next);
    getTempo(id).then(setTempoSt).catch(() => undefined);
  }, [id]);
  async function changeTempo(level: 'scene' | 'line', t: number | null, ids: string | string[]) {
    try {
      setTempoSt(await setTempo(id, level, t, ids));
      setToast(level === 'scene' ? `Темп сцены: ${t == null ? 'как у проекта' : tempoLabel(t)}` : `Темп реплик (${Array.isArray(ids) ? ids.length : 1}): ${t == null ? 'как у сцены' : tempoLabel(t)}`);
    } catch (e) {
      setToast(e instanceof Error ? e.message : 'темп не сохранён');
    }
  }

  useEffect(() => {
    if (id) rememberProject(id);
    void reload();
  }, [id, reload]);

  // pc-run-fixes-10 G: after a page reload, re-attach to this project's running job (progress again)
  useEffect(() => {
    if (!id) return;
    let alive = true;
    listActiveJobs(id).then((jobs) => {
      const j = jobs[0];
      if (!alive || !j) return;
      const sc = (['line', 'scene', 'character', 'project'] as const).find((k) => k === (j as { scope?: string }).scope) || 'line';
      void followJob(j.id, sc, Number((j as { total_count?: number }).total_count) || Object.keys(j.line_states || {}).length || 1);
    }).catch(() => { /* nothing to follow */ });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    const q = params.get('line');
    if (q) setSel(q);
  }, [params]);

  const scrolledForSel = useRef<string | null>(null);
  const pendingReveal = useRef<string | null>(null);
  const scrollToLine = useCallback((lineId: string) => {
    const el = lineRefs.current[lineId];
    if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    return Boolean(el);
  }, []);
  // Scroll to a line only when the user (or ?line=) changes the selection — never
  // when a queue poll reloads `detail` and statuses update in place.
  useEffect(() => {
    if (!sel) {
      scrolledForSel.current = null;
      return;
    }
    if (scrolledForSel.current === sel) return;
    if (scrollToLine(sel)) scrolledForSel.current = sel;
  }, [sel, detail, scrollToLine]);
  useEffect(() => {
    const id = pendingReveal.current;
    if (!id) return;
    if (scrollToLine(id)) pendingReveal.current = null;
  }, [detail, sceneId, scrollToLine]);

  const busy = Boolean(
    detail?.lines.some((l) => l.status === 'queued' || l.status === 'generating'),
  );
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(() => { void reload(); }, 1500);
    return () => window.clearInterval(t);
  }, [busy, reload]);

  useEffect(() => {
    if (!detail) return;
    if (!sceneId && detail.scenes[0]) setSceneId(detail.scenes[0].id);
  }, [detail, sceneId]);

  const selected = detail?.lines.find((l) => l.id === sel) ?? null;
  useEffect(() => {
    if (!selected) return;
    setInstruct(selected.params?.instruct || '');
    if (selected.seed != null) setSeed(selected.seed);
    if (selected.params?.temperature != null) setTemp(selected.params.temperature);
    if (selected.params?.top_p != null) setTopP(selected.params.top_p);
    if (selected.params?.rate != null) setSpeed(selected.params.rate);
  }, [selected?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const sceneLines = useMemo(() => {
    if (!detail) return [];
    return detail.lines.filter((l) => {
      if (sceneId && l.scene_id !== sceneId) return false;
      if (charFilter && l.character_id !== charFilter) return false;
      if (garbleOnly && !isGarbleSuspect(l)) return false;
      return true;
    });
  }, [detail, sceneId, charFilter, garbleOnly]);
  const currentSceneLineIds = useMemo(
    () => (detail && sceneId ? detail.lines.filter((l) => l.scene_id === sceneId).map((l) => l.id) : []),
    [detail, sceneId],
  );
  const allLineIds = useMemo(() => (detail ? detail.lines.map((l) => l.id) : []), [detail]);
  const currentVoicingId = useMemo(() => {
    const rows = detail?.lines ?? [];
    const active: LineState[] = ['runpod_queue', 'runpod_wait_net', 'synth', 'check'];
    const inFlight = (l: Line) => active.includes(lineStates[l.id]) || l.status === 'generating';
    const queued = (l: Line) => lineStates[l.id] === 'queued' || l.status === 'queued';
    return (rows.find(inFlight) || rows.find(queued))?.id ?? null;
  }, [detail, lineStates]);
  function revealCurrentLine() {
    if (!currentVoicingId || !detail) return;
    const line = detail.lines.find((l) => l.id === currentVoicingId);
    if (line && line.scene_id !== sceneId) setSceneId(line.scene_id);
    pendingReveal.current = currentVoicingId;
    if (!scrollToLine(currentVoicingId)) return;
    pendingReveal.current = null;
  }
  const garbleCount = (detail?.lines ?? []).filter((l) => (!sceneId || l.scene_id === sceneId) && isGarbleSuspect(l)).length;
  const noVoice = (detail?.characters ?? []).filter((c) => voiceProblem(c.voice_profile as never)
    && (detail?.lines ?? []).some((l) => l.character_id === c.id));

  const pending = sceneLines.filter((l) =>
    l.status === 'queued' || l.status === 'generating' || l.status === 'stale' || l.status === 'draft' || l.status === 'marked',
  ).length;
  const selectedIds = Object.entries(checked).filter(([, v]) => v).map(([k]) => k);
  const presets: GenPreset[] = ((detail?.project.settings as unknown as { presets?: GenPreset[] })?.presets) || [];

  async function saveParams(target: 'line' | 'character' = scope) {
    if (!detail || !selected) return;
    const params = { ...(selected.params || {}), instruct, temperature: temp, top_p: topP, rate: speed, seed };
    if (target === 'line') {
      const line = await patchLine(id, selected.id, { params, seed });
      setDetail((d) => d ? { ...d, lines: d.lines.map((l) => l.id === line.id ? { ...l, ...line, duration_sec: l.duration_sec } : l) } : d);
    } else if (selected.character_id) {
      const ch = detail.characters.find((c) => c.id === selected.character_id);
      if (!ch) return;
      const vp = { ...ch.voice_profile, temperature: temp, top_p: topP, rate: speed, seed: seed ?? ch.voice_profile.seed };
      await patchCharacter(id, ch.id, { voice_profile: vp, default_instruct: instruct });
      await reload();
    }
  }

  async function generate(scopeKind: 'line' | 'scene' | 'character' | 'project', targetIds: string[], force = false) {
    if (selected && ((scopeKind === 'line' && targetIds.includes(selected.id)) || scopeKind === 'scene')) {
      try { await saveParams(scope); } catch { /* still enqueue */ }
    }
    setMissing(null);
    try {
      const title = { line: targetIds.length > 1 ? `Озвучить ${targetIds.length} реплик` : 'Озвучить реплику', scene: 'Озвучить всю сцену', character: 'Озвучить реплики персонажа', project: 'Озвучить всю пьесу' }[scopeKind];
      const job = await paidGen.run(id, scopeKind, targetIds, force, true, title);
      if (!job) { setToast('Отменено — ничего не отправлено'); return; }
      const n = scopeLineCount(scopeKind, targetIds) || job.total_count || targetIds.length || 1;
      if (job?.id) void followJob(job.id, scopeKind, n);
    } catch (e) {
      const m = missingVoicesOf(e);
      if (!m) throw e;
      setMissing(m.characters);
    }
    await reload();
  }

  function scopeLineCount(kind: 'line' | 'scene' | 'character' | 'project', ids: string[]): number {
    const all = detail?.lines || [];
    if (kind === 'line') return ids.length;
    if (kind === 'scene') return all.filter((l) => ids.length === 0 || ids.includes(l.scene_id)).length;
    if (kind === 'character') return all.filter((l) => l.character_id && ids.includes(l.character_id)).length;
    return all.length;
  }

  async function followJob(jobId: string, kind: 'line' | 'scene' | 'character' | 'project', n: number) {
    const token = ++jobWatch.current;
    const what = { line: n > 1 ? 'реплики' : 'реплику', scene: 'сцену', character: 'реплики персонажа', project: 'пьесу' }[kind];
    setToast(`Озвучиваю ${what}… готово 0 из ${n}`);
    const started = Date.now();
    let lastDone = -1;
    // pc-run-fixes-10 G: paid jobs are followed to the end (no 30-min cut-off; slower after 30 min)
    while (jobWatch.current === token) {
      let j: EnrichedJob & { progress?: number };
      try { j = (await getJob(jobId)) as EnrichedJob & { progress?: number }; } catch {
        await new Promise((r) => setTimeout(r, 3000));
        continue;
      }
      if (!j || typeof j.status !== 'string') break;
      if (jobWatch.current !== token) return;
      const states = j.line_states || {};
      if (Object.keys(states).length) setLineStates(states);
      const rc = readyCount(states);
      const total = rc.total || n;
      const done = rc.total ? rc.ready : (j.status === 'done' ? n : Math.min(n, Math.round((Number(j.progress) || 0) * n)));
      if (j.status === 'done') { setToast(`Готово: ${done} из ${total}`); break; }
      if (j.status === 'partial') {
        if (j.limit_info?.stopped) {
          setLimitInfo(j.limit_info);
          setToast(`Лимит задания: озвучено ${j.limit_info.done} из ${j.limit_info.total}`);
        } else setToast(`Готово частично: ${done} из ${total} — не вышли реплики, см. «Очередь»`);
        break;
      }
      if (j.status === 'error') { setToast(`Озвучка не удалась${j.error ? `: ${j.error}` : ''} — см. «Очередь»`); break; }
      if (j.status === 'cancelled') { setToast(j.message ? `Озвучка отменена: ${String(j.message).replace(/^отменено:\s*/, '')}` : 'Озвучка отменена'); break; }
      if ((j.status as string) === 'interrupted') { setToast(`Задание прервано рестартом API — ${j.message || 'ответы RunPod в пути будут применены'}`); break; }
      if (done !== lastDone) { lastDone = done; void reload(); }
      const net = Object.values(states).filter((x) => x === 'runpod_wait_net').length;
      setToast(`Озвучиваю ${what}… ${done} из ${total} готово${net ? ` · ждём ответ RunPod (нет связи) — ${net}` : ''} · можно закрыть страницу`);
      await new Promise((r) => setTimeout(r, jobPollDelay(Date.now() - started)));
    }
    if (jobWatch.current !== token) return;
    void reload();
    window.setTimeout(() => { if (jobWatch.current === token) { setToast(null); setLineStates({}); } }, 4000);
  }

  async function addCharacter() {
    const name = window.prompt('Имя нового персонажа');
    if (!name || !name.trim()) return;
    const c = await createCharacter(id, { name: name.trim() });
    nav(`/project/${id}/character/${c.id}`);
  }

  async function runRecheck() {
    try {
      let st = await startRecheck(id, { scene_id: sceneId || undefined });
      setRecheck(st);
      while (st.state === 'running') {
        await new Promise((r) => window.setTimeout(r, 700));
        st = await getRecheck(id);
        setRecheck(st);
      }
      await reload();
      if (st.suspects.length) setGarbleOnly(true);
    } catch (e) {
      setToast(e instanceof Error ? e.message : 'не удалось перепроверить');
    }
  }

  async function pinLineTake(line: Line, audioPath: string) {
    if (!line.character_id) return;
    try {
      await pinTake(id, line.character_id, { line_id: line.id, audio_path: audioPath });
      setToast('Дубль закреплён как голос персонажа — реплики пойдут от него (клон на Runpod). Прежний образец сохранён.');
      await reload();
    } catch (e) {
      setToast(e instanceof Error ? e.message : 'не удалось закрепить дубль');
    }
  }

  async function pickTake(line: Line, take: LineTake) {
    await selectTake(id, line.id, take.audio_path);
    setToast('Выбран дубль от ' + (take.created_at ? formatRuDateTime(take.created_at) : '—'));
    await reload();
  }

  async function nameTake(line: Line, take: LineTake, label: string) {
    await labelTake(id, line.id, take.audio_path, label);
    await reload();
  }

  async function saveEdit(line: Line) {
    const updated = await patchLine(id, line.id, { marked_text: editText, original_text: editText });
    setEditing(null);
    await reload();
    return updated;
  }

  async function resetAudio(line: Line) {
    if (!confirm('Сбросить аудио этой реплики?')) return;
    await patchLine(id, line.id, { audio_path: null, status: 'marked' });
    await reload();
  }

  async function copyText(line: Line) {
    const text = line.marked_text || line.original_text || '';
    try {
      await navigator.clipboard.writeText(text);
      setToast('Скопировано');
    } catch {
      setToast('Не удалось скопировать');
    }
  }

  function openEdit(line: Line) {
    setSel(line.id);
    setEditing(line.id);
    setEditText(line.marked_text || line.original_text || '');
    setMenu(null);
  }

  async function savePreset() {
    if (!detail || !presetName.trim()) return;
    const item: GenPreset = {
      id: `p-${Date.now()}`,
      name: presetName.trim(),
      instruct, temperature: temp, top_p: topP, speed, seed,
    };
    const settings = { ...(detail.project.settings as object), presets: [...presets, item] };
    await patchProjectSettings(id, settings);
    setPresetName('');
    await reload();
  }

  function applyPreset(p: GenPreset) {
    if (p.instruct != null) setInstruct(p.instruct);
    if (p.temperature != null) setTemp(p.temperature);
    if (p.top_p != null) setTopP(p.top_p);
    if (p.speed != null) setSpeed(p.speed);
    if (p.seed !== undefined) setSeed(p.seed);
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable) return;
      if (!selected || !detail) return;
      if (e.key === 'e' || e.key === 'E' || e.key === 'у' || e.key === 'У') { e.preventDefault(); openEdit(selected); }
      if (e.key === 'r' || e.key === 'R' || e.key === 'к' || e.key === 'К') { e.preventDefault(); void generate('line', [selected.id], true); }
      if (e.key === 'c' || e.key === 'C' || e.key === 'с' || e.key === 'С') { e.preventDefault(); void copyText(selected); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  if (!detail) return <div className="page">Загрузка…</div>;
  const openPreview = mode === 'preview' || tab === 'preview';
  const orphans = lineCountOf(detail, null);

  return (
    <div className="editor-shell" data-screen={openPreview ? 'editor-preview' : 'editor'} data-testid="editor-page">
      <header className="app-header">
        <Brand />
        {openPreview ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1, minWidth: 0 }}>
            <span className="muted">Пьеса: «{detail.project.name}»</span>
          </div>
        ) : (
          <div style={{ fontWeight: 600 }}>Редактор пьесы</div>
        )}
        <div className="header-actions">
          {/* review #12: the same menu as the side nav everywhere, then this play's own screens */}
          {APP_NAV.map((it) => <Link key={it.to} to={it.to} className="muted">{it.label}</Link>)}
          <span className="hdr-sep" aria-hidden>|</span>
          <Link to={`/project/${id}/voices`} className="muted" data-testid="hdr-project-voices">Голоса для сцены</Link>
          <Link to={`/project/${id}/timeline`} className="muted">Таймлайн</Link>
          <button className="btn sm" type="button" onClick={() => setExportOpen(true)} data-testid="editor-export"><IDownload size={13} /> Экспорт</button>
          {openPreview && status?.backend && <span className="chip sm">Движок: {status.backend}{status.qwen_model_size ? ` ${status.qwen_model_size}` : ''}</span>}
          <ThemeToggle />
          <HelpButton />
          <Bell />
          <button className="icon-btn" aria-label="Настройки" title="Настройки" onClick={() => nav('/settings')}><ISettings /></button>
        </div>
      </header>

      {openPreview ? (
        <PreviewBody
          detail={detail}
          lines={sceneLines}
          sel={sel ?? sceneLines[0]?.id ?? ''}
          setSel={setSel}
          setMenu={setMenu}
          onRebuild={(line) => void generate('line', [line.id], true)}
          projectId={id}
        />
      ) : (
        <div className="editor-body">
          <aside className="struct-pane" data-testid="editor-structure">
            <div className="pane-title">Структура</div>
            {detail.acts.length === 0 && detail.scenes.map((s) => (
              <div key={s.id} className={'tree-item' + (s.id === sceneId ? ' active' : '')} onClick={() => { setSceneId(s.id); setCharFilter(null); }} data-testid={`scene-${s.id}`}>
                <span className="dotc" /> {s.title}
              </div>
            ))}
            {detail.acts.map((act) => (
              <div key={act.id}>
                <div className="tree-item"><IChevronDown size={12} /> {act.title}</div>
                {detail.scenes.filter((s) => !s.act_id || s.act_id === act.id).map((s) => (
                  <div key={s.id} className={'tree-item' + (s.id === sceneId ? ' active' : '')} style={{ paddingLeft: 22 }} onClick={() => { setSceneId(s.id); setCharFilter(null); }} data-testid={`scene-${s.id}`}>
                    <span className="dotc" /> {s.title}
                  </div>
                ))}
              </div>
            ))}
            <button type="button" className="btn ghost sm add-scenes-btn" onClick={() => setAddScenes(true)} data-testid="add-scenes-open" title="Добавить сцены из текста или файла — без потери озвученного">
              <IPlus size={12} /> Добавить сцены…
            </button>
            <div className="pane-title" style={{ marginTop: 16 }}>Персонажи</div>
            {detail.characters.map((c) => {
              const n = lineCountOf(detail, c.id);
              const problem = voiceProblem(c.voice_profile as never);
              return (
                <div key={c.id} className={'char-row char-row-2' + (charFilter === c.id ? ' active' : '')} data-testid={`char-row-${c.name}`}>
                  <div className="char-top">
                    <Avatar src={characterAvatarUrl(c.avatar_url)} name={c.name} color={c.color} size="sm" testId={`char-avatar-${c.name}`} />
                    <span className="dotc" style={{ ['--c' as string]: c.color }} />
                    <Link to={`/project/${id}/character/${c.id}`} className="char-name-link" style={{ color: c.color }} title="Открыть профиль: голос и параметры" data-testid={`char-open-${c.name}`}>{c.name}</Link>
                    <span className="count" data-testid={`char-count-${c.name}`}>{linesWord(n)}</span>
                    <button type="button" className={'icon-btn' + (charFilter === c.id ? ' active' : '')} onClick={() => setCharFilter(charFilter === c.id ? null : c.id)} data-testid={`char-filter-${c.name}`} title={`Показать только реплики: ${c.name}`} aria-label={`Только ${c.name}`}><IFilter size={12} /></button>
                  </div>
                  <div className="char-sub">
                    <span className={'char-voice' + (problem ? ' missing' : '')} data-testid={`char-voice-${c.name}`}>{problem ? `⚠ ${problem}` : voiceSummary(c.voice_profile as never)}</span>
                    <Link to={`/project/${id}/character/${c.id}`} className="chip sm" title="Профиль: голос и параметры" aria-label={`Профиль ${c.name}`} data-testid={`char-profile-${c.name}`}><ISpeaker size={11} /> Голос</Link>
                  </div>
                </div>
              );
            })}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 8 }}>
              <button className="btn sm" type="button" onClick={() => void addCharacter()} data-testid="char-add"><IPlus size={12} /> Добавить персонажа</button>
              <Link className="btn sm" to={`/project/${id}/voices`} data-testid="editor-voice-setup"><IMic size={12} /> Голоса для сцены</Link>
            </div>
            {orphans > 0 && (
              <div className="char-row"><span className="dotc" style={{ background: '#6b717a' }} /> Прочие <span className="count">{linesWord(orphans)}</span></div>
            )}
          </aside>

          <section className="editor-main">
            <div className="editor-tabs">
              <button className={'tab' + (tab === 'text' ? ' active' : '')} type="button" onClick={() => setTab('text')}>Текст</button>
              <button className="tab" type="button" onClick={() => nav(`/project/${id}/diff`)}>Diff</button>
              <button className="tab" type="button" onClick={() => nav(`/project/${id}/preview`)}>Предпросмотр</button>
              <div className="actions">
                <button className="btn sm" type="button" onClick={() => nav('/import')} data-testid="editor-import" title="Мастер нового проекта: импорт другого текста"><IUpload size={13} /> Новый проект</button>
                <XaiMarkupLauncher projectId={id} lineIds={currentSceneLineIds} allLineIds={allLineIds} scope="scene" allowScopeSelect allowModeSelect mode="full" label="Авторазметка" className="btn sm" onApplied={() => void reload()} autoOpen={params.get('confirm') === '1'} />
                <button className="btn primary sm" type="button" data-testid="editor-gen-scene" onClick={() => void generate('scene', sceneId ? [sceneId] : [])}><IPlay size={12} /> Озвучить сцену</button>
              </div>
            </div>
            {settings && !settings.tts_garble_check_enabled && (
              <div className="notice-bar warn" data-testid="garble-off-notice">
                <IWarn size={13} /> {settings.tts_validate_enabled === false
                  ? 'Проверка брака выключена: неудачные дубли (тишина, обрыв, каша) не отмечаются.'
                  : 'Детектор «каши» выключен: отмечаются только тишина и обрывы, невнятная речь — нет.'}
                <Link to="/settings" data-testid="garble-off-settings">Включить в Настройках</Link>
              </div>
            )}
            {noVoice.length > 0 && (
              <div className="notice-bar warn" data-testid="no-voice-notice">
                <IWarn size={13} /> Без голоса: {noVoice.map((c) => c.name).join(', ')} — их реплики не озвучатся, пока не выбран голос.
                <Link to={`/project/${id}/voices`}>Настроить голоса</Link>
              </div>
            )}
            {missing && (
              <div className="notice-bar warn" data-testid="missing-voice-block" role="alert">
                <IWarn size={13} /> Озвучка не запущена — не задан голос: {missing.map((m) => (
                  <Link key={m.character_id} to={`/project/${id}/character/${m.character_id}`} style={{ marginRight: 6 }}>{m.name} ({m.problem})</Link>
                ))}
                <button className="icon-btn" type="button" aria-label="Скрыть" onClick={() => setMissing(null)}><IXmark size={12} /></button>
              </div>
            )}
            <div className="notice-bar tempo-row" data-testid="scene-tempo-bar">
              <PlaybackRateControl testId="editor-rate" />
              {sceneId && tempo && (
                <TempoSelect label="Темп сцены (экспорт)" testId="scene-tempo" value={tempo.scenes[sceneId] ?? null}
                  inheritLabel="как у проекта" inherited={tempo.project} onChange={(t) => void changeTempo('scene', t, sceneId)} />
              )}
              {sceneId && (
                <Link className="btn ghost sm" to={`/project/${id}/timeline?scene=${sceneId}`} data-testid="open-in-timeline" title="Таймлайн только с репликами этой сцены">Открыть в таймлайне</Link>
              )}
            </div>
            <div className="notice-bar" data-testid="line-filters">
              {currentVoicingId && (
                <button type="button" className="btn ghost sm" data-testid="show-current-line"
                  title="Прокрутить к реплике, которая сейчас в очереди или озвучивается"
                  onClick={revealCurrentLine}>Показать текущую реплику</button>
              )}
              <button type="button" className={'chip sm' + (garbleOnly ? ' active' : '')} onClick={() => setGarbleOnly((v) => !v)} data-testid="filter-garble" disabled={!garbleOnly && garbleCount === 0} title="Реплики, где проверка забраковала все попытки">
                Подозрение на брак ({garbleCount})
              </button>
              <button type="button" className="btn ghost sm" data-testid="recheck-scene" disabled={recheck?.state === 'running'} onClick={() => void runRecheck()} title={settings?.tts_garble_check_enabled ? 'Проверить уже озвученные реплики сцены: тишина, обрыв, «каша» (распознаванием)' : 'Проверить уже озвученные реплики сцены: тишина и обрывы (детектор «каши» выключен)'}>
                {recheck?.state === 'running' ? `Проверяю… ${recheck.done} из ${recheck.total}` : 'Перепроверить сцену'}
              </button>
              {recheck?.state === 'done' && (
                <span className="muted" data-testid="recheck-result" style={{ fontSize: 12 }}>
                  Проверено {recheck.done} из {recheck.total}: {recheck.suspects.length ? `подозрений ${recheck.suspects.length}` : 'брака не найдено'}
                </span>
              )}
              {charFilter && (
                <span className="filter-banner" data-testid="char-filter-banner">
                  Показаны только реплики: {charName(detail, charFilter)}
                  <button type="button" className="btn ghost sm" onClick={() => setCharFilter(null)} data-testid="char-filter-reset">Сбросить</button>
                </span>
              )}
            </div>
            {selectedIds.length > 0 && (
              <div className="prod-mass" data-testid="mass-actions">
                <span className="muted">Выбрано: {selectedIds.length}</span>
                <button className="btn sm primary" type="button" data-testid="mass-generate" title="Озвучить все отмеченные реплики, включая уже готовые" onClick={() => void generate('line', selectedIds, true)}>Озвучить выбранные ({selectedIds.length})</button>
                <button className="btn ghost sm" type="button" data-testid="mass-clear" onClick={() => { setChecked({}); checkAnchor.current = null; }}>Снять отметки</button>
                <button className="btn sm" type="button" data-testid="mass-reset" data-action="reset-audio" onClick={() => { if (confirm('Сбросить аудио выбранных реплик?')) void Promise.all(selectedIds.map((lid) => patchLine(id, lid, { audio_path: null, status: 'marked' }))).then(reload); }}>Сбросить аудио</button>
                <XaiMarkupLauncher projectId={id} lineIds={selectedIds} allLineIds={allLineIds} scope="selection" mode="selection-only" label="Разметить xAI" className="btn sm" onApplied={() => void reload()} />
              </div>
            )}
            <div className="line-list" data-testid="line-list">
              {sceneLines.map((l, i) => {
                const ch = charName(detail, l.character_id);
                const dur = lineDurationSec(l) ?? clipForLine(detail, l.id)?.duration ?? null;
                const color = detail.characters.find((c) => c.id === l.character_id)?.color ?? '#c4b5fd';
                return (
                  <div
                    key={l.id}
                    ref={(el) => { lineRefs.current[l.id] = el; }}
                    className={'line-row prod-line-row' + (sel === l.id ? ' sel' : '')}
                    onClick={() => setSel(l.id)}
                    onContextMenu={(e) => { e.preventDefault(); setSel(l.id); setMenu({ x: e.clientX, y: e.clientY, line: l }); }}
                    data-testid={`editor-line-${l.id}`}
                    data-character={ch}
                  >
                    <input type="checkbox" checked={!!checked[l.id]} onChange={() => { /* handled in onClick (needs shiftKey) */ }}
                      onClick={(e) => {
                        e.stopPropagation();
                        const value = (e.currentTarget as HTMLInputElement).checked;
                        const order = sceneLines.map((x) => x.id);
                        const anchor = checkAnchor.current; const shift = e.shiftKey; // read now: the updater runs later
                        setChecked((s) => rangeSelect(order, s, anchor, l.id, value, shift));
                        checkAnchor.current = l.id;
                      }}
                      title="Shift+щелчок — отметить диапазон" data-testid={`line-check-${l.id}`} aria-label="Выбрать реплику" />
                    <span className="ln">{i + 1}</span>
                    <button
                      type="button"
                      className="play-mini"
                      disabled={!l.audio_path}
                      title={l.audio_path ? (sel === l.id && miniPlaying ? 'Пауза' : 'Прослушать в панели справа') : 'нет аудио'}
                      aria-label={sel === l.id && miniPlaying ? 'Пауза' : 'Прослушать'}
                      data-testid={`line-play-${l.id}`}
                      data-playing={sel === l.id && miniPlaying ? 'true' : 'false'}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (sel !== l.id) setMiniPlaying(false);
                        setSel(l.id);
                        setPlayReq((n) => (n ?? 0) + 1);
                      }}
                    >
                      {sel === l.id && miniPlaying ? <IPause size={11} /> : <IPlay size={11} />}
                    </button>
                    <div className="prod-line-meta" style={{ ['--char-color' as string]: color }}>
                      <span className="prod-char-name" data-testid="editor-line-character" style={{ color }}>
                        <Avatar src={characterAvatarUrl(detail.characters.find((c) => c.id === l.character_id)?.avatar_url)} name={ch} color={color} size="sm" testId={`line-avatar-${l.id}`} />
                        {ch}
                      </span>
                      {editing === l.id ? (
                        <textarea className="field" rows={2} value={editText} onChange={(e) => setEditText(e.target.value)} onBlur={() => void saveEdit(l)} onClick={(e) => e.stopPropagation()} data-testid="line-edit" />
                      ) : (
                        <MarkupText text={l.marked_text || l.original_text} />
                      )}
                      {isOldVoiceTake(l, detail?.characters.find((c) => c.id === l.character_id)) && (
                        <span className="old-voice-badge" data-testid={`line-old-voice-${l.id}`} title="Эта реплика озвучена до смены голоса персонажа. Дубль сохранён; переозвучьте, если нужно.">сделано старой версией голоса</span>
                      )}
                    </div>
                    <span className="prod-duration">{dur != null ? formatClock(dur, 2) : '—'}</span>
                    <span className="line-status" data-testid={`line-status-${l.id}`}>
                      {isGarbleSuspect(l)
                        ? <span className="garble-badge" data-testid={`line-garble-${l.id}`} title={garbleReason(l)}>брак?</span>
                        : lineStates[l.id] && lineStates[l.id] !== 'ready'
                          ? <span className={`line-state-badge st-${lineStates[l.id]}`} data-testid={`line-state-${l.id}`} data-state={lineStates[l.id]}>{LINE_STATE_LABEL[lineStates[l.id]]}</span>
                          : <StatusIcon status={l.status} reason={l.params?.tts_error} pending={(l.params as { tts_pending?: string } | undefined)?.tts_pending} />}
                    </span>
                    <button type="button" className="icon-btn" aria-label="Меню реплики" data-testid={`line-menu-${l.id}`} onClick={(e) => { e.stopPropagation(); setSel(l.id); const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); setMenu({ x: r.right, y: r.bottom, line: l }); }}><IMore size={14} /></button>
                  </div>
                );
              })}
            </div>
            <div className="editor-foot">
              <span>{linesWord(sceneLines.length)} · <span className="warn">{pending} ожидающих</span></span>
            </div>
          </section>

          <aside className="gen-pane" data-testid="generation-pane">
            <h3><ISpark size={14} /> Генерация</h3>
            {selected && (
              <>
                <LineMiniPlayer
                  src={linePlayerSrc(id, selected)}
                  durationSec={lineDurationSec(selected) ?? clipForLine(detail, selected.id)?.duration}
                  seed={selected.seed ?? 1}
                  showDownload
                  testId="line-mini-player"
                  playRequest={playReq}
                  onPlayRequestHandled={() => setPlayReq(null)}
                  onPlayingChange={setMiniPlaying}
                />
                {tempo && (() => {
                  const marked = Object.keys(checked).filter((k) => checked[k]);
                  const targets = marked.length > 1 && marked.includes(selected.id) ? marked : [selected.id];
                  const sceneT = tempo.scenes[selected.scene_id] ?? tempo.project;
                  return (
                    <div className="tempo-row" style={{ margin: '6px 0' }}>
                      <TempoSelect label={targets.length > 1 ? `Темп отмеченных (${targets.length})` : 'Темп реплики'} testId="line-tempo"
                        value={tempo.lines[selected.id] ?? null} inheritLabel="как у сцены" inherited={sceneT}
                        onChange={(t) => void changeTempo('line', t, targets)} />
                    </div>
                  );
                })()}
                <label>Персонаж</label>
                <div className="field" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span className="dotc" style={{ background: detail.characters.find((c) => c.id === selected.character_id)?.color }} />
                  {charName(detail, selected.character_id)}
                </div>
                {(() => {
                  const c = detail.characters.find((x) => x.id === selected.character_id);
                  return c ? <div className={'char-voice' + (voiceProblem(c.voice_profile as never) ? ' missing' : '')} data-testid="selected-voice">{voiceSummary(c.voice_profile as never)} · <Link to={`/project/${id}/character/${c.id}`}>изменить</Link></div> : null;
                })()}
                {selected.status === 'error' && selected.params?.tts_error && (
                  <div className="error-detail" data-testid="selected-error">{isGarbleSuspect(selected) ? 'Подозрение на брак. ' : ''}{selected.params.tts_error}</div>
                )}
                <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>Сохранять параметры ниже:</div>
                <div className="prod-scope">
                  <button type="button" className={'chip' + (scope === 'line' ? ' active' : '')} data-testid="scope-line" onClick={() => setScope('line')}>для этой реплики</button>
                  <button type="button" className={'chip' + (scope === 'character' ? ' active' : '')} data-testid="scope-character" onClick={() => setScope('character')} disabled={!selected.character_id} title={!selected.character_id ? 'у реплики нет персонажа' : undefined}>для персонажа</button>
                </div>
                <label>Инструкция (Instruct)</label>
                <textarea className="field" rows={3} value={instruct} onChange={(e) => setInstruct(e.target.value)} data-testid="param-instruct" />
                <div className="muted" style={{ textAlign: 'right', fontSize: 11 }}>{instruct.length} / 500</div>
                <div className="muted" style={{ marginTop: 10 }}>Параметры</div>
                <div className="slider"><span className="muted">Temperature</span><input type="range" min={0} max={1.5} step={0.01} value={temp} onChange={(e) => setTemp(+e.target.value)} data-testid="param-temp" /><b className="val">{temp.toFixed(2)}</b></div>
                <div className="slider"><span className="muted">Top-p</span><input type="range" min={0} max={1} step={0.01} value={topP} onChange={(e) => setTopP(+e.target.value)} data-testid="param-topp" /><b className="val">{topP.toFixed(2)}</b></div>
                <div className="slider"><span className="muted">Speed</span><input type="range" min={0.5} max={1.5} step={0.01} value={speed} onChange={(e) => setSpeed(+e.target.value)} data-testid="param-speed" /><b className="val">{speed.toFixed(2)}</b></div>
                <label>Seed</label>
                <div className="seed-row">
                  <input className="field" value={seed ?? ''} onChange={(e) => setSeed(e.target.value === '' ? null : Number(e.target.value) || 0)} data-testid="param-seed" />
                  <button className="icon-btn" type="button" aria-label="Случайный seed" title="Случайный seed" data-testid="seed-random" onClick={() => setSeed(Math.floor(Math.random() * 999999))}><IDice /></button>
                  <button className="icon-btn" type="button" aria-label="Seed последней генерации" title="Взять seed последней генерации" data-testid="seed-last" onClick={() => setSeed(selected.seed)} disabled={selected.seed == null}><IRefresh /></button>
                </div>
                <button className="btn sm" type="button" data-testid="save-params" onClick={() => void saveParams()}>Сохранить параметры</button>
                <div className="prod-preset-row">
                  {presets.map((p) => (
                    <button key={p.id} type="button" className="chip" onClick={() => applyPreset(p)} data-testid={`preset-${p.id}`}>{p.name}</button>
                  ))}
                </div>
                <div className="seed-row">
                  <input className="field" placeholder="Имя пресета" value={presetName} onChange={(e) => setPresetName(e.target.value)} data-testid="preset-name" />
                  <button className="btn sm" type="button" data-testid="preset-add" disabled={!presetName.trim()} title={!presetName.trim() ? 'введите имя пресета' : 'Сохранить пресет'} onClick={() => void savePreset()}>+ Новый пресет</button>
                </div>
                <div className="gen-group" data-testid="gen-group">
                  <div className="muted" style={{ fontSize: 12 }}>Озвучить</div>
                  {selectedIds.length >= 2 && (
                    <button className="btn primary" type="button" data-testid="generate-marked" title="Все отмеченные галочками реплики, включая уже готовые" onClick={() => void generate('line', selectedIds, true)}><IPlay size={12} /> Озвучить отмеченные ({selectedIds.length})</button>
                  )}
                  <button className={selectedIds.length >= 2 ? 'btn' : 'btn primary'} type="button" data-testid="generate-selected" title="Только реплику под курсором" onClick={() => void generate('line', [selected.id], force)}><IPlay size={12} /> Эту реплику</button>
                  <button className="btn" type="button" data-testid="gen-character" disabled={!selected.character_id} onClick={() => selected.character_id && void generate('character', [selected.character_id], force)}><IPlay size={12} /> Все реплики персонажа «{charName(detail, selected.character_id)}»</button>
                  <button className="btn" type="button" data-testid="start-build" onClick={() => void generate('scene', sceneId ? [sceneId] : [], force)}><IPlay size={12} /> Всю сцену</button>
                  <label className="check" style={{ fontSize: 12 }} title="Без галочки уже готовые реплики не пересобираются">
                    <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} data-testid="gen-force" /> Переозвучить заново (даже готовые)
                  </label>
                  <button className="btn ghost sm" type="button" data-testid="batch-generate" onClick={() => void generate('project', [], force)}><ISpark size={12} /> Вся пьеса</button>
                </div>
                <LineDetails detail={detail} line={selected} projectId={id} onPickTake={(t) => void pickTake(selected, t)} onPinTake={(ap) => void pinLineTake(selected, ap)} onLabelTake={(t, label) => void nameTake(selected, t, label)} />
              </>
            )}
            {!selected && selectedIds.length >= 2 && (
              <div className="gen-group" data-testid="gen-group">
                <button className="btn primary" type="button" data-testid="generate-marked" title="Все отмеченные галочками реплики, включая уже готовые" onClick={() => void generate('line', selectedIds, true)}><IPlay size={12} /> Озвучить отмеченные ({selectedIds.length})</button>
              </div>
            )}
            {!selected && <div className="muted">Выберите реплику</div>}
          </aside>
        </div>
      )}

      {menu && (
        <>
          <div className="prod-menu-backdrop" onClick={() => setMenu(null)} />
          <div className="ctx-menu" style={{ position: 'fixed', left: menu.x, top: menu.y }} data-testid="line-context-menu">
            <button type="button" data-testid="menu-listen" disabled={!menu.line.audio_path} title={!menu.line.audio_path ? 'нет аудио' : 'Прослушать'} onClick={() => { setSel(menu.line.id); setMenu(null); }}><IPlay size={13} /> Прослушать</button>
            <button type="button" data-testid="menu-edit" onClick={() => openEdit(menu.line)}>Редактировать разметку (E)</button>
            <button type="button" data-testid="menu-rebuild" onClick={() => { void generate('line', [menu.line.id], true); setMenu(null); }}><IRefresh size={13} /> Пересобрать только эту (R)</button>
            <div style={{ padding: '4px 8px' }}>
              <XaiMarkupLauncher projectId={id} lineIds={[menu.line.id]} allLineIds={allLineIds} scope="selection" mode="selection-only" label="Точечная xAI-разметка (M)" className="btn sm" onApplied={() => { setMenu(null); void reload(); }} />
            </div>
            <button type="button" data-testid="menu-copy" onClick={() => { void copyText(menu.line); setMenu(null); }}><ICopy size={13} /> Копировать (C)</button>
            <ClipLink detail={detail} line={menu.line} projectId={id} onDone={() => setMenu(null)} />
            <button type="button" data-testid="menu-reset" data-action="reset-audio-line" onClick={() => { void resetAudio(menu.line); setMenu(null); }}><ITrash size={13} /> Сбросить аудио</button>
          </div>
        </>
      )}

      <ExportDialog projectId={id} open={exportOpen} onClose={() => setExportOpen(false)} />
      {paidGen.dialog}
      {limitInfo && (
        <LimitDialog info={limitInfo} onClose={() => setLimitInfo(null)}
          onSendRest={() => { const ids = limitInfo.remaining_ids; setLimitInfo(null); void generate('line', ids, true); }}
          onSettings={() => nav('/settings?tab=general')} />
      )}
      {addScenes && detail && (
        <AddScenesDialog detail={detail} currentSceneId={sceneId ?? undefined} onClose={() => setAddScenes(false)}
          onDone={(m, first) => { setAddScenes(false); setToast(m); void reload().then(() => { if (first) setSceneId(first); }); }} />
      )}
      {toast && (
        <div className="toast" data-testid="editor-toast">
          <ISpark /> {toast}
          <button className="icon-btn" type="button" onClick={() => setToast(null)}><IXmark /></button>
        </div>
      )}
    </div>
  );
}

function ClipLink({ detail, line, projectId, onDone }: { detail: ProjectDetail; line: Line; projectId: string; onDone: () => void }) {
  const clip = clipForLine(detail, line.id);
  if (!clip) {
    return <button type="button" disabled title="клип ещё не создан — сгенерируйте реплику">Привязать к таймлайну</button>;
  }
  return (
    <Link to={`/project/${projectId}/timeline?clip=${clip.id}`} className="btn sm" data-testid="menu-clip" onClick={onDone} style={{ display: 'flex' }}>
      <ILink size={13} /> Перейти к клипу
    </Link>
  );
}

function TakeLabel({ take, i, onSave }: { take: LineTake; i: number; onSave?: (label: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [v, setV] = useState(take.label || '');
  useEffect(() => { setV(take.label || ''); }, [take.label]);
  if (!onSave) return take.label ? <b data-testid={`take-label-${i}`}>{take.label}</b> : null;
  if (!editing) {
    return (
      <button type="button" className="link-btn take-label" onClick={() => setEditing(true)} data-testid={`take-label-${i}`} title="Подписать дубль">
        {take.label ? <b>{take.label}</b> : <span className="dim">+ подпись</span>}
      </button>
    );
  }
  const save = () => { setEditing(false); if (v.trim() !== (take.label || '')) onSave(v.trim()); };
  return (
    <input className="field sm" autoFocus maxLength={80} value={v} placeholder="Подпись дубля" data-testid={`take-label-input-${i}`}
      onChange={(e) => setV(e.target.value)} onBlur={save}
      onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') { setV(take.label || ''); setEditing(false); } }} />
  );
}

function TakesList({ line, projectId, onPick, onPin, onLabel }: { line: Line; projectId: string; onPick: (t: LineTake) => void; onPin?: (t: LineTake) => void; onLabel?: (t: LineTake, label: string) => void }) {
  const takes = ((line.params as { takes?: LineTake[] } | undefined)?.takes ?? []).filter((t) => t && t.audio_path);
  if (takes.length < 2) return null;
  return (
    <div data-testid="line-takes">
      <div className="muted" style={{ marginTop: 12 }}>ДУБЛИ ({takes.length})</div>
      <div className="takes-list">
        {takes.map((t, i) => {
          const current = t.audio_path === line.audio_path;
          return (
            <div key={t.audio_path} className="take-row" data-testid={`take-${i}`}>
              <span>{i + 1}.</span>
              <span className="take-what">
                <TakeLabel take={t} i={i} onSave={onLabel ? (label) => onLabel(t, label) : undefined} />
                <span className="muted take-facts" data-testid={`take-facts-${i}`}>{[...takeFacts(t), t.created_at ? formatRuDateTime(t.created_at) : '', t.duration_sec ? `${t.duration_sec.toFixed(1)} с` : ''].filter(Boolean).join(' · ')}</span>
              </span>
              <audio controls preload="none" src={takeAudioUrl(projectId, line.id, t.audio_path)} />
              {current
                ? <span className="badge ok" data-testid={`take-current-${i}`}>текущий</span>
                : <button className="btn sm" type="button" onClick={() => onPick(t)} data-testid={`take-pick-${i}`}>Выбрать</button>}
              {onPin && <button className="btn ghost sm" type="button" onClick={() => onPin(t)} data-testid={`take-pin-${i}`} title="Этот дубль станет образцом голоса персонажа (клон на Runpod); прежний образец сохранится">Закрепить как голос</button>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function LineDetails({ detail, line, projectId, onPickTake, onPinTake, onLabelTake }: { detail: ProjectDetail; line: Line; projectId: string; onPickTake?: (t: LineTake) => void; onPinTake?: (audioPath: string) => void; onLabelTake?: (t: LineTake, label: string) => void }) {
  const clip = clipForLine(detail, line.id);
  const path = line.audio_path || clip?.audio_path;
  const dur = lineDurationSec(line) ?? clip?.duration;
  return (
    <div data-testid="line-details">
      <div className="muted" style={{ marginTop: 12 }}>ДЕТАЛИ СТРОКИ</div>
      <div className="muted" style={{ marginTop: 8 }}>ПРИВЯЗКА К ТАЙМЛАЙНУ</div>
      {clip
        ? <div>Клип · {formatClock(clip.start_time, 3)} · {formatClock(clip.duration, 3)}{' '}<Link to={`/project/${projectId}/timeline?clip=${clip.id}`} data-testid="details-clip-link">Перейти к клипу</Link></div>
        : <div className="dim">Клип ещё не создан</div>}
      <div className="muted" style={{ marginTop: 12 }}>АУДИО ФАЙЛ</div>
      <div className="prod-path" data-testid="audio-path">{path || 'Нет аудио'}</div>
      {dur != null && <div className="dim">{dur} сек</div>}
      {line.seed != null && <div className="dim">seed: {line.seed}</div>}
      {onPickTake && <TakesList line={line} projectId={projectId} onPick={onPickTake} onPin={onPinTake ? (t) => onPinTake(t.audio_path) : undefined} onLabel={onLabelTake} />}
      {onPinTake && line.audio_path && line.character_id && (
        <button className="btn ghost sm" type="button" style={{ marginTop: 8 }} data-testid="line-pin-take" onClick={() => onPinTake(line.audio_path!)} title="Рецепт Drama 3: удачный дубль закрепляется как образец, и все реплики персонажа идут от него (клон на Runpod). Прежний образец сохранится.">
          Закрепить дубль как голос персонажа
        </button>
      )}
      <button
        className="btn sm"
        type="button"
        style={{ marginTop: 10 }}
        data-testid="show-file"
        disabled={!path}
        title={!path ? 'нет аудиофайла' : 'Скопировать путь'}
        onClick={() => { if (path) void navigator.clipboard.writeText(path); }}
      >
        <IFile size={13} /> Показать файл
      </button>
    </div>
  );
}

function PreviewBody({
  detail, lines, sel, setSel, setMenu, onRebuild, projectId,
}: {
  detail: ProjectDetail;
  lines: Line[];
  sel: string;
  setSel: (id: string) => void;
  setMenu: (v: { x: number; y: number; line: Line } | null) => void;
  onRebuild: (line: Line) => void;
  projectId: string;
}) {
  const selected = lines.find((l) => l.id === sel) ?? lines[0];
  const { status: previewStatus } = useAppState();
  const ch = (cid: string | null) => detail.characters.find((c) => c.id === cid);
  return (
    <div className="preview-layout">
      <aside className="struct-pane">
        {detail.acts.map((act) => (
          <div key={act.id}>
            <div className="tree-item">{act.title}</div>
            {detail.scenes.filter((s) => !s.act_id || s.act_id === act.id).map((s) => (
              <div key={s.id} className="tree-item" style={{ paddingLeft: 22 }}>{s.title}</div>
            ))}
          </div>
        ))}
      </aside>
      <section className="editor-main">
        <div className="line-list">
          {lines.map((l, i) => (
            <div
              key={l.id}
              className={'line-row' + (sel === l.id ? ' sel' : '')}
              onClick={() => setSel(l.id)}
              onContextMenu={(e) => { e.preventDefault(); setSel(l.id); setMenu({ x: e.clientX, y: e.clientY, line: l }); }}
              data-testid={`preview-line-${l.id}`}
              data-character={ch(l.character_id)?.name}
            >
              <span className="ln">{i + 1}</span>
              <div>
                <div className="prod-char-name">{ch(l.character_id)?.name ?? '—'}</div>
                <MarkupText text={l.marked_text || l.original_text} />
              </div>
              <span className="line-status"><StatusIcon status={l.status} reason={l.params?.tts_error} /></span>
            </div>
          ))}
        </div>
      </section>
      <aside className="gen-pane">
        {selected && (
          <>
            <div className="muted">Реплика</div>
            <h3>{ch(selected.character_id)?.name ?? '—'}</h3>
            <MarkupText text={selected.marked_text || selected.original_text} />
            <LineMiniPlayer
              src={linePlayerSrc(projectId, selected)}
              durationSec={lineDurationSec(selected) ?? clipForLine(detail, selected.id)?.duration}
              seed={selected.seed ?? 1}
              showDownload
              testId="preview-mini-player"
            />
            {previewStatus?.backend && <div className="muted">Движок: {previewStatus.backend}</div>}
            <button className="btn" type="button" data-testid="preview-rebuild" onClick={() => onRebuild(selected)}><IRefresh size={13} /> Пересобрать только эту</button>
          </>
        )}
      </aside>
    </div>
  );
}
