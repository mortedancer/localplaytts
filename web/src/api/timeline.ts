/**
 * Timeline-owned API calls. Shared http.ts / client.ts stay untouched.
 */
import { apiJson } from './base';
import type { Mix, Track, TrackClip } from '@/types/models';

export function relayoutTracks(projectId: string, gapSec = 0.3): Promise<Track[]> {
  return apiJson(`/api/v1/projects/${projectId}/tracks/relayout`, {
    method: 'POST',
    body: JSON.stringify({ gap_sec: gapSec }),
  });
}

export function addTrack(
  projectId: string,
  body: { type: 'music' | 'sfx' | 'atmosphere' | 'voice'; name: string; color?: string },
): Promise<Track> {
  return apiJson(`/api/v1/projects/${projectId}/tracks`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function deleteTrack(projectId: string, trackId: string): Promise<{ deleted: boolean }> {
  return apiJson(`/api/v1/projects/${projectId}/tracks/${trackId}`, { method: 'DELETE' });
}

export function deleteClip(projectId: string, clipId: string): Promise<{ deleted: boolean }> {
  return apiJson(`/api/v1/projects/${projectId}/clips/${clipId}`, { method: 'DELETE' });
}

export function addClip(
  projectId: string,
  trackId: string,
  body: Partial<TrackClip> & { id?: string },
): Promise<TrackClip> {
  return apiJson(`/api/v1/projects/${projectId}/tracks/${trackId}/clips`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function uploadTrackClip(
  projectId: string,
  trackId: string,
  file: File,
  startTime?: number,
): Promise<TrackClip> {
  const form = new FormData();
  form.append('file', file, file.name);
  if (startTime != null) form.append('start_time', String(startTime));
  return apiJson(`/api/v1/projects/${projectId}/tracks/${trackId}/clips/upload`, {
    method: 'POST',
    body: form,
  });
}

// pc-run-fixes-7: SFX cue sheet import («Импорт SFX-разметки»)
export interface SfxImportReport {
  scene_id: string;
  scene_title?: string;
  cues: number;
  files: number;
  placeholders: number;
  replaced: number;
  missing_files: { cue_id: string; file: string }[];
  unresolved: { cue_id: string; which: string; text: string | null }[];
}

export function importSfxCues(projectId: string, file: File, sceneId?: string, filesDir?: string): Promise<SfxImportReport> {
  const form = new FormData();
  form.append('file', file, file.name);
  if (sceneId) form.append('scene_id', sceneId);
  if (filesDir) form.append('files_dir', filesDir);
  return apiJson(`/api/v1/projects/${projectId}/sfx/import`, { method: 'POST', body: form });
}

export function replaceCueFile(projectId: string, clipId: string, file: File): Promise<TrackClip> {
  const form = new FormData();
  form.append('file', file, file.name);
  return apiJson(`/api/v1/projects/${projectId}/clips/${clipId}/cue-file`, { method: 'POST', body: form });
}

export interface SfxCredit { cue_id: string; label?: string; license?: string | null; author?: string | null; source_url?: string | null; credits?: string | null; attribution_required: boolean }
export function sfxCredits(projectId: string): Promise<SfxCredit[]> {
  return apiJson(`/api/v1/projects/${projectId}/sfx/credits`);
}

export function generateLineForce(projectId: string, lineId: string): Promise<{ id: string; status: string }> {
  return apiJson(`/api/v1/projects/${projectId}/generate`, {
    method: 'POST',
    body: JSON.stringify({ scope: 'line', target_ids: [lineId], force: true }),
  });
}

export function getJob(jobId: string): Promise<{ id: string; status: string; error?: string | null }> {
  return apiJson(`/api/v1/jobs/${jobId}`);
}

/** pc-run-fixes-10 G: no time limit by default — a paid RunPod line may wait in RunPod's queue for
 * minutes; after 30 min the poll slows to 10 s. A network blip is retried, not given up on. */
export async function waitJob(
  jobId: string, timeoutMs = Infinity, onPoll?: (job: { id: string; status: string }) => void,
): Promise<{ id: string; status: string }> {
  const start = Date.now();
  let last = await getJob(jobId);
  const over = (s: string) => ['done', 'partial', 'error', 'cancelled', 'interrupted'].includes(s);
  while (!over(last.status) && Date.now() - start < timeoutMs) {
    const el = Date.now() - start;
    await new Promise((r) => setTimeout(r, el > 30 * 60_000 ? 10_000 : el > 60_000 ? 1000 : 250));
    try { last = await getJob(jobId); } catch { continue; }
    onPoll?.(last);
  }
  return last;
}

export type { Mix, Track, TrackClip };
