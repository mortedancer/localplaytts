/** pc-run-fixes-7: voice editor API (cards, versions, anchor, one-file export/import). */
import { API_BASE, apiJson } from './base';
import { t as tu } from '@/i18n';

export interface VoiceParams {
  name: string;
  gender?: 'female' | 'male' | 'other' | '';
  notes?: string;
  engine: 'fish' | 'qwen';
  description?: string;
  qwen_speaker?: string;
  seed?: number;
  temperature?: number;
  top_p?: number;
  max_new_tokens?: number;
  tempo?: number;
  test_phrase?: string;
}

export interface VoiceAnchor { design_seed?: number | null; text: string; seed?: number | null; from?: string; file?: string; duration_s?: number | null }
export interface VoiceAssignment { project_id: string; project_name?: string; character_id: string; character_name: string; voice_version?: number | null }

export interface VoiceCard {
  id: string;
  name: string;
  origin: 'builtin' | 'imported' | 'user' | 'duplicate';
  readonly: boolean;
  engine: 'fish' | 'qwen';
  gender: string;
  tags: string[];
  version: number;
  versions: number;
  has_anchor: boolean;
  has_avatar?: boolean;
  avatar_url?: string | null;
  scope: 'shared' | 'project';
  project_id?: string | null;
  based_on?: string | null;
  set?: string | null;
  params: VoiceParams;
  anchor?: VoiceAnchor | null;
  assigned?: VoiceAssignment[];
}

export interface VoiceHistoryItem { v: number; note?: string; created_at?: string | null; current: boolean; params?: VoiceParams; has_anchor?: boolean }
export interface VoiceFull extends VoiceCard { history: VoiceHistoryItem[] }

export interface ParamRange { min: number; max: number; step: number; default: number }
export interface VoiceLibraries {
  shared: VoiceCard[];
  project: VoiceCard[];
  hints: Record<'age' | 'timbre' | 'manner', string[]>;
  ranges: Record<'temperature' | 'top_p' | 'max_new_tokens' | 'tempo', ParamRange>;
}

const B = '/api/v1/voice-editor';
const J = { 'Content-Type': 'application/json' };

export function listEditorVoices(projectId?: string | null): Promise<VoiceLibraries> {
  return apiJson(`${B}/voices${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`);
}
export function getEditorVoice(id: string): Promise<VoiceFull> {
  return apiJson(`${B}/voices/${encodeURIComponent(id)}`);
}
export function createEditorVoice(params: VoiceParams, scope: 'shared' | 'project' = 'shared', projectId?: string | null): Promise<VoiceFull> {
  return apiJson(`${B}/voices`, { method: 'POST', headers: J, body: JSON.stringify({ params, scope, project_id: projectId ?? null }) });
}
/** anchor: undefined → keep; null → «clear the anchor»; {preview, text} → a compare-strip take becomes the anchor */
export function saveEditorVoice(id: string, params: Partial<VoiceParams>, opts: { anchor?: null | { preview: string; text?: string } | { draft: string; text?: string }; note?: string } = {}): Promise<VoiceFull> {
  const body: Record<string, unknown> = { params, note: opts.note ?? '' };
  if (opts.anchor !== undefined) body.anchor = opts.anchor;
  return apiJson(`${B}/voices/${encodeURIComponent(id)}`, { method: 'PUT', headers: J, body: JSON.stringify(body) });
}
export function rollbackEditorVoice(id: string, version: number): Promise<VoiceFull> {
  return apiJson(`${B}/voices/${encodeURIComponent(id)}/rollback`, { method: 'POST', headers: J, body: JSON.stringify({ version }) });
}
export function duplicateEditorVoice(id: string, opts: { name?: string; scope?: 'shared' | 'project'; project_id?: string | null } = {}): Promise<VoiceFull> {
  return apiJson(`${B}/voices/${encodeURIComponent(id)}/duplicate`, { method: 'POST', headers: J, body: JSON.stringify(opts) });
}
export function deleteEditorVoice(id: string): Promise<{ deleted: string }> {
  return apiJson(`${B}/voices/${encodeURIComponent(id)}`, { method: 'DELETE' });
}
export function editorAnchorUrl(id: string, version?: number, bust?: string | number): string {
  const q = [version != null ? `version=${version}` : '', bust != null ? `v=${encodeURIComponent(String(bust))}` : ''].filter(Boolean).join('&');
  return `${API_BASE}${B}/voices/${encodeURIComponent(id)}/anchor${q ? `?${q}` : ''}`;
}
export function editorExportUrl(id: string): string {
  return `${API_BASE}${B}/voices/${encodeURIComponent(id)}/export`;
}
export async function importEditorVoice(file: File): Promise<VoiceFull> {
  const fd = new FormData();
  fd.append('file', file);
  return apiJson(`${B}/import`, { method: 'POST', body: fd });
}
export function voiceAvatarUrl(url?: string | null): string | undefined {
  if (!url) return undefined;
  if (/^(https?:|blob:|data:)/i.test(url)) return url;
  return `${API_BASE}${url}`;
}
export async function uploadVoiceAvatar(id: string, file: File): Promise<VoiceFull> {
  const fd = new FormData();
  fd.append('file', file);
  return apiJson(`${B}/voices/${encodeURIComponent(id)}/avatar`, { method: 'POST', body: fd });
}
export function deleteVoiceAvatar(id: string): Promise<VoiceFull> {
  return apiJson(`${B}/voices/${encodeURIComponent(id)}/avatar`, { method: 'DELETE' });
}

export const ORIGIN_LABEL: Record<VoiceCard['origin'], string> = {
  builtin: tu('s.971b6da68f'),
  imported: tu('s.636adfe0b6'),
  user: tu('s.5ff3982c7f'),
  duplicate: tu('s.de96715010'),
};

// ---------------------------------------------------------------- batches, drafts, assign (pc7)
export interface Estimate {
  engine: string; jobs: number; usd_each: number; usd_total: number; paid: boolean; cold_start?: boolean;
  limit_usd?: number | null; jobs_total?: number;
}
export interface BatchVoiceItem { voice_id?: string | null; params?: Partial<VoiceParams>; anchor_draft?: string | null }
export interface BatchRequest {
  kind?: 'variants' | 'stability';
  voices: BatchVoiceItem[];
  texts?: string[];
  n?: number;
  seeds?: number[];
  seed_from?: number;
  seed_to?: number;
  use_anchor?: boolean;
  project_id?: string | null;
  label?: string;
  with_stability?: boolean;
  rng_seed?: number;
  confirm_token?: string;
}
export interface BatchEstimate {
  kind: string; jobs: number; texts: string[]; use_anchor: boolean; rng_seed: number;
  voices: Array<{ voice_id: string | null; name: string; seeds: number[] }>;
  estimate: Estimate; confirm_token?: string;
  stability?: Estimate; stability_token?: string; total_jobs?: number; total_usd?: number;
}
export interface Draft {
  id: string; batch_id: string; batch_label?: string; voice_id: string | null; voice_name: string; voice_version?: number | null;
  kind: 'variants' | 'stability'; engine: string; text: string; spoken?: string; seed: number; anchored?: boolean;
  params: Partial<VoiceParams>; duration_ms: number; pitch_hz: number | null;
  asr: { similarity: number; ok: boolean; problem?: string | null } | null;
  drift?: number | null; ref_pitch_hz?: number | null; usd?: number; cached?: boolean; created_at?: string;
  picked: { as: 'anchor' | 'voice'; voice_id?: string | null } | null;
}
export interface Batch {
  id: string; number: number; label: string; kind: string; status: 'queued' | 'running' | 'done' | 'partial' | 'error' | 'cancelled' | 'interrupted';
  jobs: number; done: number; failed: number; usd_spent: number; errors?: string[]; created_at?: string;
  voices?: BatchEstimate['voices']; texts?: string[]; estimate?: Estimate;
  stability?: { max_drift: number | null; stable: boolean | null } | null;
  drafts?: Draft[] | number;
}
export class NeedConfirm extends Error {
  constructor(public estimate: Estimate, message: string) { super(message); }
}

export function estimateBatch(req: BatchRequest): Promise<BatchEstimate> {
  return apiJson(`${B}/batches/estimate`, { method: 'POST', body: JSON.stringify(req) });
}
export async function startBatch(req: BatchRequest): Promise<Batch> {
  const r = await fetch(`${API_BASE}${B}/batches`, { method: 'POST', headers: J, body: JSON.stringify(req) });
  const body = await r.json().catch(() => ({}));
  if (r.status === 428) throw new NeedConfirm(body.detail?.estimate, body.detail?.message || tu('s.b52503191a'));
  if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (body.detail && body.detail.message) || `HTTP ${r.status}`);
  return body as Batch;
}
export function getBatch(id: string): Promise<Batch & { drafts: Draft[] }> {
  return apiJson(`${B}/batches/${encodeURIComponent(id)}`);
}
export function listBatches(voiceId?: string | null): Promise<Batch[]> {
  return apiJson(`${B}/batches${voiceId ? `?voice_id=${encodeURIComponent(voiceId)}` : ''}`);
}
export function cancelBatch(id: string): Promise<unknown> {
  return apiJson(`${B}/batches/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
}
export function listDrafts(q: { batch_id?: string | null; voice_id?: string | null } = {}): Promise<Draft[]> {
  const s = new URLSearchParams();
  if (q.batch_id) s.set('batch_id', q.batch_id);
  if (q.voice_id) s.set('voice_id', q.voice_id);
  const qs = s.toString();
  return apiJson(`${B}/drafts${qs ? `?${qs}` : ''}`);
}
export function draftAudioUrl(id: string): string {
  return `${API_BASE}${B}/drafts/${encodeURIComponent(id)}/audio`;
}
export function deleteDrafts(req: { ids?: string[]; batch_id?: string; unpicked?: boolean }): Promise<{ deleted: number }> {
  return apiJson(`${B}/drafts/delete`, { method: 'POST', body: JSON.stringify(req) });
}
/** New voice; a picked draft becomes its anchor, the session's batches are tied to it. */
export function createVoiceFromDraft(params: Partial<VoiceParams>, draftId: string | null, scope: 'shared' | 'project' = 'shared', projectId?: string | null, adoptBatches: string[] = []): Promise<VoiceFull> {
  return apiJson(`${B}/voices`, { method: 'POST', body: JSON.stringify({ params, scope, project_id: projectId ?? null, anchor: draftId ? { draft: draftId } : null, adopt_batches: adoptBatches }) });
}
export function anchorFromDraft(voiceId: string, draftId: string, params: Partial<VoiceParams> = {}): Promise<VoiceFull> {
  return apiJson(`${B}/voices/${encodeURIComponent(voiceId)}`, { method: 'PUT', body: JSON.stringify({ params, anchor: { draft: draftId }, note: tu('s.6b8359216c') }) });
}
export interface AssignResult { voice_ref: string; assigned: Array<{ character_id: string; character_name: string }>; kept_takes: Record<string, number> }
export function assignEditorVoice(voiceId: string, projectId: string, characterIds: string[]): Promise<AssignResult> {
  return apiJson(`${B}/voices/${encodeURIComponent(voiceId)}/assign`, { method: 'POST', body: JSON.stringify({ project_id: projectId, character_ids: characterIds }) });
}
export function fmtUsd(v: number | undefined | null): string {
  return `$${(v ?? 0).toFixed(3)}`;
}
/** Russian plural: 1 line, 2–4 lines, 5+ / 11–14 lines (and the same pattern for other nouns). */
export function ruPlural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}
export function jobsWord(n: number): string {
  return ruPlural(n, tu('s.01e3750e1b'), tu('s.a5ae179056'), tu('s.c136bb217e'));
}
/** pc8 nit: the generate price dialog counts lines, not «jobs». */
export function replicasWord(n: number): string {
  return ruPlural(n, tu('s.800b0c7892'), tu('s.5fca8c8090'), tu('s.5f40a8cc80'));
}
