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

const STEPS = ['Проект', 'Текст', 'Разбор', 'Голоса'] as const;
const ACCEPT = '.txt,.md,.docx,.json,.srt,text/plain,application/json';

// pc-run-fixes-6: the same picker as the profile and the voice setup (plain names, preset list,
// «Прослушать пробную фразу» in every mode; a clone's file is uploaded right after «Создать»).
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
      setPreviewError(e instanceof Error ? e.message : 'Не удалось разобрать файл');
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
    if (!name.trim()) return 'Укажите название проекта';
    if (to >= 2 && !text.trim() && !file) return 'Загрузите или вставьте текст пьесы';
    if (to >= 3 && !preview && !parsing) return 'Сначала дождитесь разбора текста';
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
            setError(`${ch.name}: образец не загружен — ${e instanceof Error ? e.message : 'ошибка'}. Загрузите его в «Голосах».`);
          }
        }
      }
      if (sendXai) {
        // pc-run-fixes-9: a ticket; a long answer is followed by its card in the editor
        const created = await createRequest(project.id, { mode: 'format-only', confirm: true });
        const log = created.needsConfirm ? await confirmRequest(created.log.id) : created.log;
        if (log.status === 'sent' || log.status === 'cached') {
          nav(`/project/${project.id}/diff?request=${encodeURIComponent(log.id)}`);
          return;
        }
        if (!isActive(log)) setError(`${ticketErrorText(log)} Проект уже создан.`);
        nav(`/project/${project.id}`);
        return;
      }
      nav(toVoices ? `/project/${project.id}/voices` : `/project/${project.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось создать проект');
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
    <AppShell dataScreen="import" title={<span className="muted">TTS Платформа</span>}>
      <div className="page markup-import">
        <div className="wizard">
          <div className="page-head">
            <h2><IPlus /> Новый проект / Импорт текста</h2>
            <button className="icon-btn" onClick={() => nav('/')} aria-label="Закрыть"><IXmark /></button>
          </div>
          <p className="muted" style={{ marginBottom: 12 }}>Создайте проект и импортируйте текст для озвучки</p>
          <div className="steps">
            {STEPS.map((s, i) => (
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
                <label>Название проекта *</label>
                <input
                  className="field"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  style={{ margin: '6px 0 12px' }}
                  data-testid="import-name"
                />
                <label>Описание проекта</label>
                <textarea className="field" rows={3} value={description} onChange={(e) => setDescription(e.target.value.slice(0, 500))} style={{ margin: '6px 0 4px' }} />
                <div className="muted" style={{ textAlign: 'right', fontSize: 11, marginBottom: 12 }}>{description.length} / 500</div>
              </div>
            </div>
          )}

          {step === 1 && (
            <div className="wizard-grid">
              <div>
                <label>Загрузка текста</label>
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
                  <div>Перетащите файл сюда или нажмите для выбора</div>
                  <div className="dim">Поддерживаемые форматы: TXT, MD, DOCX, JSON, SRT</div>
                  <input
                    ref={fileRef}
                    type="file"
                    accept={ACCEPT}
                    hidden
                    data-testid="import-file"
                    onChange={(e) => onPickFile(e.target.files?.[0] ?? null)}
                  />
                  <button className="btn sm" style={{ marginTop: 8 }} type="button" onClick={() => fileRef.current?.click()}>
                    Выбрать файл…
                  </button>
                  {file && <div className="muted" style={{ marginTop: 8 }}>Файл: {file.name}</div>}
                  <div style={{ marginTop: 8, display: 'flex', gap: 6, justifyContent: 'center' }}>
                    {['TXT', 'MD', 'DOCX', 'JSON', 'SRT'].map((f) => <span key={f} className="tag">{f}</span>)}
                  </div>
                  <textarea
                    className="field"
                    rows={6}
                    placeholder="Или вставьте текст пьесы…"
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
                <b>Способ разбора и подготовки текста</b>
                <label className="check" style={{ marginTop: 10 }}>
                  <input type="radio" name="parse-method" checked={method === 'xai'} onChange={() => setMethod('xai')} />
                  <span>
                    <b>Автоформатирование через xAI</b>
                    <div className="muted">ИИ-разбор структуры, реплик и сцен с помощью модели xAI (глубокий анализ)</div>
                    <div className="muted" data-testid="import-xai-estimate" data-source={serverEstimate ? 'server' : 'local'}><ISpark size={12} /> Оценка: {formatUsd(estimate.est_cost_usd, 3)}{serverEstimate ? '' : ' (предварительно)'}</div>
                  </span>
                </label>
                <label className="check" style={{ marginTop: 10 }}>
                  <input type="radio" name="parse-method" checked={method === 'local'} onChange={() => setMethod('local')} />
                  <span>
                    <b>Локальный разбор</b>
                    <div className="muted">Быстрый локальный анализ текста на устройстве (без затрат кредитов)</div>
                  </span>
                </label>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="panel">
              <b>Голоса персонажей</b>
              <p className="muted">Выберите голос каждому персонажу и сразу послушайте. Готовые голоса уже подсказаны — их можно сменить. Всё это можно поправить и позже.</p>
              {parsedChars.length === 0 && <div className="muted">Персонажи появятся после разбора текста.</div>}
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
              ← Назад
            </button>
            {step < 3 ? (
              <button className="btn primary" type="button" onClick={() => go(step + 1)} data-testid="import-next">Далее →</button>
            ) : (
              <>
                {/* Yuzi #12: one main button on the last step; skipping the voices is a text link, not a twin button */}
                <button className="link-btn" type="button" onClick={() => onCreate(false)} disabled={busy} data-testid="import-create" title="Создать проект без настройки голосов и открыть редактор">
                  Пропустить голоса — сразу в редактор
                </button>
                <button className="btn primary" type="button" onClick={() => onCreate(true)} disabled={busy} data-testid="import-create-voices" title="Создать проект и пройти «Голоса для сцены»: голос → прослушать → озвучить сцену">
                  <ISpark /> {busy ? 'Создаю…' : 'Создать проект →'}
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
        <b>Результат предварительного разбора</b>
        {parsing ? <span className="muted">Разбор…</span> : characters.length || scenes.length
          ? <span className="ok">Найдено в тексте</span>
          : <span className="muted">Нет данных</span>}
      </div>
      {error && <div className="err" style={{ marginTop: 8 }}>{error}</div>}
      <div className="muted" style={{ margin: '10px 0 6px' }}>Действующие лица (автоопределено)</div>
      <div className="tags" data-testid="preview-characters">
        {characters.length
          ? characters.map((c) => <span key={c.id} className="tag">{c.name}</span>)
          : <span className="muted">Загрузите файл или вставьте текст, чтобы увидеть персонажей</span>}
      </div>
      <div className="muted" style={{ margin: '14px 0 6px' }}>
        Сцены / Действия {scenes.length ? <span className="badge" style={{ marginLeft: 8 }}>{scenes.length}</span> : null}
      </div>
      {scenes.map((s, i) => (
        <div key={String(s.id ?? i)} style={{ padding: '4px 0' }}>
          <span className="badge">{i + 1}</span> {String(s.title ?? '')}
        </div>
      ))}
      <div className="muted" style={{ marginTop: 8 }}>Всего сцен: {scenes.length} · реплик: {lines.length}</div>
      {preview?.warnings?.length ? (
        <div className="muted" style={{ marginTop: 8 }}>
          Предупреждения: {preview.warnings.join('; ')}
        </div>
      ) : null}
    </div>
  );
}
