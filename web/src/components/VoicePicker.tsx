/**
 * pc-run-fixes-6: choose a character's voice in plain words and LISTEN to it before any line is
 * generated (blocker 1). Used by the import wizard, the voice setup («Голоса для сцены») and the
 * character profile. Same three modes, same names and the same sample phrase everywhere.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '@/api/base';
import { previewVoice } from '@/api/production';
import type { ReferenceCheck } from '@/api/production';
import type { VoiceMode } from '@/types/models';
import {
  DESIGN_EXAMPLE,
  PRESET_SPEAKERS,
  REF_TEXT_HINT,
  VOICE_MODE_LIST,
  modeInfo,
} from '@/lib/voice-modes';
import { IPlay, IUpload } from '@/components/Icons';
import { useListenStatus } from '@/lib/useListenStatus';

export interface VoiceDraft {
  mode: VoiceMode;
  qwen_speaker: string;
  voice_description: string;
  reference_transcript: string;
  /** fish_design: name of the library voice (read-only here) */
  fish_name?: string;
}

export const EMPTY_DRAFT: VoiceDraft = { mode: 'custom_voice', qwen_speaker: '', voice_description: '', reference_transcript: '' };

export function draftFromProfile(vp: Record<string, unknown> | null | undefined): VoiceDraft {
  const v = vp || {};
  return {
    mode: modeInfo(v.mode as string).id,
    qwen_speaker: String(v.qwen_speaker || ''),
    voice_description: String(v.voice_description || ''),
    reference_transcript: String(v.reference_transcript || ''),
    ...(v.voice_name ? { fish_name: String(v.voice_name) } : {}),
  };
}

/** «Прослушать пробную фразу» for one draft; plays the result in place. */
export function VoicePreviewButton({
  draft, projectId, characterId, hasReference, testId, label = 'Прослушать пробную фразу', onListened, compact,
}: {
  draft: VoiceDraft;
  projectId?: string;
  characterId?: string;
  hasReference?: boolean;
  testId: string;
  label?: string;
  onListened?: () => void;
  compact?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const busyLabel = useListenStatus(busy);
  const why = draft.mode === 'custom_voice' && !draft.qwen_speaker
    ? 'сначала выберите голос из списка'
    : draft.mode === 'voice_design' && !draft.voice_description.trim()
      ? 'сначала опишите голос'
      : draft.mode === 'clone' && (!projectId || !characterId)
        ? 'образец можно прослушать после создания проекта'
        : draft.mode === 'clone' && !hasReference
          ? 'сначала загрузите образец'
          : '';

  useEffect(() => { setUrl(null); setErr(null); }, [draft.mode, draft.qwen_speaker, draft.voice_description]);

  async function run() {
    setBusy(true);
    setErr(null);
    try {
      const res = await previewVoice({
        mode: draft.mode,
        speaker: draft.mode === 'custom_voice' ? draft.qwen_speaker : undefined,
        voice_description: draft.mode === 'voice_design' ? draft.voice_description : undefined,
        project_id: projectId,
        character_id: characterId,
      });
      setUrl(res.url);
      onListened?.();
      window.setTimeout(() => { void audio.current?.play().catch(() => undefined); }, 0);
    } catch (e) {
      setErr(e instanceof ApiError || e instanceof Error ? e.message : 'не удалось');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={'voice-preview' + (compact ? ' compact' : '')} data-testid={`${testId}-box`}>
      <button
        type="button"
        className="btn sm"
        data-testid={testId}
        disabled={busy || Boolean(why)}
        title={why || 'Одна и та же фраза для всех голосов — так их легко сравнить'}
        onClick={() => void run()}
      >
        <IPlay size={12} /> {busy ? busyLabel : label}
      </button>
      {why && !compact && <span className="muted voice-preview-why">{why}</span>}
      {url && <audio ref={audio} controls src={url} data-testid={`${testId}-audio`} />}
      {err && <span className="err" data-testid={`${testId}-error`}>{err}</span>}
    </div>
  );
}

export function ReferenceChecks({ check }: { check: ReferenceCheck | null }) {
  if (!check) return null;
  const plain = check.quiet ? 'слишком тихо' : check.voiced_ratio < 0.2 ? 'речи почти не слышно' : 'громкость в норме';
  return (
    <div className="muted" data-testid="ref-plain" style={{ fontSize: 12, marginTop: 4 }}>
      {check.duration_sec.toFixed(1)} с · {plain}
      <span className="dim"> (RMS {check.rms_dbfs.toFixed(1)} dBFS)</span>
    </div>
  );
}

export default function VoicePicker({
  draft, onChange, testPrefix, projectId, characterId, hasReference, referenceName, onUpload, referenceSlot,
  uploadBusy, pendingFileName, modeTestId, children,
}: {
  draft: VoiceDraft;
  onChange: (next: VoiceDraft) => void;
  testPrefix: string;
  projectId?: string;
  characterId?: string;
  hasReference?: boolean;
  referenceName?: string | null;
  /** Upload a reference file (clone). In the wizard (no project yet) the file is kept until «Создать». */
  onUpload?: (file: File) => void;
  /** Extra reference UI under the upload (checks, normalize, player). */
  referenceSlot?: ReactNode;
  uploadBusy?: boolean;
  pendingFileName?: string | null;
  /** test id of a mode button (the profile keeps its old «mode-<id>»). */
  modeTestId?: (mode: VoiceMode) => string;
  /** rendered between the mode fields and the preview button */
  children?: ReactNode;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const set = (patch: Partial<VoiceDraft>) => onChange({ ...draft, ...patch });
  return (
    <div className="voice-picker" data-testid={`${testPrefix}-picker`}>
      <div className="voice-modes" role="radiogroup" aria-label="Каким голосом говорит">
        {VOICE_MODE_LIST.map((m) => (
          <button
            key={m.id}
            type="button"
            role="radio"
            aria-checked={draft.mode === m.id}
            className={'voice-mode' + (draft.mode === m.id ? ' active' : '')}
            data-testid={modeTestId ? modeTestId(m.id) : `${testPrefix}-mode-${m.id}`}
            onClick={() => set({ mode: m.id })}
            title={m.hint}
          >
            <b>{m.title}</b>
            <span className="dim">{m.tech}</span>
          </button>
        ))}
      </div>
      <div className="muted voice-mode-hint">{modeInfo(draft.mode).hint}</div>
      {draft.mode === 'fish_design' && (
        <div className="voice-field" data-testid={`${testPrefix}-fish-current`}>
          <b>Голос Fish (Drama 3 · Runpod)</b>{draft.fish_name ? <> — «{draft.fish_name}»</> : null}
          <div className="dim" style={{ fontSize: 12 }}>{draft.voice_description}</div>
        </div>
      )}

      {draft.mode === 'custom_voice' && (
        <label className="voice-field">Голос
          <select
            className="field"
            value={draft.qwen_speaker}
            onChange={(e) => set({ qwen_speaker: e.target.value })}
            data-testid={`${testPrefix}-speaker`}
          >
            <option value="">— выберите голос —</option>
            {PRESET_SPEAKERS.map((s) => <option key={s.id} value={s.id}>{s.name} — {s.tags}</option>)}
          </select>
        </label>
      )}

      {draft.mode === 'voice_design' && (
        <label className="voice-field">Опишите голос
          <textarea
            className="field"
            rows={2}
            value={draft.voice_description}
            placeholder={`например: ${DESIGN_EXAMPLE}`}
            onChange={(e) => set({ voice_description: e.target.value })}
            data-testid={`${testPrefix}-desc`}
          />
        </label>
      )}

      {draft.mode === 'clone' && (
        <div className="voice-field">
          <input
            ref={fileRef}
            type="file"
            accept=".wav,.mp3,.m4a,audio/*"
            hidden
            data-testid={`${testPrefix}-ref-file`}
            onChange={(e) => { const f = e.target.files?.[0]; if (f && onUpload) onUpload(f); e.target.value = ''; }}
          />
          <button className="btn sm" type="button" disabled={!onUpload || uploadBusy} onClick={() => fileRef.current?.click()} data-testid={`${testPrefix}-ref-pick`}>
            <IUpload size={13} /> {uploadBusy ? 'Загружаю…' : hasReference || pendingFileName ? 'Заменить запись' : 'Загрузить запись (3–15 с)'}
          </button>
          {(referenceName || pendingFileName) && (
            <span className="muted" data-testid={`${testPrefix}-ref-name`} style={{ marginLeft: 8 }}>
              {pendingFileName ? `${pendingFileName} — загрузится при создании проекта` : referenceName}
            </span>
          )}
          {referenceSlot}
          <label className="voice-field">Текст записи
            <textarea
              className="field"
              rows={2}
              value={draft.reference_transcript}
              onChange={(e) => set({ reference_transcript: e.target.value })}
              data-testid={`${testPrefix}-ref-text`}
            />
            <span className="dim" style={{ fontSize: 11 }}>{REF_TEXT_HINT}</span>
          </label>
        </div>
      )}

      {children}
      <VoicePreviewButton
        draft={draft}
        projectId={projectId}
        characterId={characterId}
        hasReference={hasReference}
        testId={`${testPrefix}-preview`}
      />
    </div>
  );
}
