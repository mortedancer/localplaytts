/**
 * Stream 03 API wrappers for the xAI markup flow and import/parse.
 * Thin clients over existing endpoints. The key is never logged or printed.
 */
import { API_BASE, ApiError, apiErrorMessage, apiJson } from './base';
import type { CostEstimate } from '@/lib/xai-cost';
import type { XaiMode, VoiceMode } from '@/types/models';
import { t as tu } from '@/i18n';

export interface XaiDiffItem {
  protected?: boolean;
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
  /** pc-run-fixes-9 ticket fields */
  active?: boolean;
  status_text?: string;
  elapsed_s?: number | null;
  xai_request_id?: string | null;
  transport?: string | null;
  chunk_index?: number | null;
  chunk_total?: number | null;
  chunks_done?: number;
  chunks_failed?: number;
  attempt?: number;
  retry_of?: string | null;
  raw_saved?: boolean;
  possibly_spent_usd?: number;
  spend_state?: string | null;
  est_wait_s?: number | null;
  console_url?: string | null;
  kind?: string | null;
  /** xai-degen-fix: why an unusable answer (failed_parse) / a stopped part failed — en + ru from the server */
  error_code?: string | null;
  error_en?: string | null;
  error_ru?: string | null;
  /** the one automatic retry of this ticket (single-request tickets); the UI follows it */
  auto_retry_id?: string;
  failed_parts?: Array<{ chunk_index?: number | null; error_code?: string | null; error_en: string; error_ru: string }>;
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
    expand_pending_id?: string;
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
  scope?: 'scene' | 'selection' | 'project';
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
    body: JSON.stringify({ mode: input.mode, text: input.text, line_ids: input.line_ids, scope: input.scope }),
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
    chunks: raw.chunks != null ? Number(raw.chunks) : 1,
    est_wait_s: raw.est_wait_s != null ? Number(raw.est_wait_s) : undefined,
    possibly_spent_usd: Number((raw.spent as Record<string, unknown> | undefined)?.possibly_spent_usd ?? 0),
    scope: (raw.scope as CostEstimate['scope']) || undefined,
    line_count: raw.line_count != null ? Number(raw.line_count) : undefined,
    scene_count: raw.scene_count != null ? Number(raw.scene_count) : undefined,
    scene_titles: Array.isArray(raw.scene_titles) ? (raw.scene_titles as string[]) : undefined,
    breakdown: raw.breakdown && typeof raw.breakdown === 'object' ? raw.breakdown as CostEstimate['breakdown'] : undefined,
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
      scope: input.scope,
      confirm: Boolean(input.confirm),
    }),
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : undefined;
  if (res.status === 409) {
    // fixes-10 J2: the same request is still in flight → follow that ticket, no second send
    if (body?.in_flight) return { log: body.in_flight as XaiRequestLog, needsConfirm: false };
    const log = (body?.request || body) as XaiRequestLog;
    return { log, needsConfirm: true };
  }
  if (!res.ok) {
    throw new ApiError(res.status, apiErrorMessage(body, res.statusText), body);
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

/** pc-run-fixes-9: a ticket in one of these statuses is still being worked on by the server. */
export const ACTIVE_STATUSES = new Set(['queued', 'sending', 'submitted', 'waiting', 'received']);
const TERMINAL = new Set(['sent', 'cached', 'error', 'accepted', 'partial', 'rejected', 'parse_error', 'failed_parse', 'transport_error_unknown', 'expired']);

export function isActive(log: XaiRequestLog | null | undefined): boolean {
  return Boolean(log && ACTIVE_STATUSES.has(log.status));
}

/** Poll a ticket every `intervalMs` (2.5 s) while it is not terminal — WITHOUT a time limit
 *  (pc-run-fixes-9: the old 60 s «Timed out» hid paid answers). A failed poll is
 *  retried; `signal` stops the loop (component unmount). */
export async function waitForResult(
  requestId: string,
  opts: { intervalMs?: number; onUpdate?: (log: XaiRequestLog) => void; signal?: AbortSignal } = {},
): Promise<XaiRequestLog> {
  const interval = opts.intervalMs ?? 2500;
  let last: XaiRequestLog | null = null;
  for (;;) {
    if (opts.signal?.aborted) throw new DOMException('aborted', 'AbortError');
    try {
      last = await getRequest(requestId);
      opts.onUpdate?.(last);
      // xai-degen-fix: an unusable answer is resent once by the server — follow that ticket
      if (last.status === 'failed_parse' && last.auto_retry_id && last.auto_retry_id !== requestId) {
        requestId = last.auto_retry_id;
        continue;
      }
      if (TERMINAL.has(last.status)) return last;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) throw e;
      /* network hiccup: the ticket lives on the server — keep polling */
    }
    await new Promise((r) => setTimeout(r, interval));
  }
}

export function listTickets(projectId: string, active = true): Promise<XaiRequestLog[]> {
  return apiJson<XaiRequestLog[]>(`/api/v1/projects/${projectId}/xai/tickets${active ? '?active=1' : ''}`);
}

export function reparseTicket(id: string): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${id}/reparse`, { method: 'POST' });
}

export function checkTicket(id: string): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${id}/check`, { method: 'POST' });
}

export function settleTicket(id: string, chargedUsd: number): Promise<XaiRequestLog> {
  return apiJson<XaiRequestLog>(`/api/v1/xai/requests/${id}/settle`, {
    method: 'POST',
    body: JSON.stringify({ charged_usd: chargedUsd }),
  });
}

/** «Retry»: a NEW ticket (attempt+1). Without confirm the server answers 409 + the estimate. */
export async function retryTicket(id: string, confirm: boolean): Promise<{ log: XaiRequestLog; needsConfirm: boolean }> {
  const res = await fetch(API_BASE + `/api/v1/xai/requests/${id}/retry`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm }),
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : undefined;
  if (res.status === 409) {
    if (body?.in_flight) return { log: body.in_flight as XaiRequestLog, needsConfirm: false };
    return { log: (body?.request || body) as XaiRequestLog, needsConfirm: true };
  }
  if (!res.ok) throw new ApiError(res.status, apiErrorMessage(body, res.statusText), body);
  return { log: body as XaiRequestLog, needsConfirm: false };
}

/** The language of the interface for server-localized texts: Russian only when the page says so. */
export function errorLang(): 'ru' | 'en' {
  const lang = typeof document !== 'undefined' ? document.documentElement.lang : '';
  return /^ru/i.test(lang || '') ? 'ru' : 'en';
}

/** The server's localized failure text (en default + ru), or null when it sent none. */
export function serverErrorText(log: Pick<XaiRequestLog, 'error_en' | 'error_ru'>): string | null {
  const text = errorLang() === 'ru' ? log.error_ru : log.error_en;
  return text || log.error_en || null;
}

/** Russian text for an xAI failure — never a raw «ReadTimeout». */
export function ticketErrorText(log: XaiRequestLog): string {
  if (log.status === 'failed_parse' || (log.status === 'partial' && log.failed_parts?.length)) {
    const localized = serverErrorText(log);
    if (localized) return localized;
  }
  if (log.status === 'transport_error_unknown') {
    return tu('s.02708139f8');
  }
  if (log.status === 'expired') return tu('s.84c5ca4a14');
  if (log.status === 'parse_error') return tu('s.79a2ea4f87');
  const raw = log.error || '';
  if (/timeout|timed out/i.test(raw)) return tu('s.7a3acf8f5c');
  return raw || tu('s.4712ca4114');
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

export interface AppendResult {
  mode: 'append'; after_scene_id: string | null; scenes_added: string[]; lines_added: number;
  characters_added: string[]; characters_matched: string[];
}

/** pc7 D8: mode «append» adds scenes (end / after a scene, speakers mapped to existing characters);
 * «replace» over voiced takes needs confirmReplace (else 409 replace_needs_confirm). */
export async function importScript(
  projectId: string,
  input: { text?: string; file?: File; fmt?: string },
  opts: { mode?: 'replace' | 'append'; afterSceneId?: string | null; confirmReplace?: boolean } = {},
): Promise<ParsePreviewResult & { mode?: string; appended?: AppendResult | null }> {
  const fmt = input.fmt || extFmt(input.file?.name) || 'txt';
  const body = new FormData();
  body.set('fmt', fmt);
  if (input.file) body.set('file', input.file, input.file.name);
  if (input.text != null) body.set('text', input.text);
  if (opts.mode) body.set('mode', opts.mode);
  if (opts.afterSceneId) body.set('after_scene_id', opts.afterSceneId);
  if (opts.confirmReplace) body.set('confirm_replace', '1');
  return apiJson(`/api/v1/projects/${projectId}/import`, { method: 'POST', body });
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
