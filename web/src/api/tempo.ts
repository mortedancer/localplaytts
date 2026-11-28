/** D3: export tempo on three levels (project / scene / line); the most specific wins. */
import { apiJson } from './base';

export interface TempoState {
  project: number;
  project_set: number | null;
  scenes: Record<string, number>;
  lines: Record<string, number>;
  effective: Record<string, number>;
  presets: number[];
  min: number;
  max: number;
  engine: string;
  timing: { duration_1x: number; duration_tempo: number } | null;
  layout?: Record<string, { start: number; duration: number; tempo: number }>;
}

export function getTempo(projectId: string): Promise<TempoState> {
  return apiJson(`/api/v1/projects/${projectId}/tempo`);
}
export function setTempo(projectId: string, level: 'project' | 'scene' | 'line', tempo: number | null, ids?: string | string[]): Promise<TempoState> {
  const body: Record<string, unknown> = { level, tempo };
  if (Array.isArray(ids)) body.ids = ids;
  else if (ids) body.id = ids;
  return apiJson(`/api/v1/projects/${projectId}/tempo`, { method: 'PUT', body: JSON.stringify(body) });
}
export const TEMPO_CHOICES = [1, 1.1, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6, 1.75, 2];
export function tempoLabel(t: number | null | undefined): string {
  if (t == null) return '—';
  return `×${t.toFixed(2).replace(/0$/, '').replace('.', ',')}`;
}
