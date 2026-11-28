import { useEffect, useMemo, useState } from 'react';
import { api } from '@/api/client';
import {
  copyReferenceFrom,
  createCharacter,
  listVoiceLibrary,
  patchCharacter,
  previewSpeaker,
  previewVoice,
  speakerPreviewUrl,
  uploadReference,
  type VoiceLibrary, ReferenceTooLongError } from '@/api/production';
import type { Project, ProjectDetail, Voice } from '@/types/models';
import { AppShell, DefaultActions, EngineSideFooter } from '@/components/Chrome';
import LineMiniPlayer from '@/components/LineMiniPlayer';
import VoiceCards from '@/components/VoiceCards';
import FishVoicesBlock from '@/components/FishVoicesBlock';
import { ISearch, IPlus, IPlay, ICheck, IInfo, IUpload } from '@/components/Icons';
import { useAppState } from '@/store/AppState';
import { voiceProblem, voiceSummary, VOICE_DEFAULTS } from '@/lib/voice-modes';

const NEW_CHAR = '__new__';

/** do_utra #4: a recording longer than 15 s → its best 3–15 s (the profile lets you move the cut). */
async function uploadTrimmed(pid: string, cid: string, file: File, transcript?: string) {
  try {
    return await uploadReference(pid, cid, file, transcript);
  } catch (e) {
    if (!(e instanceof ReferenceTooLongError)) throw e;
    return uploadReference(pid, cid, file, transcript, false, { trim_auto: true });
  }
}

export default function Voices() {
  const [lib, setLib] = useState<VoiceLibrary>({ presets: [], cloned: [] });
  const [projects, setProjects] = useState<Project[]>([]);
  const [q, setQ] = useState('');
  const [gender, setGender] = useState('all');
  const [style, setStyle] = useState('all');
  const [temp, setTemp] = useState<number>(VOICE_DEFAULTS.temperature);
  const [topP, setTopP] = useState<number>(VOICE_DEFAULTS.top_p);
  const [seed, setSeed] = useState<number>(VOICE_DEFAULTS.seed);
  const [transcript, setTranscript] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [cloneProject, setCloneProject] = useState('');
  const [cloneName, setCloneName] = useState('');
  // pc-run-fixes-6 (manual §11 #9): attach the reference to an existing character, not only a new one
  const [cloneTarget, setCloneTarget] = useState('');
  const [cloneChars, setCloneChars] = useState<ProjectDetail['characters']>([]);
  const [assign, setAssign] = useState<Voice | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [previewOf, setPreviewOf] = useState<string | null>(null);
  const [cloneUrls, setCloneUrls] = useState<Record<string, string>>({});
  const { status } = useAppState();

  async function reload() {
    const [voices, projs] = await Promise.all([listVoiceLibrary(), api.listProjects()]);
    setLib(voices);
    setProjects(projs);
    if (!cloneProject && projs[0]) setCloneProject(projs[0].id);
  }
  useEffect(() => { void reload(); }, []);
  useEffect(() => {
    setCloneTarget('');
    if (!cloneProject) { setCloneChars([]); return; }
    let cancelled = false;
    void api.getProject(cloneProject)
      .then((d) => { if (!cancelled) setCloneChars(d.characters); })
      .catch(() => { if (!cancelled) setCloneChars([]); });
    return () => { cancelled = true; };
  }, [cloneProject]);

  const all = [...lib.presets, ...lib.cloned];
  const styles = Array.from(new Set(all.flatMap((v) => v.style_tags)));
  const filtered = useMemo(() => {
    return all.filter((v) => {
      if (q && !v.name.toLowerCase().includes(q.toLowerCase())) return false;
      if (gender !== 'all' && v.gender !== gender) return false;
      if (style !== 'all' && !v.style_tags.includes(style)) return false;
      return true;
    });
  }, [all, q, gender, style]);
  const presets = filtered.filter((v) => v.kind === 'preset');
  const cloned = filtered.filter((v) => v.kind === 'cloned');

  async function onPreviewPreset(v: Voice) {
    setMsg('Готовлю образец…');
    try {
      await previewSpeaker(v.id);
      setPreviewOf(v.id);
      setMsg(null);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось сгенерировать образец');
    }
  }

  // pc-run-fixes-6 (blocker 1): a cloned voice can be heard too (same phrase as the presets' wizard)
  async function onPreviewClone(v: Voice & { project_id?: string; character_id?: string }) {
    if (!v.project_id || !v.character_id) return;
    setMsg('Готовлю образец…');
    try {
      const r = await previewVoice({ mode: 'clone', project_id: v.project_id, character_id: v.character_id });
      setCloneUrls((m) => ({ ...m, [v.id]: r.url }));
      setMsg(null);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось сгенерировать образец');
    }
  }

  async function saveClone() {
    if (!file || !cloneProject || !cloneTarget || (cloneTarget === NEW_CHAR && !cloneName.trim())) return;
    setMsg('Сохраняю…');
    try {
      if (cloneTarget !== NEW_CHAR) {
        const cur = cloneChars.find((c) => c.id === cloneTarget);
        await patchCharacter(cloneProject, cloneTarget, {
          voice_profile: { ...(cur?.voice_profile || {}), mode: 'clone', temperature: temp, top_p: topP, seed },
        });
        await uploadTrimmed(cloneProject, cloneTarget, file, transcript || undefined);
        setMsg(`Запись прикреплена к персонажу «${cur?.name ?? ''}»`);
        setFile(null);
        await reload();
        return;
      }
      const ch = await createCharacter(cloneProject, {
        name: cloneName.trim(),
        voice_profile: { mode: 'clone', temperature: temp, top_p: topP, seed },
      });
      if (!ch?.id) throw new Error('не удалось создать персонажа');
      await uploadTrimmed(cloneProject, ch.id, file, transcript || undefined);
      setMsg(`Создан персонаж «${ch.name ?? cloneName.trim()}» с этим голосом`);
      setCloneTarget('');
      setFile(null);
      setCloneName('');
      await reload();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'ошибка сохранения');
    }
  }

  return (
    <AppShell
      dataScreen="voices"
      title={<div><h1 style={{ fontSize: 20 }}>Библиотека голосов</h1><div className="muted">Мои голоса, Fish Drama 3, пресеты Qwen и клоны</div></div>}
      actions={<DefaultActions />}
      sideFooter={<EngineSideFooter status={status} showVersion />}
    >
      <div className="page" data-testid="voices-page">
        <VoiceCards projects={projects} />
        <FishVoicesBlock projects={projects} />
        <div className="voices-layout">
          <div style={{ minWidth: 0 }}>
            <div className="toolbar">
              <label className="search"><ISearch size={14} /><input placeholder="Поиск голосов..." value={q} onChange={(e) => setQ(e.target.value)} data-testid="voices-search" /></label>
              <label>Пол
                <select value={gender} onChange={(e) => setGender(e.target.value)} style={{ marginLeft: 6, width: 120 }} data-testid="voices-gender">
                  <option value="all">Все</option>
                  <option value="female">Женский</option>
                  <option value="male">Мужской</option>
                  <option value="child">Детский</option>
                </select>
              </label>
              <label>Стиль
                <select value={style} onChange={(e) => setStyle(e.target.value)} style={{ marginLeft: 6, width: 140 }} data-testid="voices-style">
                  <option value="all">Все</option>
                  {styles.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            </div>
            <h3 style={{ margin: '8px 0' }}>Пресетные голоса <span className="badge">{presets.length}</span></h3>
            <div className="voice-grid">
              {presets.map((v) => (
                <VoiceCard key={v.id} voice={v} previewSrc={previewOf === v.id ? speakerPreviewUrl(v.id) : null} onPreview={() => void onPreviewPreset(v)} onAssign={() => setAssign(v)} />
              ))}
            </div>
            <h3 style={{ margin: '18px 0 8px' }}>Клонированные голоса <span className="badge">{cloned.length}</span></h3>
            <div className="voice-grid">
              {cloned.map((v) => (
                <VoiceCard key={v.id} voice={v} previewSrc={cloneUrls[v.id] ?? null} onPreview={() => void onPreviewClone(v)} onAssign={() => setAssign(v)} />
              ))}
              <button className="create-card" type="button" style={{ minHeight: 180 }} onClick={() => document.getElementById('clone-file')?.click()} data-testid="new-clone-card">
                <IPlus size={20} />
                Новый клонированный голос
                <div className="muted" style={{ fontWeight: 400, fontSize: 12 }}>Загрузите аудио в боковой панели</div>
              </button>
            </div>
          </div>
          <aside className="clone-panel" data-testid="clone-panel">
            <h3>Клонировать голос <IInfo size={13} /></h3>
            <div className="muted" style={{ margin: '8px 0' }}>1. Загрузите аудио<br />3–15 сек, чистая речь, без музыки и шумов</div>
            <div className="drop">
              <IUpload /> {file ? file.name : 'Загрузите 3–15 сек чистого аудио'}
              <br />MP3, WAV, M4A до 10 МБ
              <div>
                <input id="clone-file" type="file" accept=".wav,.mp3,.m4a,audio/*" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} data-testid="clone-file" />
                <button className="btn primary sm" type="button" style={{ marginTop: 8 }} onClick={() => document.getElementById('clone-file')?.click()} data-testid="clone-pick">Выбрать файл</button>
              </div>
            </div>
            <label className="muted" style={{ display: 'block', margin: '12px 0 6px' }}>Проект
              <select className="field" value={cloneProject} onChange={(e) => setCloneProject(e.target.value)} data-testid="clone-project">
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            <label className="muted" style={{ display: 'block', margin: '8px 0 6px' }}>Персонаж
              <select className="field" value={cloneTarget} onChange={(e) => setCloneTarget(e.target.value)} data-testid="clone-target">
                {/* review #5: a voice never silently creates a character — choose whom it is for */}
                <option value="">— кому назначить? —</option>
                {cloneChars.map((c) => <option key={c.id} value={c.id}>{c.name}{voiceProblem(c.voice_profile as never) ? ' — без голоса' : ''}</option>)}
                <option value={NEW_CHAR}>+ Новый персонаж в пьесе…</option>
              </select>
            </label>
            {cloneTarget === NEW_CHAR && (
              <label className="muted" style={{ display: 'block', margin: '8px 0 6px' }}>Имя нового персонажа
                <input className="field" value={cloneName} onChange={(e) => setCloneName(e.target.value)} data-testid="clone-name" />
              </label>
            )}
            <div className="muted" style={{ margin: '12px 0 6px' }}>2. Транскрипция (опционально)</div>
            <textarea className="field" rows={3} placeholder="Введите текст, соответствующий речи в аудио…" value={transcript} onChange={(e) => setTranscript(e.target.value)} data-testid="clone-transcript" />
            <div className="muted" style={{ textAlign: 'right', fontSize: 11 }}>{transcript.length} / 500</div>
            <div className="muted" style={{ margin: '12px 0 6px' }}>3. Параметры генерации</div>
            <div className="slider"><span>Seed</span><input type="range" min={0} max={99999} value={seed} onChange={(e) => setSeed(+e.target.value)} /><b className="val">{seed}</b></div>
            <div className="slider"><span>Temperature</span><input type="range" min={0} max={1.5} step={0.01} value={temp} onChange={(e) => setTemp(+e.target.value)} /><b className="val">{temp.toFixed(2)}</b></div>
            <div className="slider"><span>Top P</span><input type="range" min={0} max={1} step={0.01} value={topP} onChange={(e) => setTopP(+e.target.value)} /><b className="val">{topP.toFixed(2)}</b></div>
            <button
              className="btn primary"
              type="button"
              style={{ width: '100%', marginTop: 10 }}
              data-testid="clone-save"
              disabled={!file || !cloneProject || !cloneTarget || (cloneTarget === NEW_CHAR && !cloneName.trim())}
              title={!file ? 'выберите аудиофайл' : !cloneTarget ? 'выберите, кому назначить запись' : cloneTarget === NEW_CHAR && !cloneName.trim() ? 'введите имя нового персонажа' : 'Сохранить профиль голоса'}
              onClick={() => void saveClone()}
            >
              {cloneTarget === NEW_CHAR ? 'Создать персонажа с этим голосом' : cloneTarget ? `Назначить «${cloneChars.find((c) => c.id === cloneTarget)?.name ?? ''}»` : 'Сохранить профиль голоса'}
            </button>
            {msg && <div className="muted" style={{ marginTop: 8 }} data-testid="clone-msg">{msg}</div>}
          </aside>
        </div>
        {assign && (
          <AssignDialog
            voice={assign}
            projects={projects}
            onClose={() => setAssign(null)}
            onAssigned={() => { setAssign(null); setMsg('Голос назначен'); void reload(); }}
          />
        )}
      </div>
    </AppShell>
  );
}

function VoiceCard({ voice, previewSrc, onPreview, onAssign, clonePlay }: {
  voice: Voice & { project_id?: string; character_id?: string };
  previewSrc: string | null;
  onPreview: () => void;
  onAssign: () => void;
  clonePlay?: boolean;
}) {
  const colors: Record<string, string> = { female: '#c084fc', male: '#7dd3fc', child: '#f9a8d4', other: '#a3a3a3' };
  return (
    <article className="voice-card" data-testid={`voice-card-${voice.id}`}>
      <div className="who">
        <span className="avatar-lg geo" style={{ ['--g' as string]: colors[voice.gender], width: 48, height: 48, fontSize: 16 }}>
          {voice.name.slice(0, 1)}
        </span>
        <div><b>{voice.name}</b></div>
      </div>
      {previewSrc ? (
        <LineMiniPlayer src={previewSrc} durationSec={null} seed={voice.wave_seed} height={28} testId={`voice-preview-${voice.id}`} />
      ) : (
        <div className="muted" style={{ height: 28 }} />
      )}
      <div className="tags">{voice.style_tags.map((t) => <span key={t} className="tag">{t}</span>)}</div>
      <div className="voice-actions">
        <button className="btn sm" type="button" data-testid={`voice-play-${voice.id}`} onClick={onPreview} title={clonePlay ? 'Назначить / открыть' : 'Прослушать пробную фразу'}><IPlay size={11} /></button>
        <button className="btn primary sm" type="button" data-testid={`voice-assign-${voice.id}`} onClick={onAssign}><ICheck size={12} /> Назначить</button>
      </div>
    </article>
  );
}

function AssignDialog({ voice, projects, onClose, onAssigned }: {
  voice: Voice & { project_id?: string; character_id?: string; project_name?: string };
  projects: Project[];
  onClose: () => void;
  onAssigned: () => void;
}) {
  const [pid, setPid] = useState(projects[0]?.id ?? '');
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [cid, setCid] = useState('');
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!pid) return;
    // pc-run-fixes-6 (manual §11 #7): no silent pick of the first character
    setCid('');
    setDetail(null);
    // a slower answer for a previously chosen project must not overwrite this one
    let cancelled = false;
    void api.getProject(pid).then((d) => { if (!cancelled) setDetail(d); });
    return () => { cancelled = true; };
  }, [pid]);
  // characters still without a voice first
  const options = [...(detail?.characters ?? [])].sort(
    (a, b) => Number(!voiceProblem(a.voice_profile as never)) - Number(!voiceProblem(b.voice_profile as never)));
  const target = options.find((c) => c.id === cid);
  const willWrite = voice.kind === 'preset'
    ? `Готовый голос · ${voice.name}`
    : `Голос по образцу · запись «${voice.name}»${voice.project_name ? ` из проекта «${voice.project_name}»` : ''} и её текст`;
  async function assign() {
    if (!pid || !cid) return;
    setErr(null);
    try {
      const vp: Record<string, unknown> = { ...(target?.voice_profile || {}) };
      if (voice.kind === 'preset') {
        vp.mode = 'custom_voice';
        vp.qwen_speaker = voice.id;
        vp.name = voice.name;
        await patchCharacter(pid, cid, { voice_profile: vp });
      } else if (voice.project_id && voice.character_id) {
        // pc-run-fixes-6 (manual §11 #8): really copy the reference file and its transcript
        await copyReferenceFrom(pid, cid, { project_id: voice.project_id, character_id: voice.character_id });
      } else {
        throw new Error('у этого голоса нет записи-образца');
      }
      onAssigned();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'не удалось назначить');
    }
  }
  return (
    <div className="prod-dialog" data-testid="assign-dialog">
      <div className="box">
        <h3>Назначить «{voice.name}»</h3>
        <label>Проект
          <select className="field" value={pid} onChange={(e) => setPid(e.target.value)} data-testid="assign-project">
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label style={{ display: 'block', marginTop: 8 }}>Персонаж
          <select className="field" value={cid} onChange={(e) => setCid(e.target.value)} data-testid="assign-character">
            <option value="">— выберите персонажа —</option>
            {options.map((c) => (
              <option key={c.id} value={c.id}>{c.name} — {voiceProblem(c.voice_profile as never) ? 'без голоса' : voiceSummary(c.voice_profile as never)}</option>
            ))}
          </select>
        </label>
        <div className="muted" style={{ marginTop: 8 }} data-testid="assign-will-write">
          Будет записано: {willWrite}{target && !voiceProblem(target.voice_profile as never) ? ` (вместо «${voiceSummary(target.voice_profile as never)}»)` : ''}
        </div>
        {err && <div className="err" role="alert" data-testid="assign-error">{err}</div>}
        <div className="row">
          <button className="btn" type="button" onClick={onClose}>Отмена</button>
          <button className="btn primary" type="button" data-testid="assign-confirm" disabled={!cid} title={!cid ? 'выберите персонажа' : undefined} onClick={() => void assign()}>Назначить</button>
        </div>
      </div>
    </div>
  );
}
