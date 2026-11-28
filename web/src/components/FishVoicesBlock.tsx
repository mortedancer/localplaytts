/**
 * pc-run-fixes-7 D4: the Fish Drama 3 library on the «Голоса» page (before: only in the character
 * profile and the project wizard). Lists the imported voices (anchored / design, the confirmed
 * seed — D5), plays the free sample, re-reads the voice folders and assigns a voice to a
 * character of any project. Assigning is free; synthesis is paid later and confirmed there.
 */
import { useEffect, useRef, useState } from 'react';
import { api } from '@/api/client';
import { assignFishVoice, fishSampleUrl, importFishVoices, listFishVoices, type FishVoice } from '@/api/production';
import type { Project, ProjectDetail } from '@/types/models';
import { applyRate, getPlaybackRate } from '@/lib/playback-rate';

const GENDER: Record<string, string> = { female: 'жен.', male: 'муж.' };

export default function FishVoicesBlock({ projects }: { projects: Project[] }) {
  const [voices, setVoices] = useState<FishVoice[]>([]);
  const [folder, setFolder] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [playing, setPlaying] = useState<string | null>(null);
  const [assign, setAssign] = useState<FishVoice | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  const reload = () => listFishVoices().then((r) => { setVoices(r.voices); setFolder(r.folder); }).catch(() => undefined);
  useEffect(() => { void reload(); return () => { audio.current?.pause(); }; }, []);

  async function reimport() {
    setBusy(true); setErr(null);
    try {
      const r = await importFishVoices();
      setMsg(`Папки перечитаны: новых ${r.added.length}, обновлено ${r.updated.length}, без изменений ${r.unchanged.length}${r.errors.length ? `; пропущено ${r.errors.length}` : ''}`);
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  function play(v: FishVoice) {
    if (playing === v.id) { audio.current?.pause(); setPlaying(null); return; }
    audio.current?.pause();
    const a = new Audio(fishSampleUrl(v.id));
    applyRate(a, getPlaybackRate());
    a.onended = () => setPlaying(null);
    a.onerror = () => { setPlaying(null); setErr('У голоса нет образца для прослушивания'); };
    audio.current = a;
    setPlaying(v.id);
    void a.play().catch(() => setPlaying(null));
  }

  return (
    <section className="fish-block" data-testid="voices-fish">
      <div className="fish-block-head">
        <h3 style={{ margin: 0 }}>Голоса Fish Drama 3 <span className="badge">{voices.length}</span></h3>
        <button type="button" className="btn sm" onClick={() => void reimport()} disabled={busy} data-testid="voices-fish-import">
          {busy ? 'Читаю папки…' : 'Перечитать папки с голосами'}
        </button>
      </div>
      <div className="muted small">Готовые голоса (описание + seed; «с образцом» — клон по закреплённому дублю на Runpod). Прослушать образец — бесплатно; назначение тоже бесплатное, озвучка платная и подтверждается при запуске.{folder ? ` Папка: ${folder}` : ''}</div>
      {msg && <div className="ok-msg" data-testid="voices-fish-msg">{msg}</div>}
      {err && <div className="err" role="alert" data-testid="voices-fish-err">{err}</div>}
      {voices.length === 0
        ? <div className="muted" style={{ padding: 8 }} data-testid="voices-fish-empty">Голосов Fish пока нет — положите наборы в папку голосов и нажмите «Перечитать папки».</div>
        : (
          <div className="fish-grid">
            {voices.map((v) => (
              <div key={v.id} className="fish-card" data-testid={`fish-${v.id}`}>
                <div className="fish-card-top">
                  <b className="fish-name">{v.name}</b>
                  <span className={'vlib-badge fish'}>{v.kind === 'anchored' ? 'с образцом' : 'по описанию'}</span>
                </div>
                <div className="muted small fish-desc">{v.voice_tag || v.description}</div>
                <div className="muted small" data-testid={`fish-seed-${v.id}`}>
                  {[GENDER[v.gender || ''] || '', `seed ${v.seed}`, v.design_seed != null && v.design_seed !== v.seed ? `подтверждён с образцом (дизайн ${v.design_seed})` : '', v.set === 'voice_candidates' ? 'набор A' : v.set === 'voices_fish' ? 'набор B' : ''].filter(Boolean).join(' · ')}
                </div>
                <div className="fish-actions">
                  <button type="button" className="btn ghost sm" disabled={!v.has_sample} onClick={() => play(v)} data-testid={`fish-play-${v.id}`} data-playing={playing === v.id ? '1' : '0'}>
                    {playing === v.id ? '■ Стоп' : '▶ Образец'}
                  </button>
                  <button type="button" className="btn sm" onClick={() => setAssign(v)} data-testid={`fish-assign-${v.id}`}>Назначить…</button>
                </div>
              </div>
            ))}
          </div>
        )}
      {assign && <FishAssignDialog voice={assign} projects={projects} onClose={() => setAssign(null)} onDone={(text) => { setAssign(null); setMsg(text); }} />}
    </section>
  );
}

function FishAssignDialog({ voice, projects, onClose, onDone }: { voice: FishVoice; projects: Project[]; onClose: () => void; onDone: (msg: string) => void }) {
  const [pid, setPid] = useState(projects[0]?.id || '');
  const [chars, setChars] = useState<ProjectDetail['characters']>([]);
  const [cid, setCid] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setCid('');
    if (!pid) { setChars([]); return; }
    let alive = true;
    void api.getProject(pid).then((d) => { if (alive) setChars(d.characters); }).catch(() => { if (alive) setChars([]); });
    return () => { alive = false; };
  }, [pid]);
  async function apply() {
    if (!pid || !cid) return;
    setBusy(true); setErr(null);
    try {
      const ch = await assignFishVoice(pid, cid, voice.id);
      onDone(`«${voice.name}» назначен: ${ch.name}. Уже озвученные реплики не тронуты.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" data-testid="fish-assign-dialog" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 420, width: 'calc(100vw - 24px)' }}>
        <h3>Назначить «{voice.name}»</h3>
        <label className="ve-row">Проект
          <select className="field" value={pid} onChange={(e) => setPid(e.target.value)} data-testid="fish-assign-project">
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label className="ve-row">Персонаж
          <select className="field" value={cid} onChange={(e) => setCid(e.target.value)} data-testid="fish-assign-char">
            <option value="">— выберите —</option>
            {chars.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        {err && <div className="err" role="alert">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 12 }}>
          <button type="button" className="btn ghost" onClick={onClose}>Отмена</button>
          <button type="button" className="btn primary" disabled={!cid || busy} onClick={() => void apply()} data-testid="fish-assign-apply">Назначить</button>
        </div>
      </div>
    </div>
  );
}
