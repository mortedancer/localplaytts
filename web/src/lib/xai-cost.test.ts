import { describe, expect, it } from 'vitest';
import type { XaiSettings } from '@/types/models';
import {
  actualCostUsd,
  estimateCostUsd,
  estimateRequest,
  estimateTokens,
  isKeyFullyMasked,
  maskApiKey,
  shouldConfirm,
  wouldExceedBudget,
  DEFAULT_CHARS_PER_TOKEN,
  INPUT_PER_1M_USD,
  OUTPUT_PER_1M_USD,
} from './xai-cost';

const settings = (patch: Partial<XaiSettings> = {}): XaiSettings => ({
  key_configured: true,
  key_preview: '••••••••••••••••',
  module_enabled: true,
  daily_budget_usd: 5,
  project_budget_usd: 5,
  confirm_threshold_tokens: 8000,
  confirm_threshold_usd: 0.05,
  system_prompt_style: 'balanced',
  skip_confirm_below_tokens: 0,
  ...patch,
});

describe('estimateTokens', () => {
  it('uses 3 chars per token, rounding up (backend default)', () => {
    expect(estimateTokens(0)).toBe(0);
    expect(estimateTokens(1)).toBe(1);
    expect(estimateTokens(3)).toBe(1);
    expect(estimateTokens(4)).toBe(2);
    expect(estimateTokens(12450, DEFAULT_CHARS_PER_TOKEN)).toBe(Math.ceil(12450 / 3));
  });
});

describe('estimateCostUsd / actualCostUsd', () => {
  it('applies grok-4.3 rates with a 200k tier switch, cache and reasoning', () => {
    // 100k in + 100k out, short: 0.125 + 0.25 = 0.375
    expect(estimateCostUsd(100_000, 100_000)).toBeCloseTo(0.375, 6);
    // 1M in + 1M out uses the long-context rates for the whole request: 2.50 + 5.00 = 7.50
    expect(estimateCostUsd(1_000_000, 1_000_000)).toBeCloseTo(7.5, 6);
    expect(estimateCostUsd(100_000, 0, { cachedTokens: 50_000 })).toBeCloseTo(0.0725, 6);
    expect(estimateCostUsd(0, 0, { reasoningTokens: 100_000 })).toBeCloseTo(0.25, 6);
    expect(estimateCostUsd(1_000_000, 1_000_000, { batch: true })).toBeCloseTo(6, 6);
    expect(estimateCostUsd(3200, 4100)).toBeCloseTo(
      (3200 / 1e6) * INPUT_PER_1M_USD + (4100 / 1e6) * OUTPUT_PER_1M_USD,
      6,
    );
    expect(actualCostUsd(6214, 1128)).toBe(estimateCostUsd(6214, 1128));
  });
});

describe('estimateRequest', () => {
  it('includes system-prompt chars and mode output multiplier for full markup', () => {
    const est = estimateRequest({
      chars: 12_450,
      mode: 'full',
      project_spent_usd: 0.42,
      project_budget_usd: 5,
      session_spent_usd: 0.07,
    });
    expect(est.chars).toBe(12_450);
    expect(est.mode).toBe('full');
    expect(est.price_table_placeholder).toBe(false);
    expect(est.est_tokens_in).toBe(Math.ceil((12_450 + 2800) / 3));
    expect(est.est_tokens_out).toBe(Math.ceil(Math.ceil(12_450 / 3) * 1.9));
    expect(est.est_reasoning_tokens).toBeGreaterThan(0);
    expect(est.est_tokens_total).toBe(est.est_tokens_in + est.est_tokens_out + (est.est_reasoning_tokens ?? 0));
    expect(est.est_cost_usd).toBe(estimateCostUsd(est.est_tokens_in, est.est_tokens_out, { reasoningTokens: est.est_reasoning_tokens }));
    expect(est.model).toMatch(/grok-4\.3/);
    expect(est.project_spent_usd).toBe(0.42);
    expect(est.session_spent_usd).toBe(0.07);
  });

  it('uses a lower output multiplier for format-only', () => {
    const full = estimateRequest({ chars: 3000, mode: 'full' });
    const fmt = estimateRequest({ chars: 3000, mode: 'format-only' });
    expect(fmt.est_tokens_out).toBeLessThan(full.est_tokens_out);
    expect(fmt.est_cost_usd).toBeLessThan(full.est_cost_usd);
  });
});

describe('shouldConfirm', () => {
  it('always requires confirmation at or above the token threshold', () => {
    const est = estimateRequest({ chars: 20_000, mode: 'full' });
    expect(est.est_tokens_total).toBeGreaterThanOrEqual(8000);
    const decision = shouldConfirm(est, settings({ skip_confirm_below_tokens: 99_000 }));
    expect(decision.mustConfirm).toBe(true);
    expect(decision.canSkip).toBe(false);
    expect(decision.reason).toBe('threshold-tokens');
  });

  it('requires confirmation when the USD threshold is crossed, even below the token threshold', () => {
    const est = estimateRequest({ chars: 3000, mode: 'full' });
    expect(est.est_tokens_total).toBeLessThan(8000);
    expect(est.est_cost_usd).toBeGreaterThan(0.005);
    const decision = shouldConfirm(est, settings({ confirm_threshold_tokens: 8000, confirm_threshold_usd: 0.005 }));
    expect(decision.mustConfirm).toBe(true);
    expect(decision.reason).toBe('threshold-usd');
  });

  it('honours «больше не спрашивать для запросов < N токенов» below both thresholds', () => {
    const est = estimateRequest({ chars: 200, mode: 'format-only' });
    expect(est.est_tokens_total).toBeLessThan(2000);
    expect(est.est_cost_usd).toBeLessThan(0.05);
    const decision = shouldConfirm(
      est,
      settings({
        confirm_threshold_tokens: 8000,
        confirm_threshold_usd: 0.05,
        skip_confirm_below_tokens: 2000,
      }),
    );
    expect(decision.mustConfirm).toBe(false);
    expect(decision.canSkip).toBe(true);
    expect(decision.reason).toBe('skipped');
  });

  it('shows the dialog by default when no skip preference is set', () => {
    const est = estimateRequest({ chars: 200, mode: 'format-only' });
    const decision = shouldConfirm(
      est,
      settings({ confirm_threshold_tokens: 8000, confirm_threshold_usd: 0, skip_confirm_below_tokens: 0 }),
    );
    expect(decision.mustConfirm).toBe(true);
    expect(decision.reason).toBe('default');
  });
});

describe('wouldExceedBudget', () => {
  it('flags a request that would pass the project budget', () => {
    const est = estimateRequest({
      chars: 12_450,
      mode: 'full',
      project_spent_usd: 4.99,
      project_budget_usd: 5,
    });
    expect(wouldExceedBudget(est)).toBe(true);
  });
});

describe('API key masking', () => {
  it('never returns the raw key and accepts only masked previews', () => {
    const raw = 'xai-super-secret-key-0123456789';
    expect(maskApiKey(raw)).not.toContain('xai');
    expect(maskApiKey(raw)).not.toContain('secret');
    expect(isKeyFullyMasked(maskApiKey(raw))).toBe(true);
    expect(isKeyFullyMasked('••••••••••••••••')).toBe(true);
    expect(isKeyFullyMasked(raw)).toBe(false);
  });
});
