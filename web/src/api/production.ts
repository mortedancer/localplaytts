/**
 * Stream 04 (ui-production) API helpers. New requests live here so http.ts
 * stays untouched except for retryJob / listVoices.
 */
import { API_BASE, ApiError, apiJson } from './base';
import type { Character, GenerationJob, Line, LineParams, Project, QueueLogEntry, Voice } from '@/types/models';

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
): Promise<EnrichedJob> {
  return apiJson<EnrichedJob>(`/api/v1/projects/${projectId}/generate`, {
    method: 'POST',
    body: JSON.stringify({ scope, target_ids: targetIds, force }),
  });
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
}

export async function getReferenceCheck(projectId: string, characterId: string): Promise<ReferenceCheck | null> {
  const res = await fetch(`${API_BASE}/api/v1/projects/${projectId}/characters/${characterId}/reference/check`);
  if (res.status === 404) return null;
  const parsed = await res.json().catch(() => undefined);
  if (!res.ok) throw new ApiError(res.status, (parsed && parsed.detail) || res.statusText, parsed);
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
): Promise<Character & { reference_duration_sec?: number; reference_check?: ReferenceCheck }> {
  const body = new FormData();
  body.append('file', file);
  if (transcript) body.append('transcript', transcript);
  if (normalize) body.append('normalize', 'true');
  const res = await fetch(
    `${API_BASE}/api/v1/projects/${projectId}/characters/${characterId}/reference`,
    { method: 'POST', body },
  );
  const text = await res.text();
  const parsed = text ? JSON.parse(text) : undefined;
  if (!res.ok) throw new ApiError(res.status, (parsed && parsed.detail) || res.statusText, parsed);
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
    name: String(v.name ?? 'Клон'),
    kind: 'cloned' as const,
    gender: (v.gender as Voice['gender']) || 'other',
    style_tags: (v.style_tags as string[]) || ['клон'],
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
  if (status === 'done' || status === 'error' || status === 'cancelled' || status === 'queued' || status === 'generating') {
    return status;
  }
  return 'queued';
}

export { ApiError };
