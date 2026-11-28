/** pc7 voice editor workshop: compare strip of drafts, «Batch generation», «Assign…». */
import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '@/api/client';
import type { ProjectDetail } from '@/types/models';
import {
  assignEditorVoice,
  draftAudioUrl,
  estimateBatch,
  fmtUsd,
  jobsWord,
  startBatch,
  type Batch,
  type BatchEstimate,
  type BatchRequest,
  type Draft,
  type VoiceCard,
} from '@/api/voiceEditor';
import PaidConfirmDialog from './PaidConfirmDialog';
import { voiceSummary } from '@/lib/voice-modes';
import { applyRate, getPlaybackRate } from '@/lib/playback-rate';
import { rangeSelectIds } from '@/lib/rangeSelect';
import { t as tu } from '@/i18n';

/* ------------------------------------------------------------------ playback (one at a time) */
let sharedAudio: HTMLAudioElement | null = null;
export function useOnePlayer() {
  const [playing, setPlaying] = useState<string | null>(null);
  useEffect(() => () => { sharedAudio?.pause(); }, []);
  function toggle(id: string, url: string) {
    if (!sharedAudio) sharedAudio = new Audio();
    const a = sharedAudio;
    if (playing === id && !a.paused) { a.pause(); setPlaying(null); return; }
    a.pause();
    a.src = url;
    applyRate(a, getPlaybackRate());
    a.onended = () => setPlaying(null);
    void a.play().catch(() => setPlaying(null));
    setPlaying(id);
  }
  return { playing, toggle };
}

const pct = (v: number | null | undefined) => (v == null ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%`);

/* ------------------------------------------------------------------ compare strip */
export function DraftStrip({ drafts, anchorDraftId, onAnchor, onSaveAsVoice, onDelete, showDrift, readonly }: {
  drafts: Draft[]; anchorDraftId?: string | null; showDrift?: boolean; readonly?: boolean;
  onAnchor?: (d: Draft) => void; onSaveAsVoice?: (d: Draft) => void; onDelete?: (d: Draft) => void;
}) {
  const { playing, toggle } = useOnePlayer();
  if (!drafts.length) return null;
  return (
    <div className="draft-strip" data-testid="draft-strip">
      {drafts.map((d, i) => (
        <div key={d.id} className={'draft-row' + (anchorDraftId === d.id ? ' is-anchor' : '')} data-testid={`draft-${i}`} data-draft-id={d.id}>
          <button type="button" className="icon-btn draft-play" aria-label={playing === d.id ? tu('s.03498e395a') : tu('s.6aa61e4f0a')}
            onClick={() => toggle(d.id, draftAudioUrl(d.id))} data-testid={`draft-play-${i}`} data-playing={playing === d.id ? 'true' : 'false'}>
            {playing === d.id ? '❚❚' : '▶'}
          </button>
          <div className="draft-facts">
            <span title="seed">seed <b>{d.seed}</b></span>
            <span title={tu('s.77a319bd46')}>{(d.duration_ms / 1000).toFixed(2)} {tu('s.b40bbca36d')}</span>
            <span title={tu('s.491ea7bc16')}>{d.pitch_hz ? tu('t.d07c8038e6', { p0: Math.round(d.pitch_hz) }) : tu('s.ea3ccf65e8')}</span>
            <span title={d.asr ? tu('t.b3f7bf8dbb', { p0: d.asr.problem ? ': ' + d.asr.problem : '' }) : tu('s.1c41a055d2')} className={d.asr ? (d.asr.ok ? 'ok' : 'warn') : 'muted'}>
              {d.asr ? tu('t.da2ec574a9', { p0: Math.round(d.asr.similarity * 100) }) : 'ASR —'}
            </span>
            {showDrift && <span className={Math.abs(d.drift ?? 0) > 0.08 ? 'warn' : 'ok'} title={tu('s.97fb8565ed')} data-testid={`draft-drift-${i}`}>{tu('s.507e6c8cae')} {pct(d.drift)}</span>}
            {d.kind === 'stability' && <span className="muted draft-text">«{d.spoken || d.text}»</span>}
            {d.picked && <span className="badge ok" data-testid={`draft-picked-${i}`}>{d.picked.as === 'anchor' ? tu('s.fd90be2056') : tu('s.e205b827e0')}</span>}
            {anchorDraftId === d.id && !d.picked && <span className="badge ok">{tu('s.d7717b2d44')}</span>}
          </div>
          {!readonly && (
            <div className="draft-actions">
              {onAnchor && d.kind !== 'stability' && <button type="button" className="btn sm" onClick={() => onAnchor(d)} data-testid={`draft-anchor-${i}`}>{tu('s.d135484cca')}</button>}
              {onSaveAsVoice && d.kind !== 'stability' && <button type="button" className="btn ghost sm" onClick={() => onSaveAsVoice(d)} data-testid={`draft-save-voice-${i}`}>{tu('s.3791fe59f8')}</button>}
              {onDelete && <button type="button" className="btn ghost sm danger" onClick={() => onDelete(d)} data-testid={`draft-del-${i}`} data-action="delete-draft" title={tu('s.50282f44fd')}>{tu('s.86ea33aef5')}</button>}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ batch progress */
export function BatchProgress({ batch }: { batch: Batch }) {
  const pctDone = batch.jobs ? Math.round(((batch.done + batch.failed) / batch.jobs) * 100) : 0;
  const label: Record<Batch['status'], string> = { queued: tu('s.81e54bd8de'), running: tu('s.2e513beba3'), done: tu('s.15465696c6'), partial: tu('s.2c770e3a64'), error: tu('s.c394f7f85f'), cancelled: tu('s.037aac4ca4'), interrupted: tu('s.daa81a858f') };
  return (
    <div className="batch-progress" data-testid={`batch-progress-${batch.id}`} data-status={batch.status}>
      <div className="batch-progress-head">
        <b>{batch.label}</b>
        <span className="muted">{batch.kind === 'stability' ? tu('s.a680f9f6d6') : tu('s.d691dcf9bd')} · {batch.done}/{batch.jobs}{batch.failed ? tu('t.f36af597fe', { p0: batch.failed }) : ''} · {label[batch.status]}{batch.usd_spent ? ` · ${fmtUsd(batch.usd_spent)}` : ''}</span>
      </div>
      <div className="bar"><div style={{ width: `${pctDone}%` }} /></div>
      {!!batch.errors?.length && <div className="err" style={{ fontSize: 12 }}>{batch.errors[batch.errors.length - 1]}</div>}
      {batch.stability && batch.stability.max_drift != null && (
        <div className={batch.stability.stable ? 'ok-msg' : 'warn'} data-testid="stability-verdict">
          {batch.stability.stable ? tu('s.ba4e0ab4db') : tu('s.8f4043ee50')}{tu('s.1fcc565cac')} {pct(batch.stability.max_drift)}
        </div>
      )}
    </div>
  );
}

/** Estimate → (paid: one confirm dialog) → start. Returns the started batch through onStarted. */
export function useBatchRunner(onStarted: (b: Batch, est: BatchEstimate) => void, onError: (m: string) => void) {
  const [pending, setPending] = useState<{ req: BatchRequest; est: BatchEstimate; title: string } | null>(null);
  const [busy, setBusy] = useState(false);
  async function request(req: BatchRequest, title: string) {
    try {
      const est = await estimateBatch(req);
      if (est.estimate.paid) { setPending({ req, est, title }); return; }
      const b = await startBatch({ ...req, rng_seed: est.rng_seed });
      onStarted(b, est);
    } catch (e) {
      onError(e instanceof Error ? e.message : tu('s.7b3157a166'));
    }
  }
  async function confirm() {
    if (!pending) return;
    setBusy(true);
    try {
      const b = await startBatch({ ...pending.req, rng_seed: pending.est.rng_seed, confirm_token: pending.est.confirm_token });
      onStarted(b, pending.est);
      setPending(null);
    } catch (e) {
      onError(e instanceof Error ? e.message : tu('s.7b3157a166'));
    } finally {
      setBusy(false);
    }
  }
  const dialog = pending ? (
    <PaidConfirmDialog
      open
      title={pending.title}
      busy={busy}
      coldStart={pending.est.estimate.cold_start}
      limitUsd={pending.est.estimate.limit_usd}
      lines={[
        { label: pending.req.kind === 'stability' ? tu('s.2cae80a732') : tu('t.47e1c55ec3', { p0: pending.est.voices.length > 1 ? tu('t.c0687f99e6', { p0: pending.est.voices.length }) : '', p1: pending.est.texts.length > 1 ? tu('t.4807194a6e', { p0: pending.est.texts.length }) : '', p2: pending.est.voices[0]?.seeds.length ?? 0 }), jobs: pending.est.estimate.jobs, usd: pending.est.estimate.usd_total },
        ...(pending.est.stability ? [{ label: tu('s.4ef76ef6e6'), jobs: pending.est.stability.jobs, usd: pending.est.stability.usd_total }] : []),
      ]}
      note={pending.est.stability ? <span className="muted" style={{ fontSize: 12 }}>{tu('s.9536da540e')}</span> : undefined}
      onClose={() => setPending(null)}
      onConfirm={() => void confirm()}
    />
  ) : null;
  return { request, dialog };
}

/* ------------------------------------------------------------------ «Batch generation» */
export function BatchPanel({ cards, currentId, currentParams, defaultPhrase, phraseOptions, projectId, onStarted, onError, onClose }: {
  cards: VoiceCard[]; currentId?: string | null; currentParams?: BatchRequest['voices'][number]['params'];
  defaultPhrase: string; phraseOptions?: string[]; projectId?: string | null;
  onStarted: (b: Batch, est: BatchEstimate) => void; onError: (m: string) => void; onClose?: () => void;
}) {
  const [picked, setPicked] = useState<string[]>(currentId ? [currentId] : currentParams ? ['__current__'] : []);
  const [phrases, setPhrases] = useState(defaultPhrase);
  const [mode, setMode] = useState<'n' | 'range'>('n');
  const [n, setN] = useState(4);
  const [from, setFrom] = useState(1);
  const [to, setTo] = useState(4);
  const [label, setLabel] = useState('');
  const runner = useBatchRunner(onStarted, onError);
  const texts = phrases.split('\n').map((t) => t.trim()).filter(Boolean).slice(0, 5);
  const seedsPer = mode === 'n' ? n : Math.max(0, Math.min(16, Math.abs(to - from) + 1));
  const total = picked.length * Math.max(1, texts.length) * seedsPer;
  const options = useMemo(() => cards.filter((c) => !(c.engine === 'fish' && !c.params.description && !c.has_anchor)), [cards]);

  const pickAnchor = useRef<string | null>(null);
  function toggle(id: string, shift = false) {
    // pc8: Shift+click picks the whole range from the last clicked voice (still at most 8)
    const order = [...(currentParams && !currentId ? ['__current__'] : []), ...options.map((c) => c.id)];
    const anchor = pickAnchor.current;
    setPicked((p) => {
      const value = !p.includes(id);
      const next = shift ? rangeSelectIds(order, p, anchor, id, value, true) : (value ? [...p, id] : p.filter((x) => x !== id));
      return next.slice(0, 8);
    });
    pickAnchor.current = id;
  }
  function run() {
    const voices = picked.map((id) => (id === '__current__' ? { params: currentParams } : id === currentId && currentParams ? { voice_id: id, params: currentParams } : { voice_id: id }));
    const req: BatchRequest = { kind: 'variants', voices, texts, project_id: projectId, label: label.trim() || undefined };
    if (mode === 'n') req.n = n; else { req.seed_from = from; req.seed_to = to; }
    void runner.request(req, tu('s.b4635edd61'));
  }
  return (
    <div className="batch-panel panel" data-testid="batch-panel">
      <div className="batch-panel-head"><h3>{tu('s.b4635edd61')}</h3>{onClose && <button type="button" className="btn ghost sm" onClick={onClose}>{tu('s.4faa82f560')}</button>}</div>
      <div className="batch-grid">
        <div>
          <div className="muted" style={{ fontSize: 12 }}>{tu('s.956a0eb104')}</div>
          <div className="batch-voices" data-testid="batch-voices">
            {currentParams && !currentId && (
              <label className="batch-voice"><input type="checkbox" checked={picked.includes('__current__')} onChange={() => { /* onClick */ }} onClick={(e) => toggle('__current__', e.shiftKey)} data-testid="batch-voice-current" /> {tu('s.b2b52ed479')}</label>
            )}
            {options.map((c) => (
              <label key={c.id} className="batch-voice"><input type="checkbox" checked={picked.includes(c.id)} onChange={() => { /* onClick */ }} onClick={(e) => toggle(c.id, e.shiftKey)} data-testid={`batch-voice-${c.id}`} /> <span className="batch-voice-name">{c.name}</span> <span className="muted">{c.engine === 'fish' ? 'Fish' : 'Qwen'}</span></label>
            ))}
          </div>
        </div>
        <div>
          <label className="ve-row">{tu('s.822085b46f')}<textarea className="field" rows={3} value={phrases} onChange={(e) => setPhrases(e.target.value)} data-testid="batch-phrases" />
          </label>
          {!!phraseOptions?.length && (
            <select className="field" value="" onChange={(e) => e.target.value && setPhrases((p) => (p.trim() ? `${p.trim()}\n${e.target.value}` : e.target.value))} data-testid="batch-phrase-line">
              <option value="">{tu('s.c9d0b4d7b9')}</option>
              {phraseOptions.slice(0, 200).map((t, i) => <option key={i} value={t}>{t.slice(0, 80)}</option>)}
            </select>
          )}
          <div className="seg" style={{ marginTop: 8 }}>
            <button type="button" className={mode === 'n' ? 'on' : ''} onClick={() => setMode('n')} data-testid="batch-mode-n">{tu('s.63f78c8c1d')}</button>
            <button type="button" className={mode === 'range' ? 'on' : ''} onClick={() => setMode('range')} data-testid="batch-mode-range">{tu('s.452d7c6b5d')}</button>
          </div>
          {mode === 'n' ? (
            <label className="ve-row">{tu('s.656f2312fa')}<input className="field" type="number" min={1} max={8} value={n} onChange={(e) => setN(Math.max(1, Math.min(8, +e.target.value || 1)))} data-testid="batch-n" />
            </label>
          ) : (
            <div className="ve-row2">
              <label className="ve-row">{tu('s.9398ebafb7')}<input className="field" type="number" value={from} onChange={(e) => setFrom(+e.target.value)} data-testid="batch-seed-from" /></label>
              <label className="ve-row">{tu('s.94d3f65fa6')}<input className="field" type="number" value={to} onChange={(e) => setTo(+e.target.value)} data-testid="batch-seed-to" /></label>
            </div>
          )}
          <label className="ve-row">{tu('s.7aaf3e832b')}<input className="field" value={label} onChange={(e) => setLabel(e.target.value)} data-testid="batch-label" placeholder={tu('s.fd31c97513')} />
          </label>
        </div>
      </div>
      <div className="ve-variants-bar">
        <span data-testid="batch-total">{tu('s.c60f9b0c01')} {total} {jobsWord(total)}</span>
        <button type="button" className="btn primary" disabled={!picked.length || !total || total > 64} onClick={run} data-testid="batch-run">{tu('s.d6f914be07')}</button>
        {total > 64 && <span className="err">{tu('s.c85cbfb5e8')}</span>}
      </div>
      {runner.dialog}
    </div>
  );
}

/* ------------------------------------------------------------------ «Assign…» */
export function AssignDialog({ open, voiceId, voiceName, voiceRef, projectId, onClose, onDone }: {
  open: boolean; voiceId: string; voiceName: string; voiceRef: string; projectId: string | null;
  onClose: () => void; onDone: (msg: string) => void;
}) {
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [projects, setProjects] = useState<Array<{ id: string; name: string }>>([]);
  const [pid, setPid] = useState<string | null>(projectId);
  const [sel, setSel] = useState<string[]>([]);
  const assignAnchor = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const first = useRef(true);
  useEffect(() => {
    if (!open) return;
    if (first.current) { first.current = false; api.listProjects().then((ps) => { setProjects(ps); if (!pid && ps[0]) setPid(ps[0].id); }).catch(() => undefined); }
  }, [open]);
  useEffect(() => {
    if (!open || !pid) return;
    api.getProject(pid).then(setDetail).catch(() => setDetail(null));
    setSel([]);
  }, [open, pid]);
  if (!open) return null;
  const chars = detail?.characters ?? [];
  const voiced = (cid: string) => (detail?.lines ?? []).filter((l) => l.character_id === cid && l.audio_path).length;
  const has = (c: (typeof chars)[number]) => ((c.voice_profile as { editor_voice_id?: string; fish_voice_id?: string }).editor_voice_id || (c.voice_profile as { fish_voice_id?: string }).fish_voice_id) === voiceId;
  const kept = sel.reduce((a, cid) => a + voiced(cid), 0);

  async function apply() {
    if (!pid || !sel.length) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await assignEditorVoice(voiceId, pid, sel);
      const k = Object.values(r.kept_takes).reduce((a, b) => a + b, 0);
      onDone(tu('t.916f558ca5', { p0: voiceName, p1: r.assigned.map((a) => a.character_name).join(', '), p2: k ? tu('t.2e490f3ded', { p0: k }) : '' }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : tu('s.c209f88577'));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal assign-dialog" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} data-testid="assign-dialog">
        <header className="modal-head"><h2 style={{ fontSize: 18 }}>{tu('s.f1158bdada')}{voiceName}»</h2><button type="button" className="icon-btn" onClick={onClose} aria-label={tu('s.4ae50d3073')}>×</button></header>
        <div className="muted" style={{ fontSize: 12 }}>{tu('s.d11e6066b5')}{voiceRef.split('@')[1]}{tu('s.b3f3899d6b')}</div>
        {projects.length > 1 && (
          <select className="field" value={pid ?? ''} onChange={(e) => setPid(e.target.value)} data-testid="assign-project" style={{ margin: '8px 0' }}>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        <div className="assign-list" data-testid="assign-list">
          {chars.map((c) => (
            <label key={c.id} className="assign-row" data-testid={`assign-row-${c.id}`}>
              <input type="checkbox" checked={sel.includes(c.id)} onChange={() => { /* onClick */ }}
                onClick={(e) => {
                  const shift = e.shiftKey; // pc8: Shift+click = the range from the last clicked character
                  const anchor = assignAnchor.current;
                  setSel((s) => rangeSelectIds(chars.map((x) => x.id), s, anchor, c.id, !s.includes(c.id), shift));
                  assignAnchor.current = c.id;
                }} data-testid={`assign-char-${c.name}`} />
              <span className="assign-name">{c.name}</span>
              <span className="muted assign-now">{has(c) ? <span className="badge ok">{tu('s.cdffc99025')}</span> : tu('t.02cfd202f6', { p0: voiceSummary(c.voice_profile as never) })}{voiced(c.id) ? tu('t.b2d75effa1', { p0: voiced(c.id) }) : ''}</span>
            </label>
          ))}
          {!chars.length && <div className="muted">{tu('s.19fa4cb13b')}</div>}
        </div>
        {kept > 0 && <div className="warn" style={{ fontSize: 12, marginTop: 6 }} data-testid="assign-kept">{kept} {tu('s.24ca9383e9')}</div>}
        {err && <div className="err">{err}</div>}
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onClose}>{tu('s.0ec753be8d')}</button>
          <button type="button" className="btn primary" disabled={!sel.length || busy} onClick={() => void apply()} data-testid="assign-apply">{tu('s.fe1285855f')} {sel.length ? ` (${sel.length})` : ''}</button>
        </div>
      </div>
    </div>
  );
}
