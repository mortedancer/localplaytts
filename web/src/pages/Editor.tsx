import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import {
  enqueueGenerate,
  lineDurationSec,
  patchCharacter,
  patchLine,
  patchProjectSettings,
  type GenPreset,
} from '@/api/production';
import type { Line, ProjectDetail } from '@/types/models';
import MarkupText from '@/components/MarkupText';
import ExportDialog from '@/components/ExportDialog';
import { HelpButton, ThemeToggle, Bell, Brand } from '@/components/Chrome';
import LineMiniPlayer, { linePlayerSrc } from '@/components/LineMiniPlayer';
import XaiMarkupLauncher from '@/components/xai/XaiMarkupLauncher';
import {
  IPlay, IPause, ICheck, IClock, IRefresh, IDice, IDownload, ISettings,
  ISpark, IUpload, IChevronDown, IMore, ICopy, ILink, ITrash,
  IXmark, IFile, ISpeaker,
} from '@/components/Icons';
import { formatClock } from '@/lib/format';
import { useAppState } from '@/store/AppState';
import { rememberProject } from '@/lib/last-project';

function StatusIcon({ status, reason }: { status: Line['status']; reason?: string }) {
  if (status === 'ready') return <span title="готово" className="ok"><ICheck size={14} /></span>;
  if (status === 'draft') return <span title="черновик" style={{ color: 'var(--muted)' }}>черновик</span>;
  if (status === 'marked') return <span title="размечено" style={{ color: 'var(--cyan)' }}>размечено</span>;
  if (status === 'stale') return <span title="требует перегенерации" style={{ color: 'var(--amber)' }}>устарело</span>;
  if (status === 'queued') return <span title="в очереди" style={{ color: 'var(--cyan)' }}><IClock size={14} /></span>;
  if (status === 'generating') return <span title="генерация" style={{ color: 'var(--accent-hot)' }}><IRefresh size={14} /></span>;
  if (status === 'error') return <span title={reason ? 'ошибка: ' + reason : 'ошибка'} data-testid="line-error" style={{ color: 'var(--red)' }}>!</span>;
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
  const { status } = useAppState();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [tab, setTab] = useState<'text' | 'diff' | 'preview'>(mode === 'preview' ? 'preview' : 'text');
  const [sel, setSel] = useState<string | null>(params.get('line'));
  // pc-run-fixes #7: row ▶ plays the line through the right mini-player.
  const [playReq, setPlayReq] = useState<number | null>(null);
  const [miniPlaying, setMiniPlaying] = useState(false);
  const [sceneId, setSceneId] = useState<string | null>(null);
  const [charFilter, setCharFilter] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [menu, setMenu] = useState<{ x: number; y: number; line: Line } | null>(null);
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [editText, setEditText] = useState('');
  const [toast, setToast] = useState<string | null>(null);
  const [scope, setScope] = useState<'line' | 'character'>('line');
  const [instruct, setInstruct] = useState('');
  const [temp, setTemp] = useState(0.65);
  const [topP, setTopP] = useState(0.9);
  const [speed, setSpeed] = useState(1);
  const [seed, setSeed] = useState<number | null>(null);
  const [presetName, setPresetName] = useState('');
  const lineRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const reload = useCallback(async () => {
    if (!id) return;
    const next = await api.getProject(id);
    setDetail(next);
  }, [id]);

  useEffect(() => {
    if (id) rememberProject(id);
    void reload();
  }, [id, reload]);

  useEffect(() => {
    const q = params.get('line');
    if (q) setSel(q);
  }, [params]);

  useEffect(() => {
    if (!sel) return;
    const el = lineRefs.current[sel];
    if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [sel, detail]);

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
      return true;
    });
  }, [detail, sceneId, charFilter]);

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
    if (selected && (scopeKind === 'line' || scopeKind === 'scene')) {
      try { await saveParams(scope); } catch { /* still enqueue */ }
    }
    const job = await enqueueGenerate(id, scopeKind, targetIds, force);
    setToast(`Задача ${job.id} в очереди`);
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
          <Link to="/" className="muted">Проекты</Link>
          <Link to="/import" className="muted">Импорт</Link>
          <Link to="/voices" className="muted">Голоса</Link>
          <Link to="/queue" className="muted">Очередь</Link>
          <Link to={`/project/${id}/timeline`} className="muted">Таймлайн</Link>
          <Link to="/settings" className="muted">Настройки</Link>
          <Link to="/about" className="muted">О приложении</Link>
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
            <div className="pane-title" style={{ marginTop: 16 }}>Персонажи</div>
            {detail.characters.map((c) => {
              const n = lineCountOf(detail, c.id);
              return (
                <div key={c.id} className={'char-row' + (charFilter === c.id ? ' active' : '')} data-testid={`char-row-${c.name}`}>
                  <button type="button" className="char-row" style={{ flex: 1, border: 0, background: 'transparent', color: 'inherit', cursor: 'pointer' }} onClick={() => setCharFilter(charFilter === c.id ? null : c.id)} data-testid={`char-filter-${c.name}`}>
                    <span className="dotc" style={{ ['--c' as string]: c.color }} />
                    <span style={{ color: c.color }}>{c.name}</span>
                    <span className="count" data-testid={`char-count-${c.name}`}>{n} строк</span>
                  </button>
                  <Link to={`/project/${id}/character/${c.id}`} title="Профиль" aria-label={`Профиль ${c.name}`} data-testid={`char-profile-${c.name}`}><ISpeaker size={12} /></Link>
                </div>
              );
            })}
            {orphans > 0 && (
              <div className="char-row"><span className="dotc" style={{ background: '#6b717a' }} /> Прочие <span className="count">{orphans} строк</span></div>
            )}
          </aside>

          <section className="editor-main">
            <div className="editor-tabs">
              <button className={'tab' + (tab === 'text' ? ' active' : '')} type="button" onClick={() => setTab('text')}>Текст</button>
              <button className="tab" type="button" onClick={() => nav(`/project/${id}/diff`)}>Diff</button>
              <button className="tab" type="button" onClick={() => nav(`/project/${id}/preview`)}>Предпросмотр</button>
              <div className="actions">
                <button className="btn sm" type="button" onClick={() => nav('/import')} data-testid="editor-import"><IUpload size={13} /> Импорт</button>
                <XaiMarkupLauncher projectId={id} lineIds={[]} mode="full" allowModeSelect label="Авторазметка" className="btn sm" onApplied={() => void reload()} autoOpen={params.get('confirm') === '1'} />
                <button className="btn primary sm" type="button" data-testid="editor-gen-scene" onClick={() => void generate('scene', sceneId ? [sceneId] : [])}><IPlay size={12} /> Сгенерировать сцену</button>
              </div>
            </div>
            {selectedIds.length > 0 && (
              <div className="prod-mass" data-testid="mass-actions">
                <span className="muted">Выбрано: {selectedIds.length}</span>
                <button className="btn sm" type="button" data-testid="mass-generate" onClick={() => void generate('line', selectedIds, false)}>Сгенерировать</button>
                <button className="btn sm" type="button" data-testid="mass-reset" data-action="reset-audio" onClick={() => { if (confirm('Сбросить аудио выбранных реплик?')) void Promise.all(selectedIds.map((lid) => patchLine(id, lid, { audio_path: null, status: 'marked' }))).then(reload); }}>Сбросить аудио</button>
                <XaiMarkupLauncher projectId={id} lineIds={selectedIds} mode="selection-only" label="Разметить xAI" className="btn sm" onApplied={() => void reload()} />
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
                    <input type="checkbox" checked={!!checked[l.id]} onChange={(e) => { e.stopPropagation(); setChecked((s) => ({ ...s, [l.id]: e.target.checked })); }} data-testid={`line-check-${l.id}`} aria-label="Выбрать реплику" />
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
                      <span className="prod-char-name" data-testid="editor-line-character" style={{ color }}>{ch}</span>
                      {editing === l.id ? (
                        <textarea className="field" rows={2} value={editText} onChange={(e) => setEditText(e.target.value)} onBlur={() => void saveEdit(l)} onClick={(e) => e.stopPropagation()} data-testid="line-edit" />
                      ) : (
                        <MarkupText text={l.marked_text || l.original_text} />
                      )}
                    </div>
                    <span className="prod-duration">{dur != null ? formatClock(dur, 2) : '—'}</span>
                    <span className="line-status" data-testid={`line-status-${l.id}`}><StatusIcon status={l.status} reason={l.params?.tts_error} /></span>
                    <button type="button" className="icon-btn" aria-label="Меню реплики" data-testid={`line-menu-${l.id}`} onClick={(e) => { e.stopPropagation(); setSel(l.id); const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); setMenu({ x: r.right, y: r.bottom, line: l }); }}><IMore size={14} /></button>
                  </div>
                );
              })}
            </div>
            <div className="editor-foot">
              <span>{sceneLines.length} строк · <span className="warn">{pending} ожидающих</span></span>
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
                <label>Персонаж</label>
                <div className="field" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span className="dotc" style={{ background: detail.characters.find((c) => c.id === selected.character_id)?.color }} />
                  {charName(detail, selected.character_id)}
                </div>
                <div className="prod-scope">
                  <button type="button" className={'chip' + (scope === 'line' ? ' active' : '')} data-testid="scope-line" onClick={() => setScope('line')}>Для этой реплики</button>
                  <button type="button" className={'chip' + (scope === 'character' ? ' active' : '')} data-testid="scope-character" onClick={() => setScope('character')} disabled={!selected.character_id} title={!selected.character_id ? 'у реплики нет персонажа' : undefined}>Для персонажа</button>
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
                <div className="stack">
                  <button className="btn" type="button" data-testid="rebuild-line" onClick={() => void generate('line', [selected.id], true)}><IRefresh size={13} /> Пересобрать реплику</button>
                  <button className="btn primary" type="button" data-testid="generate-selected" onClick={() => void generate('line', [selected.id], false)}><IPlay size={12} /> Сгенерировать выбранное</button>
                  <button className="btn" type="button" data-testid="batch-generate" onClick={() => void generate('project', [])}><ISpark size={13} /> Пакетная генерация</button>
                  <button className="btn" type="button" data-testid="start-build" onClick={() => void generate('scene', sceneId ? [sceneId] : [], true)}>Запустить сборку</button>
                </div>
                <LineDetails detail={detail} line={selected} projectId={id} />
              </>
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
              <XaiMarkupLauncher projectId={id} lineIds={[menu.line.id]} mode="selection-only" label="Точечная xAI-разметка (M)" className="btn sm" onApplied={() => { setMenu(null); void reload(); }} />
            </div>
            <button type="button" data-testid="menu-copy" onClick={() => { void copyText(menu.line); setMenu(null); }}><ICopy size={13} /> Копировать (C)</button>
            <ClipLink detail={detail} line={menu.line} projectId={id} onDone={() => setMenu(null)} />
            <button type="button" data-testid="menu-reset" data-action="reset-audio-line" onClick={() => { void resetAudio(menu.line); setMenu(null); }}><ITrash size={13} /> Сбросить аудио</button>
          </div>
        </>
      )}

      <ExportDialog projectId={id} open={exportOpen} onClose={() => setExportOpen(false)} />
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

function LineDetails({ detail, line, projectId }: { detail: ProjectDetail; line: Line; projectId: string }) {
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
