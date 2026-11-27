import { describe, expect, it } from 'vitest';
import { logTokenTotals } from './xai-tokens';

describe('logTokenTotals (pc-run-fixes-2 #6)', () => {
  it('counts reasoning tokens from total_tokens (PC: 16 527 vs 17 207)', () => {
    const t = logTokenTotals({ prompt_tokens: 13939, completion_tokens: 2588, total_tokens: 17207 });
    expect(t.total).toBe(17207);
    expect(t.reasoning).toBe(17207 - 16527);
  });
  it('falls back to prompt + completion without total', () => {
    expect(logTokenTotals({ prompt_tokens: 100, completion_tokens: 40 }).total).toBe(140);
    expect(logTokenTotals(null).total).toBe(0);
  });
  it('never shows less than prompt + completion', () => {
    expect(logTokenTotals({ prompt_tokens: 100, completion_tokens: 40, total_tokens: 90 }).total).toBe(140);
  });
});
