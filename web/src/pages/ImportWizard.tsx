import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '@/api/client';
import { AppShell } from '@/components/Chrome';
import { IPlus, IXmark, IUpload, ISpark } from '@/components/Icons';
import { estimateRequest, type CostEstimate } from '@/lib/xai-cost';
import { formatUsd } from '@/lib/format';
import XaiConfirmDialog from '@/components/XaiConfirmDialog';
import { useAppState } from '@/store/AppState';
import {
  estimatePreview,
  extFmt,
  importScript,
  previewLinesToText,
  parsePreview,
  patchCharacterVoice,
  createRequest,
  confirmRequest,
  isActive,
  ticketErrorText,
  type ParsePreviewResult,
} from '@/api/xai-flow';
import VoicePicker, { EMPTY_DRAFT, type VoiceDraft } from '@/components/VoicePicker';
import { patchCharacter, uploadReference, ReferenceTooLongError } from '@/api/production';
import { suggestSpeaker } from '@/lib/voice-modes';
import { t as tu } from '@/i18n';

const steps = () => [tu('s.48b486d9c5'), tu('s.93970437e2'), tu('s.b4a4a8bb84'), tu('s.d7b43210e5')] as const;
const ACCEPT = '.txt,.md,.docx,.json,.srt,text/plain,application/json';

// pc-run-fixes-6: the same picker as the profile and the voice setup (plain names, preset list,
// «Listen to a sample phrase» in every mode; a clone's file is uploaded right after «Create»).
const DEFAULT_VOICE: VoiceDraft = { ...EMPTY_DRAFT };

export default function ImportWizard() {
  const nav = useNavigate();
  const { settings, patchSettings } = useAppState();
  const [step, setStep] = useState(0);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [method, setMethod] = useState<'xai' | 'local'>('local');
  const [text, setText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ParsePreviewResult | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [parsing, setParsing] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voices, setVoices] = useState<Record<string, VoiceDraft>>({});
  const [refFiles, setRefFiles] = useState<Record<string, File>>({});
  const [dragOver, setDragOver] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const parsedChars = preview?.characters ?? [];

  const [serverEstimate, setServerEstimate] = useState<CostEstimate | null>(null);

  // pc-run-fixes #4: the price comes from the server (real prompt + schema + JSON payload).
  // The local formula below is only a fallback while the server answer is pending.
  useEffect(() => {
    const body = file ? previewLinesToText(preview?.lines ?? []) : text;
    if (!body.trim()) {
      setServerEstimate(null);
      return;
    }
    let cancelled = false;
    const t = setTimeout(() => {
      estimatePreview({ mode: 'format-only', text: body, fmt: 'txt' })
        .then((e) => { if (!cancelled) setServerEstimate(e); })
        .catch(() => { if (!cancelled) setServerEstimate(null); });
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [text, file, preview]);

  const localEstimate = useMemo(
    () => {
      const fromPreview = (preview?.lines ?? []).reduce((n, l) => {
        const rec = l as Record<string, unknown>;
        return n + String(rec.original_text || rec.marked_text || rec.text || '').length;
      }, 0);
      const chars = fromPreview || text.length || (file ? file.size : 0);
      return estimateRequest({
        chars,
        mode: 'format-only',
        project_spent_usd: 0,
        project_budget_usd: settings?.project_budget_usd ?? 0,
        session_spent_usd: 0,
      });
    },
    [text, file, preview, settings],
  );
  const estimate: CostEstimate = serverEstimate
    ? { ...serverEstimate, project_budget_usd: settings?.project_budget_usd ?? 0 }
    : localEstimate;

  async function runPreview(nextText: string, nextFile: File | null) {
    if (!nextText.trim() && !nextFile) {
      setPreview(null);
      return;
    }
    setParsing(true);
    setPreviewError(null);
    try {
      const result = await parsePreview({
        text: nextFile ? undefined : nextText,
        file: nextFile || undefined,
        fmt: extFmt(nextFile?.name) || 'txt',
      });
      setPreview(result);
      const draft: Record<string, VoiceDraft> = {};
      result.characters.forEach((ch, i) => {
        draft[ch.name] = voices[ch.name] || voices[ch.id] || { ...DEFAULT_VOICE, qwen_speaker: suggestSpeaker(i) };
      });
      setVoices(draft);
    } catch (e) {
      setPreview(null);
      setPreviewError(e instanceof Error ? e.message : tu('s.8c7924dcfe'));
    } finally {
      setParsing(false);
    }
  }

  function onPickFile(f: File | null) {
    setFile(f);
    if (f) void runPreview('', f);
  }

  function onTextChange(value: string) {
    setText(value);
    setFile(null);
    void runPreview(value, null);
  }

  function canGo(from: number, to: number): string {
    if (to <= from) return '';
    if (!name.trim()) return tu('s.7cd40358bb');
    if (to >= 2 && !text.trim() && !file) return tu('s.27f66007c9');
    if (to >= 3 && !preview && !parsing) return tu('s.8e04303855');
    return '';
  }

  function go(to: number) {
    const reason = canGo(step, to);
    if (reason) {
      setError(reason);
      return;
    }
    setError(null);
    setStep(to);
  }

  async function finish(sendXai: boolean, toVoices = false) {
    setBusy(true);
    setError(null);
    try {
      const project = await api.createProject({
        name: name.trim(),
        description,
        text,
        parse_method: method,
      });
      const imported = await importScript(project.id, {
        text: file ? undefined : text,
        file: file || undefined,
        fmt: extFmt(file?.name) || 'txt',
      });
      for (const ch of imported.characters) {
        const draft = voices[ch.name] || voices[ch.id];
        if (!draft) continue;
        await patchCharacterVoice(project.id, ch.id, {
          mode: draft.mode,
          qwen_speaker: draft.qwen_speaker || null,
          voice_description: draft.voice_description || null,
        });
        if (draft.reference_transcript) {
          await patchCharacter(project.id, ch.id, { voice_profile: {
            mode: draft.mode, qwen_speaker: draft.qwen_speaker || null,
            voice_description: draft.voice_description || null, reference_transcript: draft.reference_transcript,
          } });
        }
        const f = refFiles[ch.name];
        if (f && draft.mode === 'clone') {
          try {
            try {
              await uploadReference(project.id, ch.id, f, draft.reference_transcript || undefined);
            } catch (e) {
              // do_utra #4: a long recording → the best 3–15 s; the cut can be changed in the profile
              if (!(e instanceof ReferenceTooLongError)) throw e;
              await uploadReference(project.id, ch.id, f, draft.reference_transcript || undefined, false, { trim_auto: true });
            }
          } catch (e) {
            setError(tu('t.24bad036c8', { p0: ch.name, p1: e instanceof Error ? e.message : tu('s.c394f7f85f') }));
          }
        }
      }
      if (sendXai) {
        // pc-run-fixes-9: a ticket; a long answer is followed by its card in the editor
        const created = await createRequest(project.id, { mode: 'format-only', scope: 'project', confirm: true });
        const log = created.needsConfirm ? await confirmRequest(created.log.id) : created.log;
        if (log.status === 'sent' || log.status === 'cached') {
          nav(`/project/${project.id}/diff?request=${encodeURIComponent(log.id)}`);
          return;
        }
        if (!isActive(log)) setError(tu('t.0e71a75280', { p0: ticketErrorText(log) }));
        nav(`/project/${project.id}`);
        return;
      }
      nav(toVoices ? `/project/${project.id}/voices` : `/project/${project.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : tu('s.de9c3f4d8a'));
    } finally {
      setBusy(false);
      setConfirm(false);
    }
  }

  function onCreate(toVoices = false) {
    if (canGo(step, 3)) {
      setError(canGo(step, 3));
      return;
    }
    if (method === 'xai') {
      setConfirm(true);
      return;
    }
    void finish(false, toVoices);
  }

  return (
    <AppShell dataScreen="import" title={<span className="muted">{tu('s.9860d6fcdf')}</span>}>
      <div className="page markup-import">
        <div className="wizard">
          <div className="page-head">
            <h2><IPlus /> {tu('s.9dd04df865')}</h2>
            <button className="icon-btn" onClick={() => nav('/')} aria-label={tu('s.4ae50d3073')}><IXmark /></button>
          </div>
          <p className="muted" style={{ marginBottom: 12 }}>{tu('s.b9f6f41936')}</p>
          <div className="steps">
            {steps().map((s, i) => (
              <button
                key={s}
                type="button"
                className={'step' + (i === step ? ' active' : '') + (i < step ? ' done' : '')}
                onClick={() => go(i)}
              >
                <span className="n">{i + 1}</span> {s}
              </button>
            ))}
          </div>

          {step === 0 && (
            <div className="wizard-grid">
              <div>
                <label>{tu('s.7a2e023dff')}</label>
                <input
                  className="field"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  style={{ margin: '6px 0 12px' }}
                  data-testid="import-name"
                />
                <label>{tu('s.afa4d3f87d')}</label>
                <textarea className="field" rows={3} value={description} onChange={(e) => setDescription(e.target.value.slice(0, 500))} style={{ margin: '6px 0 4px' }} />
                <div className="muted" style={{ textAlign: 'right', fontSize: 11, marginBottom: 12 }}>{description.length} / 500</div>
              </div>
            </div>
          )}

          {step === 1 && (
            <div className="wizard-grid">
              <div>
                <label>{tu('s.d26143db5c')}</label>
                <div
                  className={'drop' + (dragOver ? ' over' : '')}
                  style={{ marginTop: 6 }}
                  onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragOver(false);
                    const f = e.dataTransfer.files[0];
                    if (f) onPickFile(f);
                  }}
                >
                  <IUpload size={22} />
                  <div>{tu('s.f9b93304e1')}</div>
                  <div className="dim">{tu('s.5b03f37535')}</div>
                  <input
                    ref={fileRef}
                    type="file"
                    accept={ACCEPT}
                    hidden
                    data-testid="import-file"
                    onChange={(e) => onPickFile(e.target.files?.[0] ?? null)}
                  />
                  <button className="btn sm" style={{ marginTop: 8 }} type="button" onClick={() => fileRef.current?.click()}>
                    {tu('s.8cdc51667a')}</button>
                  {file && <div className="muted" style={{ marginTop: 8 }}>{tu('s.96ac799e10')} {file.name}</div>}
                  <div style={{ marginTop: 8, display: 'flex', gap: 6, justifyContent: 'center' }}>
                    {['TXT', 'MD', 'DOCX', 'JSON', 'SRT'].map((f) => <span key={f} className="tag">{f}</span>)}
                  </div>
                  <textarea
                    className="field"
                    rows={6}
                    placeholder={tu('s.cfdfde4154')}
                    value={text}
                    onChange={(e) => onTextChange(e.target.value)}
                    style={{ marginTop: 10 }}
                    data-testid="import-text"
                  />
                </div>
              </div>
              <PreviewPanel preview={preview} parsing={parsing} error={previewError} />
            </div>
          )}

          {step === 2 && (
            <div>
              <PreviewPanel preview={preview} parsing={parsing} error={previewError} />
              <div className="panel" style={{ marginTop: 16 }}>
                <b>{tu('s.b5d7fcbbb1')}</b>
                <label className="check" style={{ marginTop: 10 }}>
                  <input type="radio" name="parse-method" checked={method === 'xai'} onChange={() => setMethod('xai')} />
                  <span>
                    <b>{tu('s.dfccaddc6c')}</b>
                    <div className="muted">{tu('s.7daa044106')}</div>
                    <div className="muted" data-testid="import-xai-estimate" data-source={serverEstimate ? 'server' : 'local'}><ISpark size={12} /> {tu('s.3f444ad61c')} {formatUsd(estimate.est_cost_usd, 3)}{serverEstimate ? '' : tu('s.8f21ef8257')}</div>
                  </span>
                </label>
                <label className="check" style={{ marginTop: 10 }}>
                  <input type="radio" name="parse-method" checked={method === 'local'} onChange={() => setMethod('local')} />
                  <span>
                    <b>{tu('s.a6dc609ec9')}</b>
                    <div className="muted">{tu('s.4b0225da1f')}</div>
                  </span>
                </label>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="panel">
              <b>{tu('s.ff0d71f9d7')}</b>
              <p className="muted">{tu('s.6423fa5fea')}</p>
              {parsedChars.length === 0 && <div className="muted">{tu('s.4195e14c02')}</div>}
              {parsedChars.map((ch, i) => {
                const draft = voices[ch.name] || DEFAULT_VOICE;
                return (
                  <div key={ch.id} className="vs-card voice-assign" data-testid="voice-assign">
                    <div className="vs-card-head"><strong>{ch.name}</strong></div>
                    <VoicePicker
                      draft={draft}
                      onChange={(next) => setVoices((v) => ({ ...v, [ch.name]: next }))}
                      testPrefix={`wiz-${i}`}
                      onUpload={(f) => setRefFiles((m) => ({ ...m, [ch.name]: f }))}
                      pendingFileName={refFiles[ch.name]?.name ?? null}
                    />
                  </div>
                );
              })}
            </div>
          )}

          {error && <div className="err" role="alert" style={{ marginTop: 12 }}>{error}</div>}

          <div className="modal-actions">
            <button className="btn ghost" type="button" onClick={() => (step === 0 ? nav('/') : go(step - 1))}>
              {tu('s.9c760a40b5')}</button>
            {step < 3 ? (
              <button className="btn primary" type="button" onClick={() => go(step + 1)} data-testid="import-next">{tu('s.5b731413e3')}</button>
            ) : (
              <>
                {/* Yuzi #12: one main button on the last step; skipping the voices is a text link, not a twin button */}
                <button className="link-btn" type="button" onClick={() => onCreate(false)} disabled={busy} data-testid="import-create" title={tu('s.d1a1f2e36a')}>
                  {tu('s.f0f239a4e0')}</button>
                <button className="btn primary" type="button" onClick={() => onCreate(true)} disabled={busy} data-testid="import-create-voices" title={tu('s.e09533ecf7')}>
                  <ISpark /> {busy ? tu('s.78de681552') : tu('s.86180c114c')}
                </button>
              </>
            )}
          </div>
        </div>
      </div>
      {settings && (
        <XaiConfirmDialog
          open={confirm}
          estimate={estimate}
          settings={settings}
          mode="format-only"
          onClose={() => setConfirm(false)}
          onConfirm={() => void finish(true)}
          onChangeSkipBelow={(n) => void patchSettings({ skip_confirm_below_tokens: n })}
          onChangeStyle={(s) => void patchSettings({ system_prompt_style: s })}
        />
      )}
    </AppShell>
  );
}

function PreviewPanel({
  preview,
  parsing,
  error,
}: {
  preview: ParsePreviewResult | null;
  parsing: boolean;
  error: string | null;
}) {
  const characters = preview?.characters ?? [];
  const scenes = preview?.scenes ?? [];
  const lines = preview?.lines ?? [];
  return (
    <div className="panel" data-testid="parse-preview">
      <div style={{ display: 'flex', justifyContent: 'space-between' }}>
        <b>{tu('s.954a5e3f98')}</b>
        {parsing ? <span className="muted">{tu('s.f9de8697ba')}</span> : characters.length || scenes.length
          ? <span className="ok">{tu('s.1258435847')}</span>
          : <span className="muted">{tu('s.d0dd940c4c')}</span>}
      </div>
      {error && <div className="err" style={{ marginTop: 8 }}>{error}</div>}
      <div className="muted" style={{ margin: '10px 0 6px' }}>{tu('s.e2924f5a9b')}</div>
      <div className="tags" data-testid="preview-characters">
        {characters.length
          ? characters.map((c) => <span key={c.id} className="tag">{c.name}</span>)
          : <span className="muted">{tu('s.c9d81ae538')}</span>}
      </div>
      <div className="muted" style={{ margin: '14px 0 6px' }}>
        {tu('s.154f995e2b')} {scenes.length ? <span className="badge" style={{ marginLeft: 8 }}>{scenes.length}</span> : null}
      </div>
      {scenes.map((s, i) => (
        <div key={String(s.id ?? i)} style={{ padding: '4px 0' }}>
          <span className="badge">{i + 1}</span> {String(s.title ?? '')}
        </div>
      ))}
      <div className="muted" style={{ marginTop: 8 }}>{tu('s.a1e6a86db6')} {scenes.length} {tu('s.c8caa0337b')} {lines.length}</div>
      {preview?.warnings?.length ? (
        <div className="muted" style={{ marginTop: 8 }}>
          {tu('s.fd476c2b4e')} {preview.warnings.join('; ')}
        </div>
      ) : null}
    </div>
  );
}
