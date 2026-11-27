/**
 * [ui-base contract] Owned by stream 01 (ui-audio).
 * URLs the audio engine fetches. Backend endpoint
 * GET /api/v1/projects/{pid}/clips/{clip_id}/audio is added by stream 01
 * (serves clip.audio_path, else the line audio, else track.audio_path).
 */
import { API_BASE } from './base';

export function lineAudioUrl(projectId: string, lineId: string, bust?: string | number): string {
  return `${API_BASE}/api/v1/projects/${projectId}/lines/${lineId}/audio${bust != null ? `?v=${encodeURIComponent(String(bust))}` : ''}`;
}

export function clipAudioUrl(projectId: string, clipId: string, bust?: string | number): string {
  return `${API_BASE}/api/v1/projects/${projectId}/clips/${clipId}/audio${bust != null ? `?v=${encodeURIComponent(String(bust))}` : ''}`;
}
