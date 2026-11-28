import { AvatarEditor } from '@/components/Avatar';
import { characterAvatarUrl, deleteCharacterAvatar, uploadCharacterAvatar } from '@/api/production';
import { useEffect, useState } from 'react';
import ReferenceTrim from '@/components/ReferenceTrim';
import { Link, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import {
  deleteLine,
  missingVoicesOf,
  patchCharacter,
  patchLine,
  getReferenceCheck,
  normalizeReference,
  referenceAudioUrl,
  restoreReferenceOriginal,
  uploadReference,
  denoiseReference,
  ReferenceTooLongError,
  type TooLongInfo,
  type TrimOptions,
} from '@/api/production';
import VoicePicker, { ReferenceChecks } from '@/components/VoicePicker';
import VoiceLibrary from '@/components/VoiceLibrary';
import { LINE_STATUS_RU, isGarbleSuspect, voiceSummary, VOICE_DEFAULTS } from '@/lib/voice-modes';
import type { ReferenceCheck } from '@/api/production';
import { usePaidGenerate } from '@/lib/usePaidGenerate';
import type { Line, ProjectDetail, VoiceMode } from '@/types/models';
import { AppShell, DefaultActions, EngineSideFooter, projectNav } from '@/components/Chrome';
import LineMiniPlayer from '@/components/LineMiniPlayer';
import { useAppState } from '@/store/AppState';
import { rememberProject } from '@/lib/last-project';
import { IArrowLeft, IMic, IPencil, IPlay, IRefresh, IDice, ITrash, ISave, IUser } from '@/components/Icons';
import { formatRuDateTime } from '@/lib/dates';

export default function CharacterProfile() {
  const paidGen = usePaidGenerate();
  const { id = '', charId = '' } = useParams();
  const { status } = useAppState();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [refBust, setRefBust] = useState(0);
  const [trimFor, setTrimFor] = useState<{ file: File; info: TooLongInfo } | null>(null);
  useEffect(() => {
    if (trimFor) document.querySelector('[data-testid="char-ref-trim"]')?.scrollIntoView?.({ block: 'center' });
  }, [trimFor]);
  const [refCheck, setRefCheck] = useState<ReferenceCheck | null>(null);
  const [normBusy, setNormBusy] = useState(false);

  const [name, setName] = useState('');
  const [instruct, setInstruct] = useState('');
  const [mode, setMode] = useState<VoiceMode>('custom_voice');
  const [speaker, setSpeaker] = useState('');
  const [refText, setRefText] = useState('');
  const [desc, setDesc] = useState('');
  const [speed, setSpeed] = useState(1);
  const [pitch, setPitch] = useState(0);
  const [temp, setTemp] = useState<number>(VOICE_DEFAULTS.temperature);
  const [topP, setTopP] = useState<number>(VOICE_DEFAULTS.top_p);
  const [seed, setSeed] = useState<number | null>(VOICE_DEFAULTS.seed);

  async function reload() {
    if (!id) return;
    const d = await api.getProject(id);
    setDetail(d);
    const ch = d.characters.find((c) => c.id === charId);
    if (!ch) return;
    const vp = ch.voice_profile || {};
    setName(ch.name);
    setInstruct(ch.default_instruct || '');
    setMode(vp.mode || 'custom_voice');
    setSpeaker(vp.qwen_speaker || '');
    setRefText(vp.reference_transcript || '');
    setDesc(vp.voice_description || '');
    setSpeed(vp.rate ?? 1);
    setPitch(vp.pitch ?? 0);
    setTemp(vp.temperature ?? VOICE_DEFAULTS.temperature);
    setTopP(vp.top_p ?? VOICE_DEFAULTS.top_p);
    setSeed(vp.seed ?? 12345);
    setDirty(false);
  }

  useEffect(() => {
    if (id) rememberProject(id, charId || undefined);
    void reload();
  }, [id, charId]);

  const refPath = detail?.characters.find((c) => c.id === charId)?.voice_profile?.reference_audio_path;
  useEffect(() => {
    // pc-run-fixes-5 #4: a quiet reference makes the clone return silence — say so up front.
    if (!id || !charId || !refPath) { setRefCheck(null); return; }
    let alive = true;
    getReferenceCheck(id, charId).then((c) => { if (alive) setRefCheck(c); }).catch(() => { if (alive) setRefCheck(null); });
    return () => { alive = false; };
  }, [id, charId, refPath, refBust]);

  const ch = detail?.characters.find((c) => c.id === charId);
  const lines = (detail?.lines ?? []).filter((l) => l.character_id === charId);
  const visible = showAll ? lines : lines.slice(0, 5);

  if (!detail || !ch) return <div className="page">Загрузка…</div>;

  function markDirty() { setDirty(true); }

  async function saveProfile() {
    const vp = {
      ...(ch!.voice_profile || {}),
      mode,
      qwen_speaker: speaker,
      reference_transcript: refText,
      voice_description: desc,
      rate: speed,
      pitch,
      temperature: temp,
      top_p: topP,
      seed,
    };
    await patchCharacter(id, charId, { name, default_instruct: instruct, voice_profile: vp });
    setDirty(false);
    setMsg('Профиль сохранён');
    await reload();
  }

  async function applyToAll() {
    const params = { instruct, temperature: temp, top_p: topP, rate: speed, seed };
    await Promise.all(lines.map((l) => patchLine(id, l.id, { params, seed })));
    setMsg('Параметры записаны во все реплики персонажа');
    await reload();
  }

  async function onUpload(file: File, trim?: TrimOptions) {
    try {
      const res = await uploadReference(id, charId, file, refText || undefined, false, trim);
      setTrimFor(null);
      setRefBust(Date.now());
      if (res.reference_check) setRefCheck(res.reference_check);
      setMsg(res.reference_check && res.reference_check.warnings.length
        ? 'Референс загружен, но есть замечания — см. ниже'
        : 'Референс загружен');
      // ui-integration: refresh only the stored profile (reference path); keep unsaved form edits
      // such as the selected mode — a full reload() used to reset them to the saved values.
      const d = await api.getProject(id);
      setDetail(d);
      setDirty(true);
    } catch (e) {
      if (e instanceof ReferenceTooLongError) {
        setTrimFor({ file, info: e.info });
        setMsg(null);
        return;
      }
      setMsg(e instanceof Error ? e.message : 'ошибка загрузки');
    }
  }

  async function onDenoise() {
    setNormBusy(true);
    try {
      const res = await denoiseReference(id, charId);
      setRefCheck(res);
      setRefBust(Date.now());
      setMsg(`Шум убран: речь громче шума на ${res.snr_db != null ? Math.round(res.snr_db) : '?'} дБ. Исходная запись сохранена. Переозвучьте реплики.`);
      setDetail(await api.getProject(id));
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось очистить от шума');
    } finally {
      setNormBusy(false);
    }
  }

  const hasRef = Boolean(ch.voice_profile?.reference_audio_path);

  async function onNormalize() {
    setNormBusy(true);
    try {
      const res = await normalizeReference(id, charId);
      setRefCheck(res);
      setRefBust(Date.now());
      setMsg(`Образец нормализован: +${res.gain_db ?? 0} дБ (было ${res.rms_dbfs_before ?? '?'} dBFS, стало ${res.rms_dbfs} dBFS). Исходная запись сохранена — её можно вернуть. Переозвучьте реплики.`);
      await reload();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось нормализовать');
    } finally {
      setNormBusy(false);
    }
  }

  async function onRestore() {
    try {
      const res = await restoreReferenceOriginal(id, charId);
      setRefCheck(res);
      setRefBust(Date.now());
      setMsg(replacedRef ? 'Возвращён прежний образец и его настройки. Переозвучьте реплики.' : 'Возвращена исходная запись образца. Переозвучьте реплики.');
      const d = await api.getProject(id);
      setDetail(d);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось вернуть исходную запись');
    }
  }

  async function rebuildAll() {
    try {
      const job = await paidGen.run(id, 'character', [ch!.id], true, true, `Переозвучить все реплики: ${ch!.name}`);
      setMsg(job ? 'Переозвучка всех реплик поставлена в очередь' : 'Отменено — ничего не отправлено');
    } catch (e) {
      const m = missingVoicesOf(e);
      setMsg(m ? `Не задан голос: ${m.characters.map((x) => x.problem).join('; ')} — сохраните профиль с голосом` : (e instanceof Error ? e.message : 'не удалось'));
    }
  }

  const draft = { mode, qwen_speaker: speaker, voice_description: desc, reference_transcript: refText };
  const hasOriginal = Boolean(ch.voice_profile?.reference_original_path);
  const vpx = (ch.voice_profile ?? {}) as Record<string, unknown>;
  const replacedRef = vpx.reference_backup_reason === 'replaced';
  const onFishClone = vpx.mode === 'clone' && vpx.backend === 'runpod_fish';
  const vpe = ch.voice_profile as unknown as Record<string, unknown>;
  const editorVoiceId = (vpe.editor_voice_id as string) || (vpe.fish_voice_id as string)
    || (vpe.mode === 'custom_voice' && vpe.qwen_speaker ? `qwen-${vpe.qwen_speaker as string}` : '');
  const pf = (vpx.pinned_from ?? null) as { line_id?: string; preview?: string } | null;
  const pinnedFrom = pf?.line_id ? 'дубль реплики' : pf?.preview ? 'дубль из прослушивания' : typeof vpx.voice_name === 'string' ? vpx.voice_name : '';

  return (
    <AppShell
      dataScreen="character"
      nav={projectNav(id, detail.project.name)}
      actions={<DefaultActions />}
      sideFooter={<EngineSideFooter status={status} />}
    >
      <div className="page" data-testid="character-page">
        {paidGen.dialog}
        <Link to={`/project/${id}`} className="muted" data-testid="char-back-project" style={{ display: 'inline-flex', gap: 4, alignItems: 'center', marginBottom: 6 }}><IArrowLeft size={12} /> К проекту «{detail.project.name}»</Link>
        <div className="char-head" style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16, flexWrap: 'wrap' }}>
          <AvatarEditor
            src={characterAvatarUrl(ch.avatar_url)}
            name={name}
            color={ch.color}
            testId="char-avatar"
            hint={ch.avatar_source === 'voice' ? 'фото голоса (можно заменить своим)' : ch.avatar_source === 'character' ? 'своё фото персонажа' : 'PNG, JPEG или WebP, обрежется до квадрата'}
            onUpload={(f) => { void uploadCharacterAvatar(id, ch.id, f).then((updated) => { setDetail((d) => d ? { ...d, characters: d.characters.map((c) => c.id === updated.id ? { ...c, ...updated } : c) } : d); setMsg('Фото сохранено'); }).catch((e) => setMsg(e instanceof Error ? e.message : 'не удалось загрузить фото')); }}
            onDelete={ch.avatar_source === 'character' ? () => { void deleteCharacterAvatar(id, ch.id).then((updated) => { setDetail((d) => d ? { ...d, characters: d.characters.map((c) => c.id === updated.id ? { ...c, ...updated } : c) } : d); setMsg('Своё фото убрано — снова фото голоса, если оно есть'); }).catch((e) => setMsg(e instanceof Error ? e.message : 'не удалось убрать фото')); } : undefined}
          />
          <div style={{ flex: 1 }}>
            <div className="muted">Профиль персонажа</div>
            <h1 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <input className="field" value={name} onChange={(e) => { setName(e.target.value); markDirty(); }} data-testid="char-name" style={{ fontSize: 22, fontWeight: 700 }} />
              <IPencil size={16} />
            </h1>
          </div>
          {dirty && <span className="badge">есть изменения</span>}
          <button className="btn primary" type="button" data-testid="save-profile" onClick={() => void saveProfile()}><ISave size={14} /> Сохранить профиль</button>
          <button className="btn" type="button" data-testid="apply-all" onClick={() => void applyToAll()}><IUser size={14} /> Применить ко всем репликам</button>
          <button className="btn" type="button" data-testid="rebuild-all" onClick={() => void rebuildAll()} title="Озвучить заново все реплики персонажа, даже готовые">
            <IRefresh size={14} /> Переозвучить все реплики
          </button>
        </div>
        {msg && <div className="muted" style={{ marginBottom: 8 }} data-testid="char-msg">{msg}</div>}
        {trimFor && (
          <ReferenceTrim
            info={trimFor.info}
            fileName={trimFor.file.name}
            testPrefix="char-ref-trim"
            onPick={(a, b) => void onUpload(trimFor.file, { trim_start: a, trim_end: b })}
            onCancel={() => setTrimFor(null)}
          />
        )}
        <div className="panel" data-testid="char-voice-library" style={{ marginBottom: 14 }}>
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}><IMic size={14} /> Библиотека голосов — прослушайте и назначьте
            {editorVoiceId && <Link className="btn ghost sm" style={{ marginLeft: 'auto' }} to={`/voices/edit/${encodeURIComponent(editorVoiceId)}?project=${id}`} data-testid="char-open-editor">Открыть голос в редакторе</Link>}
          </h3>
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            Сейчас: <b data-testid="char-voice-summary">{voiceSummary(ch.voice_profile as never)}</b>. «Прослушать» произносит реплику персонажа или ваш текст; последние 4 варианта остаются ниже для сравнения. «Назначить» сохраняет голос сразу.
          </div>
          <VoiceLibrary
            projectId={id}
            character={ch}
            lines={detail.lines}
            testPrefix="char-lib"
            onAssigned={(_c, label) => { setMsg(`Голос «${label}» назначен и сохранён`); void reload(); }}
          />
        </div>
        <div className="char-layout">
          <div className="panel">
            <h3><IMic size={14} /> Голос персонажа</h3>
            <VoicePicker
              draft={draft}
              onChange={(d) => { setMode(d.mode); setSpeaker(d.qwen_speaker); setDesc(d.voice_description); setRefText(d.reference_transcript); markDirty(); }}
              testPrefix="char"
              modeTestId={(m) => `mode-${m}`}
              projectId={id}
              characterId={charId}
              hasReference={hasRef}
              onUpload={(f) => void onUpload(f)}
              referenceSlot={hasRef ? (
                <div className="audio-ready" data-testid="char-reference">
                  {onFishClone && (
                    <div className="vlib-badge fish" data-testid="char-ref-fish" style={{ marginBottom: 4 }} title="Рецепт Drama 3: описание + seed → дубль; дубль закреплён как образец; все реплики идут от него">
                      Клон на Runpod Fish{pinnedFrom ? ` · ${pinnedFrom}` : ''}
                    </div>
                  )}
                  <div className="prod-path" data-testid="char-ref-path" title={ch.voice_profile.reference_audio_path || ''}>{ch.voice_profile.reference_filename || 'образец загружен'}</div>
                  <LineMiniPlayer
                    src={referenceAudioUrl(id, charId, refBust || Date.now())}
                    durationSec={null}
                    seed={99}
                    height={24}
                    testId="char-ref-player"
                  />
                  {refCheck && refCheck.warnings.length > 0 && (
                    <div className="warn" data-testid="char-ref-warning" style={{ marginTop: 6 }}>
                      {refCheck.warnings.map((w) => <div key={w}>⚠ {w}</div>)}
                      {refCheck.noisy && (
                        <button className="btn sm" type="button" data-testid="char-ref-denoise" disabled={normBusy} onClick={() => void onDenoise()} style={{ marginTop: 4, marginRight: 6 }} title="Шумоподавление (ffmpeg afftdn): клон на шумной записи обрывает короткие реплики тишиной. Исходная запись сохранится.">
                          {normBusy ? 'Обработка…' : 'Очистить от шума'}
                        </button>
                      )}
                      {refCheck.quiet && (
                        <button className="btn sm" type="button" data-testid="char-ref-normalize" disabled={normBusy} onClick={() => void onNormalize()} style={{ marginTop: 4 }}>
                          {normBusy ? 'Нормализация…' : 'Нормализовать громкость'}
                        </button>
                      )}
                    </div>
                  )}
                  <ReferenceChecks check={refCheck} />
                  {refCheck && (
                    <div className="muted" data-testid="char-ref-stats" style={{ fontSize: 11, marginTop: 4 }}>
                      {refCheck.duration_sec.toFixed(1)} с · RMS {refCheck.rms_dbfs.toFixed(1)} dBFS · пик {refCheck.peak_dbfs.toFixed(1)} dBFS
                    </div>
                  )}
                  {hasOriginal && (
                    <button className="btn ghost sm" type="button" data-testid="char-ref-restore" onClick={() => void onRestore()} style={{ marginTop: 4 }}>
                      {replacedRef ? 'Вернуть прежний образец' : 'Вернуть исходную запись (до обработки)'}
                    </button>
                  )}
                </div>
              ) : null}
            />
            {dirty && <div className="muted" style={{ fontSize: 12 }}>Пробная фраза звучит с текущими (ещё не сохранёнными) настройками. Не забудьте «Сохранить профиль».</div>}
            <div className="muted" style={{ margin: '12px 0 6px' }}>Инструкция по произношению (Instruct)</div>
            <textarea className="field" rows={3} value={instruct} onChange={(e) => { setInstruct(e.target.value.slice(0, 500)); markDirty(); }} data-testid="char-instruct" />
            <div className="muted" style={{ textAlign: 'right', fontSize: 11 }}>{instruct.length} / 500</div>
          </div>
          <div className="panel">
            <h3>Темп и тонкие настройки</h3>
            <div className="slider"><span>Скорость речи</span><input type="range" min={0.8} max={1.2} step={0.01} value={speed} onChange={(e) => { setSpeed(+e.target.value); markDirty(); }} /><b className="val">{speed.toFixed(2)} x</b></div>
            <details data-testid="char-advanced">
              <summary className="muted" style={{ cursor: 'pointer', margin: '6px 0' }}>Тонкие настройки (для опытных)</summary>
              <div className="slider" title="Чем выше, тем разнообразнее и менее предсказуемо"><span>Температура</span><input type="range" min={0.1} max={1.5} step={0.01} value={temp} onChange={(e) => { setTemp(+e.target.value); markDirty(); }} /><b className="val">{temp.toFixed(2)}</b></div>
              <div className="slider" title="Ограничивает выбор самыми вероятными вариантами"><span>Top P</span><input type="range" min={0.5} max={1} step={0.01} value={topP} onChange={(e) => { setTopP(+e.target.value); markDirty(); }} /><b className="val">{topP.toFixed(2)}</b></div>
              <div className="seed-row" title="Одинаковый seed — одинаковый результат">
                <span>Seed</span>
                <input className="field" value={seed ?? ''} onChange={(e) => { setSeed(e.target.value === '' ? null : Number(e.target.value) || 0); markDirty(); }} />
                <button className="icon-btn" type="button" aria-label="Случайный seed" onClick={() => { setSeed(Math.floor(Math.random() * 999999)); markDirty(); }}><IDice /></button>
              </div>
            </details>
            <button className="btn ghost sm" type="button" style={{ marginTop: 8 }} onClick={() => { setSpeed(1); setPitch(0); setTemp(0.75); setTopP(0.9); setSeed(12345); markDirty(); }}>Сбросить к значениям по умолчанию</button>
          </div>
        </div>

        <div className="panel" style={{ marginTop: 14 }}>
          <h3>Реплики персонажа ({lines.length})</h3>
          <table className="line-mini-table" data-testid="char-lines">
            <thead><tr><th>№</th><th>Реплика</th><th>Статус</th><th>Последнее изменение</th><th>Действия</th></tr></thead>
            <tbody>
              {visible.map((l, i) => (
                <tr key={l.id} data-testid={`char-line-${l.id}`}>
                  <td>{i + 1}</td>
                  <td>{l.marked_text || l.original_text}</td>
                  <td><LineSt s={l.status} line={l} /></td>
                  <td className="muted">{l.updated_at ? formatRuDateTime(l.updated_at) : '—'}</td>
                  <td>
                    <Link className="icon-btn" to={`/project/${id}?line=${l.id}`} aria-label="Прослушать в редакторе" title={l.audio_path ? 'Открыть в редакторе и прослушать' : 'нет аудио — открыть в редакторе'} data-testid={`char-line-play-${l.id}`}><IPlay size={13} /></Link>
                    <Link className="icon-btn" to={`/project/${id}?line=${l.id}`} aria-label="Редактировать" title="Открыть в редакторе" data-testid={`char-line-edit-${l.id}`}><IPencil size={13} /></Link>
                    <button className="icon-btn" type="button" aria-label="Удалить" data-testid={`char-line-del-${l.id}`} data-action="delete-line" onClick={() => { if (confirm('Удалить реплику?')) void deleteLine(id, l.id).then(reload); }}><ITrash size={13} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {lines.length > 5 && (
            <button className="btn ghost sm" type="button" onClick={() => setShowAll((v) => !v)} data-testid="char-show-all">
              {showAll ? 'Свернуть' : `Показать все реплики (${lines.length})`}
            </button>
          )}
        </div>

      </div>
    </AppShell>
  );
}

function LineSt({ s, line }: { s: Line['status']; line?: Line }) {
  if (line && isGarbleSuspect(line)) return <span className="garble-badge" title={line.params?.tts_error || ''}>брак?</span>;
  if (s === 'ready') return <span className="ok">Успешно</span>;
  if (s === 'queued' || s === 'generating') return <span className="warn">Ожидает</span>;
  if (s === 'stale') return <span className="warn">Требует перегенерации</span>;
  if (s === 'error') return <span className="err">Ошибка</span>;
  return <span data-testid="char-line-status">{LINE_STATUS_RU[s] ?? s}</span>;
}
