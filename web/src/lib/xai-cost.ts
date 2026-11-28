/**
 * xAI cost estimate and confirm-dialog logic.
 *
 * Rates from https://docs.x.ai/developers/pricing, retrieved 2026-11-27,
 * for grok-4.3 / grok-4.3-latest (verified to match the maintainer's figures):
 *   prompt < 200k:  $1.25 / $0.20 / $2.50 per 1M (input / cached / output)
 *   prompt ≥ 200k:  the WHOLE request is billed at $2.50 / $0.40 / $5.00
 *   Batch API: −20%. Reasoning tokens billed at the output rate.
 *
 * Tokenisation heuristic: chars_per_token = 3.0 (same default as the backend).
 * Zero real xAI calls are made from this module.
 */

import type { XaiMode, XaiSettings } from '@/types/models';

export const PRICE_SOURCE_URL = 'https://docs.x.ai/developers/pricing';
export const PRICE_SOURCE_RETRIEVED = '2026-11-27';
export const PRICE_MODEL = 'grok-4.3';
export const PRICE_MODEL_ALIAS = 'grok-4.3-latest';
export const DEFAULT_CHARS_PER_TOKEN = 3.0;
export const LONG_CONTEXT_THRESHOLD = 200_000;
export const BATCH_DISCOUNT = 0.2;
export const INPUT_PER_1M_USD = 1.25;
export const CACHED_INPUT_PER_1M_USD = 0.2;
export const OUTPUT_PER_1M_USD = 2.5;
export const LONG_INPUT_PER_1M_USD = 2.5;
export const LONG_CACHED_INPUT_PER_1M_USD = 0.4;
export const LONG_OUTPUT_PER_1M_USD = 5.0;

export type ReasoningEffort = 'none' | 'low' | 'medium' | 'high';
export const REASONING_FRACTION: Record<ReasoningEffort, number> = {
  none: 0,
  low: 0.45, // pc-run-fixes #4: calibrated on the live PC run (same as the backend)
  medium: 0.75,
  high: 1.5,
};

export const MODE_OUTPUT_MULTIPLIER: Record<XaiMode, number> = {
  'format-only': 1.15,
  stress: 1.25,
  emotion: 1.35,
  full: 1.9,
  'selection-only': 1.3,
  expand: 1.35,
};

export const SYSTEM_PROMPT_CHARS: Record<XaiMode, number> = {
  'format-only': 900,
  stress: 1100,
  emotion: 1200,
  full: 2800,
  'selection-only': 1000,
  expand: 1300,
};

export interface CostEstimate {
  chars: number;
  est_tokens_in: number;
  est_tokens_out: number;
  est_tokens_total: number;
  est_cost_usd: number;
  mode: XaiMode;
  model: string;
  chars_per_token: number;
  price_table_placeholder: boolean;
  price_table_source?: string;
  price_table_retrieved?: string;
  est_reasoning_tokens?: number;
  est_cached_tokens?: number;
  reasoning_effort?: ReasoningEffort;
  long_context?: boolean;
  rates_per_1m_usd?: { input: number; cached_input: number; output: number };
  project_spent_usd: number;
  project_budget_usd: number;
  session_spent_usd: number;
  daily_budget_usd: number;
  /** pc-run-fixes-9: a long `full` scene is split into this many paid parts (1 = no split) */
  chunks?: number;
  /** expected wait, seconds (output tokens at ~60 tok/s) */
  est_wait_s?: number;
  /** fixes-10 J1: tickets with an unknown outcome (maybe charged) */
  possibly_spent_usd?: number;
  /** xai_markup_scope: what will be sent, and how many lines */
  scope?: 'scene' | 'selection' | 'project';
  line_count?: number;
  scene_count?: number;
  scene_titles?: string[];
  breakdown?: { dialogue?: number; stage_direction?: number; sfx?: number; heading?: number; other?: number };
}

export interface ConfirmDecision {
  mustConfirm: boolean;
  canSkip: boolean;
  reason: 'threshold-tokens' | 'threshold-usd' | 'default' | 'skipped';
  estimate: CostEstimate;
}

export function estimateTokens(charCount: number, charsPerToken = DEFAULT_CHARS_PER_TOKEN): number {
  if (charCount <= 0) return 0;
  const cpt = charsPerToken > 0 ? charsPerToken : DEFAULT_CHARS_PER_TOKEN;
  return Math.ceil(charCount / cpt);
}

export function selectTier(promptTokens: number): { input: number; cached: number; output: number; longContext: boolean } {
  const longContext = promptTokens >= LONG_CONTEXT_THRESHOLD;
  if (longContext) {
    return { input: LONG_INPUT_PER_1M_USD, cached: LONG_CACHED_INPUT_PER_1M_USD, output: LONG_OUTPUT_PER_1M_USD, longContext };
  }
  return { input: INPUT_PER_1M_USD, cached: CACHED_INPUT_PER_1M_USD, output: OUTPUT_PER_1M_USD, longContext };
}

export function estimateCostUsd(
  tokensIn: number,
  tokensOut: number,
  opts?: { cachedTokens?: number; reasoningTokens?: number; batch?: boolean },
): number {
  const cached = Math.max(0, opts?.cachedTokens ?? 0);
  const billedIn = Math.max(0, tokensIn - cached);
  const billedOut = Math.max(0, tokensOut) + Math.max(0, opts?.reasoningTokens ?? 0);
  const tier = selectTier(tokensIn);
  let cost = (billedIn / 1_000_000) * tier.input + (cached / 1_000_000) * tier.cached + (billedOut / 1_000_000) * tier.output;
  if (opts?.batch) cost *= 1 - BATCH_DISCOUNT;
  return Math.round(cost * 1_000_000) / 1_000_000;
}

export function actualCostUsd(
  promptTokens: number,
  completionTokens: number,
  opts?: { cachedTokens?: number; reasoningTokens?: number; batch?: boolean },
): number {
  return estimateCostUsd(promptTokens, completionTokens, opts);
}

export interface EstimateInput {
  chars: number;
  mode: XaiMode;
  project_spent_usd?: number;
  project_budget_usd?: number;
  session_spent_usd?: number;
  daily_budget_usd?: number;
  chars_per_token?: number;
  reasoning_effort?: ReasoningEffort;
  cached_tokens?: number;
  batch?: boolean;
  model?: string;
}

export function estimateRequest(input: EstimateInput): CostEstimate {
  const cpt = input.chars_per_token ?? DEFAULT_CHARS_PER_TOKEN;
  const sys = SYSTEM_PROMPT_CHARS[input.mode] ?? 1200;
  const tokensIn = estimateTokens(input.chars + sys, cpt);
  const mult = MODE_OUTPUT_MULTIPLIER[input.mode] ?? 1.4;
  const tokensOut = Math.ceil(estimateTokens(input.chars, cpt) * mult);
  const effort: ReasoningEffort = input.reasoning_effort ?? 'low';
  const reasoning = Math.ceil(tokensOut * (REASONING_FRACTION[effort] ?? 0));
  const cached = input.cached_tokens ?? 0;
  const tier = selectTier(tokensIn);
  const cost = estimateCostUsd(tokensIn, tokensOut, { cachedTokens: cached, reasoningTokens: reasoning, batch: input.batch });
  return {
    chars: Math.max(0, Math.floor(input.chars)),
    est_tokens_in: tokensIn,
    est_tokens_out: tokensOut,
    est_reasoning_tokens: reasoning,
    est_cached_tokens: cached,
    est_tokens_total: tokensIn + tokensOut + reasoning,
    est_cost_usd: cost,
    mode: input.mode,
    model: input.model ?? PRICE_MODEL_ALIAS,
    chars_per_token: cpt,
    reasoning_effort: effort,
    long_context: tier.longContext,
    rates_per_1m_usd: { input: tier.input, cached_input: tier.cached, output: tier.output },
    price_table_placeholder: false,
    price_table_source: PRICE_SOURCE_URL,
    price_table_retrieved: PRICE_SOURCE_RETRIEVED,
    project_spent_usd: input.project_spent_usd ?? 0,
    project_budget_usd: input.project_budget_usd ?? 0,
    session_spent_usd: input.session_spent_usd ?? 0,
    daily_budget_usd: input.daily_budget_usd ?? 0,
  };
}

/**
 * Decide whether the «Подтвердить и отправить» dialog must be shown.
 *
 * Rules:
 *  - If total tokens >= confirm_threshold_tokens → always confirm (ignore skip pref).
 *  - If estimated cost >= confirm_threshold_usd (>0) → always confirm.
 *  - If skip_confirm_below_tokens > 0 and tokens < that value (and below both
 *    thresholds) → the dialog may be skipped.
 *  - Otherwise the dialog is shown (default: user confirms every send).
 *
 * The API key is never part of this payload.
 */
export function shouldConfirm(estimate: CostEstimate, settings: XaiSettings): ConfirmDecision {
  const tokens = estimate.est_tokens_total;
  const tokenThreshold = settings.confirm_threshold_tokens;
  const usdThreshold = settings.confirm_threshold_usd;
  const skipBelow = settings.skip_confirm_below_tokens;

  if (tokenThreshold > 0 && tokens >= tokenThreshold) {
    return { mustConfirm: true, canSkip: false, reason: 'threshold-tokens', estimate };
  }
  if (usdThreshold > 0 && estimate.est_cost_usd >= usdThreshold) {
    return { mustConfirm: true, canSkip: false, reason: 'threshold-usd', estimate };
  }
  if (skipBelow > 0 && tokens < skipBelow) {
    return { mustConfirm: false, canSkip: true, reason: 'skipped', estimate };
  }
  return { mustConfirm: true, canSkip: false, reason: 'default', estimate };
}

export function projectBudgetShare(estimate: CostEstimate): number {
  if (!estimate.project_budget_usd) return 0;
  return Math.min(1, estimate.project_spent_usd / estimate.project_budget_usd);
}

export function wouldExceedBudget(estimate: CostEstimate): boolean {
  if (estimate.project_budget_usd > 0 && estimate.project_spent_usd + estimate.est_cost_usd > estimate.project_budget_usd) {
    return true;
  }
  return false;
}

/** Keys are stored locally; UI only ever displays a masked preview. */
export function maskApiKey(_key: string | null | undefined): string {
  if (!_key) return '';
  return '••••••••••••••••';
}

export function isKeyFullyMasked(preview: string): boolean {
  if (!preview) return true;
  return /^[•*]+$/.test(preview.trim());
}
