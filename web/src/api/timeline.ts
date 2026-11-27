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

export function generateLineForce(projectId: string, lineId: string): Promise<{ id: string; status: string }> {
  return apiJson(`/api/v1/projects/${projectId}/generate`, {
    method: 'POST',
    body: JSON.stringify({ scope: 'line', target_ids: [lineId], force: true }),
  });
}

export function getJob(jobId: string): Promise<{ id: string; status: string; error?: string | null }> {
  return apiJson(`/api/v1/jobs/${jobId}`);
}

export async function waitJob(jobId: string, timeoutMs = 60_000): Promise<{ id: string; status: string }> {
  const start = Date.now();
  let last = await getJob(jobId);
  while (!['done', 'error', 'cancelled'].includes(last.status) && Date.now() - start < timeoutMs) {
    await new Promise((r) => setTimeout(r, 250));
    last = await getJob(jobId);
  }
  return last;
}

export type { Mix, Track, TrackClip };
