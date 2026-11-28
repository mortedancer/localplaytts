/**
 * Stream 04 (ui-production) API helpers. New requests live here so http.ts
 * stays untouched except for retryJob / listVoices.
 */
import { API_BASE, ApiError, apiErrorMessage, apiJson } from './base';
import type { Character, GenerationJob, Line, LineParams, Project, QueueLogEntry, Voice } from '@/types/models';
import { t as tu } from '@/i18n';

export interface QueueState {
  paused: boolean;
  active: number;
  queued: number;
  logs?: QueueLogEntry[];
}

export interface EnrichedJob extends GenerationJob {
  target_ids?: string[];
  force?: boolean;
  done_count?: number;
  total_count?: number;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  message?: string;
  progress_raw?: number;
  /** do_utra #6: lines that failed in a finished job (status partial / error) */
  failed_lines?: { line_id: string; kind: 'quality' | 'error' | 'not_sent'; message: string }[];
  /** pc8: per-line state of the job */
  line_states?: Record<string, LineState>;
  /** pc8: the job limit stopped sending */
  limit_info?: LimitInfo;
}

/** pc8: a line inside a running job */
export type LineState = 'queued' | 'runpod_queue' | 'runpod_wait_net' | 'synth' | 'check' | 'ready' | 'bad' | 'error' | 'not_sent' | 'skipped';
export function lineStateLabels(): Record<LineState, string> {
  return {
  queued: tu('s.81e54bd8de'), runpod_queue: tu('s.1062ae907e'), runpod_wait_net: tu('s.f624a9537e'),
  synth: tu('s.1b8a097128'), check: tu('s.7b50e3148b'), ready: tu('s.15465696c6'),
  bad: tu('s.b79469bc1e'), error: tu('s.c394f7f85f'), not_sent: tu('s.091ed269f6'), skipped: tu('s.b602c57d22'),
};
}

/** pc-run-fixes-10: a job is over (an API restart leaves «interrupted»; RunPod answers in flight still land). */
export const JOB_TERMINAL = ['done', 'partial', 'error', 'cancelled', 'interrupted'];
export function jobIsOver(status: string | undefined | null): boolean {
  return JOB_TERMINAL.includes(String(status || ''));
}
/** pc-run-fixes-10 G: paid jobs are never given up on — after 30 min the poll slows to 10 s. */
export function jobPollDelay(elapsedMs: number, baseMs = 700): number {
  return elapsedMs > 30 * 60_000 ? 10_000 : baseMs;
}
/** pc-run-fixes-10 G: jobs still queued/running (the editor / timeline re-attach after a reload). */
export function listActiveJobs(projectId?: string): Promise<EnrichedJob[]> {
  const q = projectId ? `&project_id=${encodeURIComponent(projectId)}` : '';
  return apiJson<EnrichedJob[]>(`/api/v1/jobs?active=1${q}`);
}
export interface LimitInfo {
  stopped?: boolean; done: number; total: number; usd: number; limit_usd?: number | null;
  remaining_ids: string[]; remaining: number; remaining_usd: number; bad?: number; reason?: string;
}
/** pc8: «N of M ready» from line states */
export function readyCount(states: Record<string, LineState> | undefined): { ready: number; total: number } {
  const v = Object.values(states || {});
  return { ready: v.filter((x) => x === 'ready').length, total: v.length };
}

export interface GenPreset {
  id: string;
  name: string;
  instruct?: string;
  temperature?: number;
  top_p?: number;
  speed?: number;
  seed?: number | null;
}

export function characterAvatarUrl(url?: string | null): string | undefined {
  if (!url) return undefined;
  if (/^(https?:|blob:|data:)/i.test(url)) return url;
  return `${API_BASE}${url}`;
}
export async function uploadCharacterAvatar(projectId: string, characterId: string, file: File): Promise<Character> {
  const fd = new FormData();
  fd.append('file', file);
  return apiJson(`/api/v1/projects/${projectId}/characters/${characterId}/avatar`, { method: 'POST', body: fd });
}
export function deleteCharacterAvatar(projectId: string, characterId: string): Promise<Character> {
  return apiJson(`/api/v1/projects/${projectId}/characters/${characterId}/avatar`, { method: 'DELETE' });
}

export function referenceAudioUrl(projectId: string, characterId: string, bust?: string | number): string {
  return `${API_BASE}/api/v1/projects/${projectId}/characters/${characterId}/reference${
    bust != null ? `?v=${encodeURIComponent(String(bust))}` : ''
  }`;
}

export function speakerPreviewUrl(speaker: string): string {
  return `${API_BASE}/api/v1/tts/preview/${encodeURIComponent(speaker)}`;
}

export async function enqueueGenerate(
  projectId: string,
  scope: 'line' | 'scene' | 'character' | 'project',
  targetIds: string[] = [],
  force = false,
  requireVoice = false,
  confirmToken?: string | null,
): Promise<EnrichedJob> {
  const body: Record<string, unknown> = { scope, target_ids: targetIds, force };
  if (requireVoice) body.require_voice = true;
  if (confirmToken) body.confirm_token = confirmToken;
  return apiJson<EnrichedJob>(`/api/v1/projects/${projectId}/generate`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** pc7: price of a generation run before it starts (paid = runpod_fish lines); nothing is sent. */
export interface GenerateEstimate {
  paid: boolean; jobs: number; usd_total: number; usd_each: number; lines: number; paid_lines: number;
  free_lines: number; needs_confirm: boolean; confirm_token?: string; cold_start?: boolean; limit_usd?: number | null;
  /** pc8: selected lines that will not be voiced, and why */
  skipped?: { line_id: string; reason: string; text?: string }[];
  /** pc-run-fixes-10 B4: RunPod requests (pieces), the maximum with auto-retries, pieces from the cache */
  requests?: number; usd_max?: number; auto_retry?: number; cached_pieces?: number; text?: string;
}
export function estimateGenerate(
  projectId: string, scope: 'line' | 'scene' | 'character' | 'project', targetIds: string[] = [], force = false,
): Promise<GenerateEstimate> {
  return apiJson<GenerateEstimate>(`/api/v1/projects/${projectId}/generate/estimate`, {
    method: 'POST',
    body: JSON.stringify({ scope, target_ids: targetIds, force }),
  });
}

/** pc-run-fixes-6: 409 from generate(require_voice) — who has no voice and why. */
export interface MissingVoice {
  character_id: string;
  name: string;
  problem: string;
  lines?: number;
}

export function missingVoicesOf(e: unknown): { message: string; characters: MissingVoice[] } | null {
  if (!(e instanceof ApiError) || e.status !== 409) return null;
  const detail = (e.body as { detail?: { message?: string; characters?: MissingVoice[] } } | undefined)?.detail;
  if (!detail || !Array.isArray(detail.characters)) return null;
  return { message: String(detail.message || ''), characters: detail.characters };
}

export interface VoiceCheckRow extends MissingVoice {
  ok: boolean;
  mode: string;
}

export function getVoiceCheck(projectId: string): Promise<VoiceCheckRow[]> {
  return apiJson<VoiceCheckRow[]>(`/api/v1/projects/${projectId}/voice-check`);
}

/** pc-run-fixes-6 (blocker 1): a sample phrase in any of the 3 modes; returns a playable URL. */
export interface PreviewResult {
  url: string;
  /** cache name in data/previews — «Pin take as a voice» pins it */
  name?: string;
  anchored?: boolean;
  duration_ms?: number;
  text?: string;
  backend?: string;
  seed?: number;
  cached?: boolean;
  usd?: number;
  spent_today_usd?: number;
  limit_usd?: number;
}

export async function previewVoice(body: {
  mode?: string;
  speaker?: string | null;
  voice_description?: string | null;
  project_id?: string;
  character_id?: string;
  /** the character's line or the user's own text (default: the comparison phrase) */
  text?: string;
  backend?: 'runpod_fish';
  fish_voice_id?: string;
  seed?: number;
}): Promise<PreviewResult> {
  const res = await apiJson<PreviewResult>('/api/v1/tts/preview', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  return { ...res, url: `${API_BASE}${res.url}?v=${Date.now()}` };
}

export function selectTake(projectId: string, lineId: string, audioPath: string): Promise<Line> {
  return apiJson<Line>(`/api/v1/projects/${projectId}/lines/${lineId}/takes/select`, {
    method: 'POST',
    body: JSON.stringify({ audio_path: audioPath }),
  });
}

/** pc7 D6: a label for a kept take (empty removes it) */
export function labelTake(projectId: string, lineId: string, audioPath: string, label: string): Promise<Line> {
  return apiJson<Line>(`/api/v1/projects/${projectId}/lines/${lineId}/takes`, {
    method: 'PATCH',
    body: JSON.stringify({ audio_path: audioPath, label }),
  });
}

export function takeAudioUrl(projectId: string, lineId: string, audioPath: string): string {
  return `${API_BASE}/api/v1/projects/${projectId}/lines/${lineId}/takes/audio?path=${encodeURIComponent(audioPath)}`;
}

export function restoreReferenceOriginal(projectId: string, characterId: string): Promise<ReferenceCheck & { restored_from?: string }> {
  return apiJson(`/api/v1/projects/${projectId}/characters/${characterId}/reference/restore-original`, { method: 'POST' });
}

export function pauseQueue(): Promise<QueueState> {
  return apiJson<QueueState>('/api/v1/queue/pause', { method: 'POST' });
}

export function resumeQueue(): Promise<QueueState> {
  return apiJson<QueueState>('/api/v1/queue/resume', { method: 'POST' });
}

export function getQueueState(): Promise<QueueState> {
  return apiJson<QueueState>('/api/v1/queue/state');
}

export function listAllJobs(): Promise<EnrichedJob[]> {
  return apiJson<EnrichedJob[]>('/api/v1/jobs');
}

export function retryJob(id: string): Promise<EnrichedJob> {
  return apiJson<EnrichedJob>(`/api/v1/jobs/${id}/retry`, { method: 'POST' });
}

export function cancelJob(id: string): Promise<unknown> {
  return apiJson(`/api/v1/jobs/${id}/cancel`, { method: 'POST' });
}

export async function patchLine(
  projectId: string,
  lineId: string,
  patch: Record<string, unknown>,
): Promise<Line> {
  return apiJson<Line>(`/api/v1/projects/${projectId}/lines/${lineId}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

export async function deleteLine(projectId: string, lineId: string): Promise<void> {
  await apiJson(`/api/v1/projects/${projectId}/lines/${lineId}`, { method: 'DELETE' });
}

export async function patchCharacter(
  projectId: string,
  characterId: string,
  patch: Record<string, unknown>,
): Promise<Character> {
  return apiJson<Character>(`/api/v1/projects/${projectId}/characters/${characterId}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}


export async function createCharacter(projectId: string, body: Record<string, unknown>): Promise<Character> {
  return apiJson<Character>(`/api/v1/projects/${projectId}/characters`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** pc-run-fixes-5 #4: loudness/length check of a voice reference. */
export interface ReferenceCheck {
  duration_sec: number;
  rms_dbfs: number;
  peak_dbfs: number;
  voiced_ratio: number;
  ok: boolean;
  quiet: boolean;
  warnings: string[];
  min_rms_dbfs?: number;
  normalized?: boolean;
  gain_db?: number;
  rms_dbfs_before?: number;
  /** do_utra #2: noise in the pauses vs speech */
  noisy?: boolean;
  snr_db?: number;
  noise_dbfs?: number;
  speech_dbfs?: number;
  min_snr_db?: number;
  denoised?: boolean;
}

/** do_utra #4: the upload is longer than 15 s — the server proposes the best 3–15 s window. */
export interface TooLongInfo {
  message: string;
  too_long: true;
  duration_sec: number;
  suggested: { start: number; end: number };
  peaks: number[];
}

export class ReferenceTooLongError extends Error {
  constructor(public info: TooLongInfo) {
    super(info.message);
  }
}

export interface TrimOptions { trim_start?: number; trim_end?: number; trim_auto?: boolean }

export function denoiseReference(projectId: string, characterId: string): Promise<ReferenceCheck> {
  return apiJson<ReferenceCheck>(`/api/v1/projects/${projectId}/characters/${characterId}/reference/denoise`, { method: 'POST' });
}

export async function getReferenceCheck(projectId: string, characterId: string): Promise<ReferenceCheck | null> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/characters/${characterId}/reference/check`);
  if (res.status === 404) return null;
  const parsed = await res.json().catch(() => undefined);
  if (!res.ok) throw new ApiError(res.status, apiErrorMessage(parsed, res.statusText), parsed);
  return parsed as ReferenceCheck;
}

export function normalizeReference(projectId: string, characterId: string): Promise<ReferenceCheck> {
  return apiJson<ReferenceCheck>(`/api/v1/projects/${projectId}/characters/${characterId}/reference/normalize`, {
    method: 'POST',
  });
}

export async function uploadReference(
  projectId: string,
  characterId: string,
  file: File,
  transcript?: string,
  normalize = false,
  trim?: TrimOptions,
): Promise<Character & { reference_duration_sec?: number; reference_check?: ReferenceCheck }> {
  const body = new FormData();
  body.append('file', file);
  if (transcript) body.append('transcript', transcript);
  if (normalize) body.append('normalize', 'true');
  if (trim?.trim_auto) body.append('trim_auto', 'true');
  if (trim?.trim_start != null) body.append('trim_start', String(trim.trim_start));
  if (trim?.trim_end != null) body.append('trim_end', String(trim.trim_end));
  const res = await fetch(
    `${API_BASE}/api/v1/projects/${projectId}/characters/${characterId}/reference`,
    { method: 'POST', body },
  );
  const text = await res.text();
  const parsed = text ? JSON.parse(text) : undefined;
  if (res.status === 422 && parsed?.detail && typeof parsed.detail === 'object' && parsed.detail.too_long) {
    throw new ReferenceTooLongError(parsed.detail as TooLongInfo);
  }
  if (!res.ok) throw new ApiError(res.status, apiErrorMessage(parsed, res.statusText), parsed);
  return parsed;
}

export function createDemoProject(): Promise<Project> {
  return apiJson<Project>('/api/v1/demo/cherry-orchard', { method: 'POST' });
}

export function renameProject(projectId: string, name: string): Promise<Project> {
  return apiJson<Project>(`/api/v1/projects/${projectId}`, {
    method: 'PATCH',
    body: JSON.stringify({ name }),
  });
}

export function patchProjectSettings(
  projectId: string,
  settings: Record<string, unknown>,
): Promise<Project> {
  return apiJson<Project>(`/api/v1/projects/${projectId}`, {
    method: 'PATCH',
    body: JSON.stringify({ settings }),
  });
}

export async function softDeleteProject(projectId: string): Promise<void> {
  await apiJson(`/api/v1/projects/${projectId}`, { method: 'DELETE' });
}

export async function downloadProjectZip(projectId: string): Promise<void> {
  const res = await fetch(
    `${API_BASE}/api/v1/projects/${projectId}/export?include_audio=true&include_xai_log=true`,
  );
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `project-${projectId}.zip`;
  a.click();
  URL.revokeObjectURL(url);
}

export interface VoiceLibrary {
  presets: Voice[];
  cloned: Array<Voice & { project_id?: string; character_id?: string; reference_audio_path?: string | null }>;
}

export async function listVoiceLibrary(): Promise<VoiceLibrary> {
  const body = await apiJson<{
    presets?: Array<Record<string, unknown>>;
    cloned?: Array<Record<string, unknown>>;
  }>('/api/v1/tts/voices');
  const presets: Voice[] = (body.presets ?? []).map((v, i) => ({
    id: String(v.id),
    name: String(v.name ?? v.id),
    kind: 'preset',
    gender: (v.gender as Voice['gender']) || 'other',
    style_tags: (v.style_tags as string[]) || [],
    wave_seed: i + 1,
  }));
  const cloned = (body.cloned ?? []).map((v, i) => ({
    id: String(v.id),
    name: String(v.name ?? tu('s.94ac62d60a')),
    kind: 'cloned' as const,
    gender: (v.gender as Voice['gender']) || 'other',
    style_tags: (v.style_tags as string[]) || [tu('s.dabb6636fb')],
    wave_seed: 100 + i,
    project_id: v.project_id ? String(v.project_id) : undefined,
    character_id: v.character_id ? String(v.character_id) : undefined,
    reference_audio_path: (v.reference_audio_path as string | null) ?? null,
  }));
  return { presets, cloned };
}

export async function previewSpeaker(speaker: string, text?: string): Promise<{ url: string }> {
  await apiJson('/api/v1/tts/preview', {
    method: 'POST',
    body: JSON.stringify({ speaker, text }),
  });
  return { url: speakerPreviewUrl(speaker) };
}

export async function listProjectsRaw(): Promise<Array<Record<string, unknown>>> {
  return apiJson('/api/v1/projects');
}

export function lineDurationSec(line: Line): number | null {
  if (line.duration_sec != null && Number.isFinite(line.duration_sec)) return line.duration_sec;
  const fromParams = (line.params as LineParams & { duration_sec?: number })?.duration_sec;
  if (fromParams != null && Number.isFinite(fromParams)) return fromParams;
  return null;
}

export function formatEta(seconds: number | null): string | null {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return null;
  const s = Math.round(seconds);
  const m = Math.floor(s / 60);
  const r = s % 60;
  const h = Math.floor(m / 60);
  if (h > 0) return `${h}:${String(m % 60).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

export function jobIsActive(status: string | undefined): boolean {
  return status === 'queued' || status === 'running' || status === 'generating' || status === 'cancelling';
}

export function mapJobStatus(status: string | undefined): GenerationJob['status'] {
  if (status === 'running') return 'generating';
  if (status === 'cancelling') return 'queued';
  if (status === 'interrupted') return 'error';
  if (status === 'done' || status === 'partial' || status === 'error' || status === 'cancelled' || status === 'queued' || status === 'generating') {
    return status;
  }
  return 'queued';
}

export { ApiError };

/** pc-run-fixes-6: remove a character without lines (409 when it has lines). */
export async function deleteCharacter(projectId: string, characterId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/characters/${characterId}`, { method: 'DELETE' });
  if (!res.ok) {
    const body = await res.json().catch(() => undefined);
    throw new ApiError(res.status, apiErrorMessage(body, res.statusText), body);
  }
}

/** pc-run-fixes-6 (manual §11 #8): copy a cloned voice's reference + transcript to another character. */
export function copyReferenceFrom(projectId: string, characterId: string, from: { project_id: string; character_id: string }): Promise<Character> {
  return apiJson<Character>(`/api/v1/projects/${projectId}/characters/${characterId}/reference/copy-from`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(from),
  });
}

/** voices library B: ready-made Fish Drama 3 voices (description + seed). docs/voices_fish.md */
export interface FishVoice {
  id: string;
  name: string;
  description: string;
  voice_tag?: string;
  seed: number;
  /** pc7 D5: design seed of take A when the confirmed (reference) seed differs */
  design_seed?: number;
  seed_source?: 'second_line' | 'line_request';
  /** anchored: tag + seed + a pinned take (clone on Runpod); design: tag + seed only */
  kind?: 'anchored' | 'design';
  has_sample?: boolean;
  set?: string;
  reference_transcript?: string;
  sampling?: { temperature?: number; top_p?: number };
  gender?: string;
  tags?: string[];
  sample_text?: string;
}

export function listFishVoices(): Promise<{ voices: FishVoice[]; folder: string; folder_exists: boolean }> {
  return apiJson('/api/v1/voices/fish');
}

export function importFishVoices(folder?: string): Promise<{
  added: string[]; updated: string[]; unchanged: string[]; errors: string[]; total: number;
}> {
  return apiJson('/api/v1/voices/fish/import', { method: 'POST', body: JSON.stringify(folder ? { folder } : {}) });
}

/** One click: the character speaks with this Fish voice (generated via runpod_fish). */
export function assignFishVoice(projectId: string, characterId: string, voiceId: string): Promise<Character> {
  return apiJson<Character>(`/api/v1/projects/${projectId}/characters/${characterId}/fish-voice`, {
    method: 'POST',
    body: JSON.stringify({ voice_id: voiceId }),
  });
}

export interface RecheckState { state: 'idle' | 'running' | 'done'; total: number; done: number; suspects: { line_id: string; reason: string }[]; errors: unknown[]; asr?: boolean }

/** Yuzi #2: «Recheck» a voiced scene (the generation's quality check on the audio as it is). */
export function startRecheck(projectId: string, body: { scene_id?: string; line_ids?: string[] }): Promise<RecheckState> {
  return apiJson<RecheckState>(`/api/v1/projects/${projectId}/recheck`, { method: 'POST', body: JSON.stringify(body) });
}

export function getRecheck(projectId: string): Promise<RecheckState> {
  return apiJson<RecheckState>(`/api/v1/projects/${projectId}/recheck`);
}

/** The free listening sample shipped with a library voice (no synthesis). */
export function fishSampleUrl(voiceId: string): string {
  return `${API_BASE}/api/v1/voices/fish/${encodeURIComponent(voiceId)}/sample`;
}

/** «Pin take as a voice»: a preview (by name) or a line's take becomes the reference. */
export function pinTake(projectId: string, characterId: string, body: { preview?: string; line_id?: string; audio_path?: string; text?: string }): Promise<Character> {
  return apiJson<Character>(`/api/v1/projects/${projectId}/characters/${characterId}/pin-take`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function previewCacheStats(): Promise<{ files: number; bytes: number; max_bytes: number; max_files: number; paid_files?: number; paid_usd?: number }> {
  return apiJson('/api/v1/tts/previews/stats');
}

/** pc-run-fixes-10 F: paid (Fish) previews are kept unless ``includePaid``. */
export async function clearPreviewCache(includePaid = false): Promise<{ removed: number; freed_bytes: number; paid_removed?: number; paid_kept?: number }> {
  return apiJson(`/api/v1/tts/previews${includePaid ? '?include_paid=1' : ''}`, { method: 'DELETE' });
}

export interface EngineState { state: 'idle' | 'loading' | 'ready' | 'error'; mode?: string | null; elapsed_s?: number; backend?: string; warmup_supported?: boolean }

export function getEngineState(): Promise<EngineState> {
  return apiJson<EngineState>('/api/v1/tts/engine');
}

/** Load the model for a mode in the background (fire and forget). */
export function warmupEngine(mode = 'custom_voice'): Promise<unknown> {
  return apiJson('/api/v1/tts/warmup', { method: 'POST', body: JSON.stringify({ mode }) }).catch(() => undefined);
}
