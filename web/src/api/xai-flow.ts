/**
 * Stream 03 API wrappers for the xAI markup flow and import/parse.
 * Thin clients over existing endpoints. The key is never logged or printed.
 */
import { API_BASE, ApiError, apiJson } from './base';
import type { CostEstimate } from '@/lib/xai-cost';
import type { XaiMode, VoiceMode } from '@/types/models';

export interface XaiDiffItem {
  line_id: string;
  original: string | null;
  proposed: string | null;
  changed: boolean;
  character_id?: string | null;
  original_character_id?: string | null;
  character_changed?: boolean;
  proposed_character?: string | null;
  proposed_line_type?: string | null;
  warnings?: string[];
  text_changed?: boolean;
  rejected?: boolean;
  applyable?: boolean;
  splits?: Array<{ offset?: number; text?: string }>;
}

export interface XaiRequestLog {
  id: string;
  project_id?: string;
  timestamp?: string;
  status: string;
  mode: XaiMode | string;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  total_tokens?: number | null;
  estimated_cost?: number | null;
  actual_cost?: number | null;
  error?: string | null;
  warning?: string | null;
  result?: {
    diff?: XaiDiffItem[];
    raw_text?: string;
    parsed?: unknown;
    applied_line_ids?: string[];
    /** pc-run-fixes #5: share of dialogue lines with each markup feature */
    coverage?: XaiCoverage;
    coverage_before_expand?: XaiCoverage;
    coverage_warning?: string | null;
    expand_log_id?: string;
    expand_merged?: number;
  };
}

export interface XaiCoverage {
  lines: number;
  counts: Record<'stress' | 'yo' | 'emotion' | 'pause', number>;
  pct: Record<'stress' | 'yo' | 'emotion' | 'pause', number>;
  sparse_line_ids: string[];
}

export interface ParsePreviewResult {
  acts: Array<Record<string, unknown>>;
  scenes: Array<Record<string, unknown>>;
  characters: Array<{ id: string; name: string; voice_profile?: Record<string, unknown> }>;
  lines: Array<Record<string, unknown>>;
  warnings: string[];
  committed: boolean;
}

export interface CreateRequestInput {
  mode: XaiMode | string;
  text?: string;
  line_ids?: string[];
  confirm?: boolean;
}

function asError(e: unknown): never {
  throw e;
}

export async function estimate(
  projectId: string,
  input: CreateRequestInput,
): Promise<CostEstimate> {
  const raw = await apiJson<Record<string, unknown>>(`/api/v1/projects/${projectId}/xai/estimate`, {
    method: 'POST',
    body: JSON.stringify({ mode: input.mode, text: input.text, line_ids: input.line_ids }),
  });
  return toCostEstimate(raw, input.mode);
}

/** pc-run-fixes #4: server-side price for the import wizard (project does not exist yet).
 *  The server builds the same JSON payload the request will carry and counts the real
 *  system prompt and schema. Nothing is sent to xAI. */
export async function estimatePreview(input: { mode: XaiMode | string; text: string; fmt?: string }): Promise<CostEstimate> {
  const raw = await apiJson<Record<string, unknown>>('/api/v1/xai/estimate-preview', {
    method: 'POST',
    body: JSON.stringify({ mode: input.mode, text: input.text, fmt: input.fmt || 'txt' }),
  });
  return toCostEstimate(raw, input.mode);
}

/** Text for the preview estimate when only parse-preview lines are known (file upload). */
export function previewLinesToText(lines: Array<Record<string, unknown>>): string {
  return lines
    .map((l) => {
      const text = String(l.original_text || l.marked_text || l.text || '');
      const who = String(l.character || l.character_name || '');
      const type = String(l.line_type || '');
      if (type === 'stage_direction' || type === 'stage') return `(${text})`;
      return who ? `${who}: ${text}` : text;
    })
    .join('\n');
}

export function toCostEstimate(raw: Record<string, unknown>, mode: XaiMode | string): CostEstimate {
  const input = { mode };
  const spent = (raw.spent || {}) as Record<string, Record<string, number>>;
  return {
    chars: Number(raw.chars ?? 0),
    est_tokens_in: Number(raw.est_tokens_in ?? 0),
    est_tokens_out: Number(raw.est_tokens_out ?? 0),
    est_tokens_total: Number(raw.est_tokens_total ?? (Number(raw.est_tokens_in ?? 0) + Number(raw.est_tokens_out ?? 0))),
    est_cost_usd: Number(raw.est_cost_usd ?? 0),
    mode: (raw.mode as XaiMode) || (input.mode as XaiMode),
    model: String(raw.model ?? 'grok-4.3-latest'),
    chars_per_token: Number(raw.chars_per_token ?? 3),
    price_table_placeholder: Boolean(raw.price_table_placeholder),
    price_table_source: raw.price_table_source ? String(raw.price_table_source) : undefined,
    price_table_retrieved: raw.price_table_retrieved ? String(raw.price_table_retrieved) : undefined,
    est_reasoning_tokens: raw.est_reasoning_tokens != null ? Number(raw.est_reasoning_tokens) : 0,
    long_context: Boolean(raw.long_context),
    rates_per_1m_usd: raw.rates_per_1m_usd as CostEstimate['rates_per_1m_usd'],
    project_spent_usd: Number(spent.project?.cost ?? 0),
    project_budget_usd: Number(raw.project_budget_usd ?? 0),
    session_spent_usd: Number(spent.session?.cost ?? 0),
    daily_budget_usd: Number(raw.daily_budget_usd ?? 0),
    reasoning_effort: raw.reasoning_effort as CostEstimate['reasoning_effort'],
  };
}

export async function createRequest(
  projectId: string,
  input: CreateRequestInput,
): Promise<{ log: XaiRequestLog; needsConfirm: boolean }> {
  const res = await fetch(API_BASE + `/api/v1/projects/${projectId}/xai/requests`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      mode: input.mode,
      text: input.text,
      line_ids: input.line_ids,
      confirm: Boolean(input.confirm),
    }),
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : undefined;
  if (res.status === 409) {
    const log = (body?.request || body) as XaiRequestLog;
    return { log, needsConfirm: true };
  }
  if (!res.ok) {
    throw new ApiError(res.status, (body && (body.detail as string)) || res.statusText, body);
  }
  return { log: body as XaiRequestLog, needsConfirm: false };
}

export function confirmRequest(requestId: string): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${requestId}/confirm`, { method: 'POST' });
}

export function rejectRequest(requestId: string): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${requestId}/reject`, { method: 'POST' });
}

export function acceptRequest(
  requestId: string,
  mode: 'all' | 'partial' = 'all',
  lineIds?: string[],
): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${requestId}/accept`, {
    method: 'POST',
    body: JSON.stringify({ mode, line_ids: lineIds }),
  });
}

export function getRequest(requestId: string): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${requestId}`);
}

export function listLogs(projectId: string): Promise<XaiRequestLog[]> {
  return apiJson<XaiRequestLog[]>(`/api/v1/projects/${projectId}/xai/logs`);
}

export function usage(projectId: string): Promise<Record<string, unknown>> {
  return apiJson(`/api/v1/projects/${projectId}/xai/usage`);
}

const TERMINAL = new Set(['sent', 'cached', 'error', 'accepted', 'partial', 'rejected']);

export async function waitForResult(
  requestId: string,
  opts: { intervalMs?: number; timeoutMs?: number } = {},
): Promise<XaiRequestLog> {
  const interval = opts.intervalMs ?? 400;
  const timeout = opts.timeoutMs ?? 60_000;
  const start = Date.now();
  let last = await getRequest(requestId);
  while (!TERMINAL.has(last.status)) {
    if (Date.now() - start > timeout) {
      throw new Error('Истекло время ожидания ответа xAI');
    }
    await new Promise((r) => setTimeout(r, interval));
    last = await getRequest(requestId);
  }
  return last;
}

/** estimate → (optional) 409 confirm → poll until a terminal status. */
export async function runConfirmedRequest(
  projectId: string,
  input: CreateRequestInput,
): Promise<XaiRequestLog> {
  const created = await createRequest(projectId, { ...input, confirm: input.confirm ?? true });
  let log = created.log;
  if (created.needsConfirm) {
    log = await confirmRequest(log.id);
  }
  if (!TERMINAL.has(log.status)) {
    log = await waitForResult(log.id);
  }
  return log;
}

export async function parsePreview(input: {
  text?: string;
  file?: File;
  fmt?: string;
  projectId?: string;
}): Promise<ParsePreviewResult> {
  const fmt = input.fmt || extFmt(input.file?.name) || 'txt';
  const body = new FormData();
  body.set('fmt', fmt);
  if (input.file) body.set('file', input.file, input.file.name);
  if (input.text != null) body.set('text', input.text);
  const path = input.projectId
    ? `/api/v1/projects/${input.projectId}/parse-preview`
    : '/api/v1/parse-preview';
  return apiJson<ParsePreviewResult>(path, { method: 'POST', body });
}

export async function importScript(
  projectId: string,
  input: { text?: string; file?: File; fmt?: string },
): Promise<ParsePreviewResult> {
  const fmt = input.fmt || extFmt(input.file?.name) || 'txt';
  const body = new FormData();
  body.set('fmt', fmt);
  if (input.file) body.set('file', input.file, input.file.name);
  if (input.text != null) body.set('text', input.text);
  return apiJson<ParsePreviewResult>(`/api/v1/projects/${projectId}/import`, { method: 'POST', body });
}

export function extFmt(name?: string): string | undefined {
  if (!name) return undefined;
  const ext = name.toLowerCase().split('.').pop();
  if (ext === 'txt' || ext === 'md' || ext === 'docx' || ext === 'json' || ext === 'srt') return ext;
  return undefined;
}

export function getPublicSettings(): Promise<Record<string, unknown>> {
  return apiJson('/api/v1/settings');
}

export function patchRawSettings(patch: Record<string, unknown>): Promise<Record<string, unknown>> {
  return apiJson('/api/v1/settings', { method: 'PATCH', body: JSON.stringify(patch) });
}

export function getCapabilities(): Promise<Record<string, unknown>> {
  return apiJson('/api/v1/tts/capabilities');
}

export function getSystemStatus(): Promise<Record<string, unknown>> {
  return apiJson('/api/v1/system/status');
}

export async function patchCharacterVoice(
  projectId: string,
  characterId: string,
  voice: { mode?: VoiceMode; qwen_speaker?: string | null; voice_description?: string | null; name?: string },
): Promise<unknown> {
  return apiJson(`/api/v1/projects/${projectId}/characters/${characterId}`, {
    method: 'PATCH',
    body: JSON.stringify({
      voice_profile: {
        mode: voice.mode,
        qwen_speaker: voice.qwen_speaker,
        voice_description: voice.voice_description,
      },
    }),
  });
}

export { asError };
