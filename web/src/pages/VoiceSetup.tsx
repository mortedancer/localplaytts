/**
 * pc-run-fixes-6: «Персонаж → Голос → Прослушать → Озвучить сцену» (Yuzi's review §4).
 * Four short screens over an existing project; profiles stay for fine-tuning later.
 */
import ReferenceTrim from '@/components/ReferenceTrim';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import {
  createCharacter,
  deleteCharacter,
  missingVoicesOf,
  normalizeReference,
  patchCharacter,
  previewVoice,
  uploadReference,
  type MissingVoice,
  type ReferenceCheck,
  ReferenceTooLongError,
  denoiseReference,
  type TooLongInfo,
  type TrimOptions,
} from '@/api/production';
import { usePaidGenerate } from '@/lib/usePaidGenerate';
import type { Character, ProjectDetail } from '@/types/models';
import { AppShell, DefaultActions, projectNav } from '@/components/Chrome';
import VoicePicker, { ReferenceChecks, VoicePreviewButton, draftFromProfile, type VoiceDraft } from '@/components/VoicePicker';
import VoiceLibrary from '@/components/VoiceLibrary';
import { IArrowLeft, IPlay, IPlus, ITrash } from '@/components/Icons';
import { isGarbleSuspect, linesWord, suggestSpeaker, voiceProblem, voiceSummary } from '@/lib/voice-modes';

const STEPS = ['Персонажи', 'Голос', 'Прослушать', 'Озвучить сцену'] as const;

export default function VoiceSetup() {
  const paidGen = usePaidGenerate();
  const { id = '' } = useParams();
  const nav = useNavigate();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [step, setStep] = useState(0);
  const [drafts, setDrafts] = useState<Record<string, VoiceDraft>>({});
  const [names, setNames] = useState<Record<string, string>>({});
  const [refChecks, setRefChecks] = useState<Record<string, ReferenceCheck | null>>({});
  const [uploading, setUploading] = useState<string | null>(null);
  const [trimFor, setTrimFor] = useState<{ cid: string; file: File; info: TooLongInfo } | null>(null);
  const [newName, setNewName] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [listened, setListened] = useState<Record<string, boolean>>({});
  const [allUrls, setAllUrls] = useState<Record<string, string>>({});
  const [listenBusy, setListenBusy] = useState(false);
  const [sceneId, setSceneId] = useState('');
  const [running, setRunning] = useState(false);
  const [missing, setMissing] = useState<MissingVoice[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [libOpen, setLibOpen] = useState<Record<string, boolean>>({});
  const audios = useRef<Record<string, HTMLAudioElement | null>>({});

  const load = useCallback(async () => {
    const d = await api.getProject(id);
    setDetail(d);
    return d;
  }, [id]);

  useEffect(() => {
    void load().then((d) => {
      const next: Record<string, VoiceDraft> = {};
      const nm: Record<string, string> = {};
      d.characters.forEach((c, i) => {
        const dr = draftFromProfile(c.voice_profile as unknown as Record<string, unknown>);
        // a suggestion, not a silent default: it is shown, can be changed and listened to
        if (dr.mode === 'custom_voice' && !dr.qwen_speaker) dr.qwen_speaker = suggestSpeaker(i);
        next[c.id] = dr;
        nm[c.id] = c.name;
      });
      setDrafts(next);
      setNames(nm);
      setSceneId((s) => s || d.scenes[0]?.id || '');
    });
  }, [load]);

  const chars = detail?.characters ?? [];
  const countOf = (cid: string) => (detail?.lines ?? []).filter((l) => l.character_id === cid).length;
  const hasRef = (c: Character) => Boolean(c.voice_profile?.reference_audio_path);

  async function saveCharacters() {
    if (!detail) return;
    for (const c of detail.characters) {
      const n = (names[c.id] ?? c.name).trim();
      if (n && n !== c.name) await patchCharacter(id, c.id, { name: n });
    }
  }

  async function saveVoices() {
    const d = await load();
    for (const c of d.characters) {
      const dr = drafts[c.id];
      if (!dr) continue;
      const vp = {
        ...(c.voice_profile || {}),
        mode: dr.mode,
        qwen_speaker: dr.mode === 'custom_voice' ? dr.qwen_speaker || null : (c.voice_profile?.qwen_speaker ?? null),
        voice_description: dr.voice_description || null,
        reference_transcript: dr.reference_transcript || null,
      };
      await patchCharacter(id, c.id, { voice_profile: vp });
    }
    await load();
  }

  async function go(to: number) {
    setMsg(null);
    try {
      if (step === 0 && to > 0) await saveCharacters();
      if (step === 1 && to > 1) await saveVoices();
      setStep(to);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось сохранить');
    }
  }

  async function addCharacter() {
    const n = newName.trim();
    if (!n) return;
    const c = await createCharacter(id, { name: n });
    setNewName('');
    setNames((m) => ({ ...m, [c.id]: c.name }));
    setDrafts((m) => ({ ...m, [c.id]: { ...draftFromProfile({}), qwen_speaker: suggestSpeaker(chars.length) } }));
    await load();
  }

  async function removeCharacter(c: Character) {
    try {
      await deleteCharacter(id, c.id);
      await load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось убрать');
    }
  }

  async function onUpload(c: Character, file: File, trim?: TrimOptions) {
    setUploading(c.id);
    setMsg(null);
    try {
      const res = await uploadReference(id, c.id, file, drafts[c.id]?.reference_transcript || undefined, false, trim);
      setTrimFor(null);
      setRefChecks((m) => ({ ...m, [c.id]: res.reference_check ?? null }));
      // the server copy now has the reference; keep the unsaved mode/fields of the form
      await load();
    } catch (e) {
      if (e instanceof ReferenceTooLongError) setTrimFor({ cid: c.id, file, info: e.info });
      else setMsg(e instanceof Error ? e.message : 'ошибка загрузки');
    } finally {
      setUploading(null);
    }
  }

  async function onDenoise(c: Character) {
    try {
      const res = await denoiseReference(id, c.id);
      setRefChecks((m) => ({ ...m, [c.id]: res }));
      await load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось очистить от шума');
    }
  }

  async function onNormalize(c: Character) {
    const res = await normalizeReference(id, c.id);
    setRefChecks((m) => ({ ...m, [c.id]: res }));
    await load();
  }

  async function listenAll() {
    setListenBusy(true);
    setMsg(null);
    const urls: Record<string, string> = {};
    const ordered: string[] = [];
    for (const c of chars) {
      const dr = drafts[c.id];
      if (!dr || voiceProblem(c.voice_profile as never)) continue;
      try {
        const r = await previewVoice({
          mode: dr.mode, speaker: dr.mode === 'custom_voice' ? dr.qwen_speaker : undefined,
          voice_description: dr.mode === 'voice_design' ? dr.voice_description : undefined,
          project_id: id, character_id: c.id,
        });
        urls[c.id] = r.url;
        ordered.push(c.id);
      } catch (e) {
        setMsg(`${c.name}: ${e instanceof Error ? e.message : 'не удалось'}`);
      }
    }
    setAllUrls(urls);
    setListened((m) => ({ ...m, ...Object.fromEntries(ordered.map((k) => [k, true])) }));
    setListenBusy(false);
    // play one after another
    window.setTimeout(() => {
      ordered.forEach((cid, i) => {
        const el = audios.current[cid];
        const nextId = ordered[i + 1];
        if (el && nextId) el.onended = () => { void audios.current[nextId]?.play().catch(() => undefined); };
      });
      if (ordered[0]) void audios.current[ordered[0]]?.play().catch(() => undefined);
    }, 0);
  }

  const sceneLines = useMemo(
    () => (detail?.lines ?? []).filter((l) => !sceneId || l.scene_id === sceneId),
    [detail, sceneId],
  );
  const doneCount = sceneLines.filter((l) => l.status === 'ready' || l.status === 'error' || l.status === 'skipped').length;
  const garble = sceneLines.filter((l) => isGarbleSuspect(l)).length;
  const errors = sceneLines.filter((l) => l.status === 'error').length;
  const finished = running && sceneLines.length > 0 && doneCount === sceneLines.length
    && !sceneLines.some((l) => l.status === 'queued' || l.status === 'generating');

  useEffect(() => {
    if (!running || finished) return;
    const t = window.setInterval(() => { void load(); }, 800);
    return () => window.clearInterval(t);
  }, [running, finished, load]);

  async function runScene() {
    setMissing(null);
    setMsg(null);
    try {
      const job = await paidGen.run(id, 'scene', sceneId ? [sceneId] : [], false, true, 'Озвучить всю сцену');
      if (!job) { setMsg('Отменено — ничего не отправлено'); return; }
      setRunning(true);
      await load();
    } catch (e) {
      const m = missingVoicesOf(e);
      if (m) setMissing(m.characters);
      else setMsg(e instanceof Error ? e.message : 'не удалось запустить');
    }
  }

  if (!detail) return <div className="page">Загрузка…</div>;
  const notListened = chars.filter((c) => !listened[c.id] && !voiceProblem(c.voice_profile as never)).map((c) => c.name);
  const noVoice = chars.filter((c) => voiceProblem(c.voice_profile as never));

  return (
    <AppShell dataScreen="voice-setup" nav={projectNav(id, detail.project.name)} actions={<DefaultActions />}>
      <div className="page" data-testid="vs-page" style={{ maxWidth: 900 }}>
        {paidGen.dialog}
        <Link to={`/project/${id}`} className="muted" data-testid="vs-back-project"><IArrowLeft size={12} /> К проекту «{detail.project.name}»</Link>
        <h2 style={{ margin: '8px 0 0' }}>Голоса для сцены</h2>
        <div className="vs-steps">
          {STEPS.map((s, i) => (
            <button key={s} type="button" className={'chip' + (i === step ? ' active' : '')} onClick={() => void go(i)} data-testid={`vs-step-${i}`}>
              {i + 1}. {s}
            </button>
          ))}
        </div>
        {msg && <div className="err" role="alert" data-testid="vs-msg" style={{ marginBottom: 8 }}>{msg}</div>}
        {note && <div className="muted" data-testid="vs-note" style={{ marginBottom: 8 }}>{note}</div>}

        {step === 0 && (
          <div data-testid="vs-screen-characters">
            <p className="muted">Персонажи, которых нашёл разбор. Можно переименовать, убрать лишнего (без реплик) или добавить своего.</p>
            {chars.map((c, i) => (
              <div key={c.id} className="vs-card vs-card-head" data-testid={`vs-char-${i}`}>
                <span className="dotc" style={{ ['--c' as string]: c.color }} />
                <input className="field" value={names[c.id] ?? c.name} onChange={(e) => setNames((m) => ({ ...m, [c.id]: e.target.value }))} data-testid={`vs-name-${i}`} aria-label="Имя персонажа" />
                <span className="muted">{linesWord(countOf(c.id))}</span>
                {countOf(c.id) === 0 && (
                  <button className="btn ghost sm" type="button" onClick={() => void removeCharacter(c)} data-testid={`vs-remove-${i}`}><ITrash size={12} /> Убрать</button>
                )}
              </div>
            ))}
            <div className="vs-card-head">
              <input className="field" placeholder="Имя нового персонажа" value={newName} onChange={(e) => setNewName(e.target.value)} data-testid="vs-new-name" style={{ maxWidth: 260 }} />
              <button className="btn sm" type="button" disabled={!newName.trim()} onClick={() => void addCharacter()} data-testid="vs-add"><IPlus size={12} /> Добавить персонажа</button>
            </div>
          </div>
        )}

        {step === 1 && (
          <div data-testid="vs-screen-voice">
            <p className="muted">У каждого персонажа — один из трёх вариантов. Готовый голос уже подсказан, но его можно сменить и сразу послушать.</p>
            {chars.map((c, i) => (
              <div key={c.id} className="vs-card" data-testid={`vs-voice-${i}`}>
                <div className="vs-card-head"><b>{c.name}</b><span className="muted">{linesWord(countOf(c.id))}</span></div>
                <button
                  type="button"
                  className={'btn sm vs-lib-toggle' + (libOpen[c.id] ? '' : ' primary')}
                  aria-expanded={Boolean(libOpen[c.id])}
                  onClick={() => setLibOpen((m) => ({ ...m, [c.id]: !m[c.id] }))}
                  data-testid={`vs-${i}-library-toggle`}
                >
                  <IPlay size={12} /> {libOpen[c.id] ? 'Скрыть библиотеку голосов' : 'Библиотека голосов: прослушать и сравнить'}
                </button>
                {libOpen[c.id] && (
                  <VoiceLibrary
                    projectId={id}
                    character={c}
                    lines={detail.lines}
                    testPrefix={`vs-${i}-lib`}
                    onAssigned={(ch, label) => {
                      setDrafts((m) => ({ ...m, [c.id]: draftFromProfile(ch.voice_profile as unknown as Record<string, unknown>) }));
                      setListened((m) => ({ ...m, [c.id]: true }));
                      setMsg(null);
                      setNote(`${c.name}: назначен голос «${label}»`);
                      void load();
                    }}
                  />
                )}
                {trimFor?.cid === c.id && (
                  <ReferenceTrim info={trimFor.info} fileName={trimFor.file.name} busy={uploading === c.id} testPrefix={`vs-${i}-trim`}
                    onPick={(a, b) => void onUpload(c, trimFor.file, { trim_start: a, trim_end: b })} onCancel={() => setTrimFor(null)} />
                )}
                <VoicePicker
                  draft={drafts[c.id] ?? draftFromProfile({})}
                  onChange={(dr) => setDrafts((m) => ({ ...m, [c.id]: dr }))}
                  testPrefix={`vs-${i}`}
                  projectId={id}
                  characterId={c.id}
                  hasReference={hasRef(c)}
                  referenceName={c.voice_profile?.reference_filename || (hasRef(c) ? 'образец загружен' : null)}
                  onUpload={(f) => void onUpload(c, f)}
                  uploadBusy={uploading === c.id}
                  referenceSlot={hasRef(c) ? (
                    <div>
                      <ReferenceChecks check={refChecks[c.id] ?? null} />
                      {refChecks[c.id]?.warnings?.length ? (
                        <div className="warn" data-testid={`vs-${i}-ref-warning`} style={{ fontSize: 12 }}>
                          {refChecks[c.id]!.warnings.map((w) => <div key={w}>⚠ {w}</div>)}
                          {refChecks[c.id]!.noisy && <button className="btn sm" type="button" onClick={() => void onDenoise(c)} data-testid={`vs-${i}-denoise`} style={{ marginRight: 6 }}>Очистить от шума</button>}
                          {refChecks[c.id]!.quiet && <button className="btn sm" type="button" onClick={() => void onNormalize(c)} data-testid={`vs-${i}-normalize`}>Нормализовать громкость</button>}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                />
              </div>
            ))}
          </div>
        )}

        {step === 2 && (
          <div data-testid="vs-screen-listen">
            <p className="muted">Одна и та же пробная фраза для всех — так голоса легко сравнить. Не понравилось — «Изменить голос».</p>
            <button className="btn primary" type="button" disabled={listenBusy} onClick={() => void listenAll()} data-testid="vs-listen-all">
              <IPlay size={12} /> {listenBusy ? 'Готовлю пробные фразы…' : 'Прослушать всех по очереди'}
            </button>
            {chars.map((c, i) => {
              const problem = voiceProblem(c.voice_profile as never);
              return (
                <div key={c.id} className="vs-card vs-card-head" data-testid={`vs-listen-row-${i}`}>
                  <b style={{ minWidth: 90 }}>{c.name}</b>
                  <span className={problem ? 'warn' : 'muted'} data-testid={`vs-summary-${i}`}>{voiceSummary(c.voice_profile as never)}</span>
                  {allUrls[c.id] ? (
                    <audio controls src={allUrls[c.id]} ref={(el) => { audios.current[c.id] = el; }} data-testid={`vs-listen-audio-${i}`} />
                  ) : (
                    <VoicePreviewButton
                      draft={drafts[c.id] ?? draftFromProfile(c.voice_profile as never)}
                      projectId={id}
                      characterId={c.id}
                      hasReference={hasRef(c)}
                      testId={`vs-listen-${i}`}
                      label="Прослушать"
                      compact
                      onListened={() => setListened((m) => ({ ...m, [c.id]: true }))}
                    />
                  )}
                  <button className="btn ghost sm" type="button" onClick={() => void go(1)} data-testid={`vs-change-${i}`}>Изменить голос</button>
                </div>
              );
            })}
            {noVoice.length > 0 && (
              <div className="warn" data-testid="vs-no-voice">Без голоса: {noVoice.map((c) => `${c.name} (${voiceProblem(c.voice_profile as never)})`).join(', ')} — их реплики озвучены не будут.</div>
            )}
            {notListened.length > 0 && noVoice.length === 0 && (
              <div className="muted" data-testid="vs-not-listened">Ещё не прослушаны: {notListened.join(', ')}. Можно продолжить и так.</div>
            )}
          </div>
        )}

        {step === 3 && (
          <div data-testid="vs-screen-run">
            {detail.scenes.length > 1 && (
              <label>Сцена{' '}
                <select className="field" value={sceneId} onChange={(e) => setSceneId(e.target.value)} data-testid="vs-scene" style={{ maxWidth: 320 }}>
                  {detail.scenes.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
                </select>
              </label>
            )}
            <p className="muted">{detail.scenes.find((s) => s.id === sceneId)?.title ?? 'Сцена'} · {linesWord(sceneLines.length)}. Голоса сохранены в профилях — их можно поправить позже.</p>
            {!running && (
              <button className="btn primary" type="button" onClick={() => void runScene()} data-testid="vs-run">
                <IPlay size={12} /> Применить и озвучить сцену
              </button>
            )}
            {missing && (
              <div className="warn" data-testid="vs-missing" style={{ marginTop: 8 }}>
                Не задан голос: {missing.map((m) => `${m.name} — ${m.problem}`).join('; ')}.{' '}
                <button className="btn sm" type="button" onClick={() => void go(1)}>Изменить голос</button>
              </div>
            )}
            {running && (
              <div data-testid="vs-progress">
                <div className="vs-progress"><div style={{ width: `${sceneLines.length ? (100 * doneCount) / sceneLines.length : 0}%` }} /></div>
                <div data-testid="vs-progress-text">{finished ? 'Готово' : 'Озвучиваю сцену…'} {doneCount} из {sceneLines.length}</div>
                {finished && (
                  <>
                    {errors > 0 && (
                      <div className="warn" data-testid="vs-errors">
                        {garble > 0 ? `Подозрение на брак: ${linesWord(garble)}. ` : ''}{errors > garble ? `Ошибки: ${errors - garble}. ` : ''}Посмотрите в редакторе — фильтр «Брак».
                      </div>
                    )}
                    <div className="vs-actions" style={{ justifyContent: 'flex-start' }}>
                      <button className="btn primary" type="button" onClick={() => nav(`/project/${id}/timeline`)} data-testid="vs-open-timeline">Открыть таймлайн</button>
                      <button className="btn" type="button" onClick={() => nav(`/project/${id}${errors ? '?filter=garble' : ''}`)} data-testid="vs-open-editor">Открыть редактор</button>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        )}

        <div className="vs-actions">
          <button className="btn ghost" type="button" onClick={() => (step === 0 ? nav(`/project/${id}`) : void go(step - 1))} data-testid="vs-prev">← Назад</button>
          {step < 3 && <button className="btn primary" type="button" onClick={() => void go(step + 1)} data-testid="vs-next">Далее →</button>}
        </div>
      </div>
    </AppShell>
  );
}
