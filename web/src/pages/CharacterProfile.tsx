import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import {
  deleteLine,
  enqueueGenerate,
  patchCharacter,
  patchLine,
  getReferenceCheck,
  normalizeReference,
  referenceAudioUrl,
  uploadReference,
} from '@/api/production';
import type { ReferenceCheck } from '@/api/production';
import type { Line, ProjectDetail, VoiceMode } from '@/types/models';
import { AppShell, DefaultActions, EngineSideFooter } from '@/components/Chrome';
import LineMiniPlayer from '@/components/LineMiniPlayer';
import { useAppState } from '@/store/AppState';
import { rememberProject } from '@/lib/last-project';
import { IMic, IPencil, IPlay, IRefresh, IDice, ITrash, ISave, IUser, IUpload } from '@/components/Icons';
import { formatRuDateTime } from '@/lib/dates';

export default function CharacterProfile() {
  const { id = '', charId = '' } = useParams();
  const { status } = useAppState();
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [refBust, setRefBust] = useState(0);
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
  const [temp, setTemp] = useState(0.75);
  const [topP, setTopP] = useState(0.9);
  const [seed, setSeed] = useState<number | null>(12345);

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
    setTemp(vp.temperature ?? 0.75);
    setTopP(vp.top_p ?? 0.9);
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

  async function onUpload(file: File) {
    try {
      const res = await uploadReference(id, charId, file, refText || undefined);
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
      setMsg(e instanceof Error ? e.message : 'ошибка загрузки');
    }
  }

  const hasRef = Boolean(ch.voice_profile?.reference_audio_path);

  async function onNormalize() {
    setNormBusy(true);
    try {
      const res = await normalizeReference(id, charId);
      setRefCheck(res);
      setRefBust(Date.now());
      setMsg(`Референс нормализован: +${res.gain_db ?? 0} дБ (было ${res.rms_dbfs_before ?? '?'} dBFS, стало ${res.rms_dbfs} dBFS). Оригинал сохранён рядом (.orig.wav). Перегенерируйте реплики.`);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'не удалось нормализовать');
    } finally {
      setNormBusy(false);
    }
  }

  return (
    <AppShell
      dataScreen="character"
      actions={<DefaultActions />}
      sideFooter={<EngineSideFooter status={status} />}
    >
      <div className="page" data-testid="character-page">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>
          <span className="avatar-lg" style={{ background: ch.color }}>{name.slice(0, 1)}</span>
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
          <button className="btn" type="button" data-testid="rebuild-all" onClick={() => void enqueueGenerate(id, 'character', [ch.id], true).then(() => setMsg('Пересборка поставлена в очередь'))}>
            <IRefresh size={14} /> Пересобрать все реплики
          </button>
        </div>
        {msg && <div className="muted" style={{ marginBottom: 8 }} data-testid="char-msg">{msg}</div>}
        <div className="char-layout">
          <div className="panel">
            <h3><IMic size={14} /> Голос персонажа</h3>
            <div className="muted" style={{ marginBottom: 6 }}>Режим голоса</div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {([
                ['custom_voice', 'CustomVoice'],
                ['clone', 'Base clone'],
                ['voice_design', 'VoiceDesign'],
              ] as const).map(([mid, label]) => (
                <button key={mid} type="button" className={'btn sm' + (mode === mid ? ' primary' : '')} data-testid={`mode-${mid}`} onClick={() => { setMode(mid); markDirty(); }}>{label}</button>
              ))}
            </div>
            {mode === 'custom_voice' && (
              <label style={{ display: 'block', marginTop: 8 }}>Спикер Qwen
                <input className="field" value={speaker} onChange={(e) => { setSpeaker(e.target.value); markDirty(); }} data-testid="char-speaker" />
              </label>
            )}
            {mode === 'voice_design' && (
              <label style={{ display: 'block', marginTop: 8 }}>Описание голоса
                <textarea className="field" rows={3} value={desc} onChange={(e) => { setDesc(e.target.value); markDirty(); }} data-testid="char-desc" />
              </label>
            )}
            <div className="muted" style={{ margin: '14px 0 6px' }}>Референсная аудиозапись</div>
            <input id="char-ref-file" type="file" accept=".wav,.mp3,.m4a,audio/*" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void onUpload(f); }} data-testid="char-ref-file" />
            <button className="btn sm" type="button" onClick={() => document.getElementById('char-ref-file')?.click()} data-testid="char-ref-pick"><IUpload size={13} /> Загрузить референс (3–15 с)</button>
            {hasRef && (
              <div className="audio-ready" data-testid="char-reference">
                <div className="prod-path" data-testid="char-ref-path">{ch.voice_profile.reference_audio_path}</div>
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
                    {refCheck.quiet && (
                      <button className="btn sm" type="button" data-testid="char-ref-normalize" disabled={normBusy} onClick={() => void onNormalize()} style={{ marginTop: 4 }}>
                        {normBusy ? 'Нормализация…' : 'Нормализовать громкость'}
                      </button>
                    )}
                  </div>
                )}
                {refCheck && (
                  <div className="muted" data-testid="char-ref-stats" style={{ fontSize: 11, marginTop: 4 }}>
                    {refCheck.duration_sec.toFixed(1)} с · RMS {refCheck.rms_dbfs.toFixed(1)} dBFS · пик {refCheck.peak_dbfs.toFixed(1)} dBFS
                  </div>
                )}
              </div>
            )}
            {mode === 'clone' && (
              <label style={{ display: 'block', marginTop: 8 }}>Текст референса
                <textarea className="field" rows={2} value={refText} onChange={(e) => { setRefText(e.target.value); markDirty(); }} data-testid="char-ref-text" />
              </label>
            )}
            <div className="muted" style={{ margin: '12px 0 6px' }}>Инструкция по произношению (Instruct)</div>
            <textarea className="field" rows={3} value={instruct} onChange={(e) => { setInstruct(e.target.value); markDirty(); }} data-testid="char-instruct" />
            <div className="muted" style={{ textAlign: 'right', fontSize: 11 }}>{instruct.length} / 300</div>
          </div>
          <div className="panel">
            <h3>Переопределения произношения</h3>
            <div className="slider"><span>Скорость (Speed)</span><input type="range" min={0.8} max={1.2} step={0.01} value={speed} onChange={(e) => { setSpeed(+e.target.value); markDirty(); }} /><b className="val">{speed.toFixed(2)} x</b></div>
            <div className="slider"><span>Высота тона (Pitch, не применяется движком TTS)</span><input type="range" min={-12} max={12} step={1} value={pitch} onChange={(e) => { setPitch(+e.target.value); markDirty(); }} /><b className="val">{pitch}</b></div>
            <div className="slider"><span>Температура</span><input type="range" min={0.1} max={1.5} step={0.01} value={temp} onChange={(e) => { setTemp(+e.target.value); markDirty(); }} /><b className="val">{temp.toFixed(2)}</b></div>
            <div className="slider"><span>Top P</span><input type="range" min={0.5} max={1} step={0.01} value={topP} onChange={(e) => { setTopP(+e.target.value); markDirty(); }} /><b className="val">{topP.toFixed(2)}</b></div>
            <div className="seed-row">
              <span>Seed</span>
              <input className="field" value={seed ?? ''} onChange={(e) => { setSeed(e.target.value === '' ? null : Number(e.target.value) || 0); markDirty(); }} />
              <button className="icon-btn" type="button" aria-label="Случайный seed" onClick={() => { setSeed(Math.floor(Math.random() * 999999)); markDirty(); }}><IDice /></button>
            </div>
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
                  <td><LineSt s={l.status} /></td>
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

function LineSt({ s }: { s: Line['status'] }) {
  if (s === 'ready') return <span className="ok">Успешно</span>;
  if (s === 'queued' || s === 'generating') return <span className="warn">Ожидает</span>;
  if (s === 'stale') return <span className="warn">Требует перегенерации</span>;
  if (s === 'error') return <span className="err">Ошибка</span>;
  return <span>{s}</span>;
}
