/**
 * pc-run-fixes-7 D4: the Fish Drama 3 library on the «Voices» page (before: only in the character
 * profile and the project wizard). Lists the imported voices (anchored / design, the confirmed
 * seed — D5), plays the free sample, re-reads the voice folders and assigns a voice to a
 * character of any project. Assigning is free; synthesis is paid later and confirmed there.
 */
import { useEffect, useRef, useState } from 'react';
import { api } from '@/api/client';
import { assignFishVoice, fishSampleUrl, importFishVoices, listFishVoices, type FishVoice } from '@/api/production';
import type { Project, ProjectDetail } from '@/types/models';
import { applyRate, getPlaybackRate } from '@/lib/playback-rate';
import { t as tu } from '@/i18n';

const genderLabel = (g: string) => ({ female: tu('s.0b62cedcad'), male: tu('s.136c640722') } as Record<string, string>)[g] ?? g;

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
      setMsg(tu('t.b5e7437568', { p0: r.added.length, p1: r.updated.length, p2: r.unchanged.length, p3: r.errors.length ? tu('t.8b25114525', { p0: r.errors.length }) : '' }));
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
    a.onerror = () => { setPlaying(null); setErr(tu('s.7318c523b3')); };
    audio.current = a;
    setPlaying(v.id);
    void a.play().catch(() => setPlaying(null));
  }

  return (
    <section className="fish-block" data-testid="voices-fish">
      <div className="fish-block-head">
        <h3 style={{ margin: 0 }}>{tu('s.e5f7186e4b')}{' '}<span className="badge">{voices.length}</span></h3>
        <button type="button" className="btn sm" onClick={() => void reimport()} disabled={busy} data-testid="voices-fish-import">
          {busy ? tu('s.fd11584abc') : tu('s.b22190a8ae')}
        </button>
      </div>
      <div className="muted small">{tu('s.f722a0bff2')} {folder ? tu('t.81c0984665', { p0: folder }) : ''}</div>
      {msg && <div className="ok-msg" data-testid="voices-fish-msg">{msg}</div>}
      {err && <div className="err" role="alert" data-testid="voices-fish-err">{err}</div>}
      {voices.length === 0
        ? <div className="muted" style={{ padding: 8 }} data-testid="voices-fish-empty">{tu('s.3518ff590e')}</div>
        : (
          <div className="fish-grid">
            {voices.map((v) => (
              <div key={v.id} className="fish-card" data-testid={`fish-${v.id}`}>
                <div className="fish-card-top">
                  <b className="fish-name">{v.name}</b>
                  <span className={'vlib-badge fish'}>{v.kind === 'anchored' ? tu('s.c9262bcbd6') : tu('s.4cab979593')}</span>
                </div>
                <div className="muted small fish-desc">{v.voice_tag || v.description}</div>
                <div className="muted small" data-testid={`fish-seed-${v.id}`}>
                  {[genderLabel(v.gender || '') || '', `seed ${v.seed}`, v.design_seed != null && v.design_seed !== v.seed ? tu('t.20ae55f297', { p0: v.design_seed }) : '', v.set === 'voice_candidates' ? tu('s.98f8b5bdef') : v.set === 'voices_fish' ? tu('s.54327829aa') : ''].filter(Boolean).join(' · ')}
                </div>
                <div className="fish-actions">
                  <button type="button" className="btn ghost sm" disabled={!v.has_sample} onClick={() => play(v)} data-testid={`fish-play-${v.id}`} data-playing={playing === v.id ? '1' : '0'} title={v.has_sample ? tu('s.1fdd77c5b5') : tu('s.4c456e330e')}>
                    {playing === v.id ? tu('s.4cde873e94') : tu('s.9c24c17ece')}
                  </button>
                  <button type="button" className="btn sm" onClick={() => setAssign(v)} data-testid={`fish-assign-${v.id}`}>{tu('s.630e419115')}</button>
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
      onDone(tu('t.dde0d2ddc4', { p0: voice.name, p1: ch.name }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" data-testid="fish-assign-dialog" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 420, width: 'calc(100vw - 24px)' }}>
        <h3>{tu('s.f1158bdada')}{voice.name}»</h3>
        <label className="ve-row">{tu('s.48b486d9c5')}<select className="field" value={pid} onChange={(e) => setPid(e.target.value)} data-testid="fish-assign-project">
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label className="ve-row">{tu('s.0d49f60bf9')}<select className="field" value={cid} onChange={(e) => setCid(e.target.value)} data-testid="fish-assign-char">
            <option value="">{tu('s.533af9f788')}</option>
            {chars.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        {err && <div className="err" role="alert">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 12 }}>
          <button type="button" className="btn ghost" onClick={onClose}>{tu('s.0ec753be8d')}</button>
          <button type="button" className="btn primary" disabled={!cid || busy} onClick={() => void apply()} data-testid="fish-assign-apply">{tu('s.fe1285855f')}</button>
        </div>
      </div>
    </div>
  );
}
